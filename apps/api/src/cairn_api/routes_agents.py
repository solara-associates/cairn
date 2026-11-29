"""R6-16: the five agent API routes (design §8.1).

There is deliberately **no** approve or reject route here (design §8.1):
approval happens on the existing endpoint for the artefact an agent's
proposal becomes -- the assessment narrative approval, the plan revision
approval, the transformation review thread -- never a second approval
path that happens to be reachable through an agent run. The proposal
response below carries a static, per-``agent_id`` approval-endpoint
template rather than a live artefact id: wiring a run's completion to
the three agents' own application services (``cairn_modules.agents.
assessment_explainer``/``design_proposer``/``modernize_proposer``, each
of which persists its proposal through its own domain-specific path) is
not built by this unit or R6-15 -- ``apps/worker.run_next_queued_agent_run``
drives a generic ``AgentSpec``/``AgentLoopPort`` pair and persists the
raw validated proposal only. Documented here as the judgement call it
is, per ``~/solara/reports/s926/REPORT-s926.md``.

Idempotency (A5.11, R-IDEM-01): the start route requires a client-
supplied ``Idempotency-Key`` header, reusing
``cairn_kernel.execution_gate.idempotency`` exactly as the execution
gate does for Class C dispatch (R-IDEM-01's own generic, mutation-class-
agnostic mechanism) -- a repeated start with the same key and the same
request replays the original ``202`` rather than enqueuing a second run;
the same key with a different request fails closed
(``IdempotencyConflictError``, mapped to 409 by the app's existing
error middleware).

Tenant isolation: the same "filter after load, 404 never Forbidden"
discipline ``routes_design.py``/``routes_transformations.py`` already
use -- a run belonging to another tenant is reported as ``NotFoundError``
(404), never leaked as data or as a 403.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from cairn_kernel.errors import (
    InvalidStateTransitionError,
    ModelPriceUnavailableError,
    NotFoundError,
    UnauthenticatedError,
    ValidationError,
)
from cairn_kernel.evidence import EvidenceEnvelope, EvidenceSigner
from cairn_kernel.execution_gate.idempotency import (
    IdempotencyRecord,
    IdempotencyScope,
    IdempotencyStorePort,
    InMemoryIdempotencyStore,
    canonical_request_hash,
    check_idempotency,
)
from cairn_kernel.hex.ports import Clock, IdGenerator, SystemClock, UuidIdGenerator
from cairn_kernel.hex.primitives import ProjectId, TenantId
from cairn_kernel.model.cost import ModelPriceTable, compute_cost_micro_usd, default_price_table
from cairn_kernel.security import Principal, Role, require_roles
from cairn_kits.loop.budget import BudgetDimension, RunBudget
from cairn_kits.loop.contract import AgentRun, AgentRunState, AgentSpec, StepKind
from cairn_modules.agents.evidence import build_agent_run_evidence_package
from cairn_modules.agents.runs import AgentRunRepository, QueuedAgentRun
from fastapi import Depends, FastAPI, Header, Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict

AgentCatalog = Mapping[str, AgentSpec]

READ_ROLES: tuple[Role, ...] = tuple(Role)
"""``VIEWER+`` -- "any granted tenant role", the same convention every
other read route in this app already uses."""

BUDGET_FIELDS: tuple[str, ...] = (
    "max_steps",
    "max_model_calls",
    "max_wall_clock_seconds",
    "max_total_tokens",
    "max_cost_micro_usd",
)

#: design §8.1: "The proposal response carries the existing approval
#: endpoint for its artefact type." A static template per agent, not a
#: live artefact id -- see this module's own docstring.
APPROVAL_ENDPOINT_TEMPLATES: dict[str, str] = {
    "assessment-explainer": "/v1/assessment-runs/{project_id}/narrative:approve",
    "design-proposer": "/v1/designs/{project_id}/revisions/{revision_id}:approve",
    "modernize-proposer": "/v1/transformations/{run_id}/review-comments",
}


def _roles_at_or_above(role: Role) -> tuple[Role, ...]:
    """``Role``'s own member order is most-privileged first (the same
    reading ``cairn_kits.loop.contract``'s ``_role_dominates`` already
    gives it); "at or above ``role``" is every member up to and
    including it."""

    members = list(Role)
    return tuple(members[: members.index(role) + 1])


def get_principal(request: Request) -> Principal:
    principal = getattr(request.state, "principal", None)
    if principal is None:
        raise UnauthenticatedError("request is not authenticated")
    return principal


class StartAgentRunRequest(BaseModel):
    """Design §8.1's start-route body: ``agent_id``, free-form
    ``inputs``, and an optional ``budget_override`` -- a partial mapping
    of ``RunBudget`` field names, each of which may only lower the
    agent's registered default (never raise it)."""

    model_config = ConfigDict(extra="forbid")

    agent_id: str
    inputs: dict[str, Any] = {}
    budget_override: dict[str, int] | None = None


def _resolve_budget(default: RunBudget, override: Mapping[str, int] | None) -> RunBudget:
    if not override:
        return default
    unknown = sorted(set(override) - set(BUDGET_FIELDS))
    if unknown:
        raise ValidationError(f"unknown budget override field(s): {unknown}")
    resolved: dict[str, int] = {}
    for field_name in BUDGET_FIELDS:
        default_value = getattr(default, field_name)
        value = override.get(field_name, default_value)
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise ValidationError(f"budget override {field_name!r} must be a positive integer")
        if value > default_value:
            raise ValidationError(
                f"budget override {field_name}={value} exceeds the agent's registered default"
                f" {default_value}; an override may only lower a budget, never raise it"
            )
        resolved[field_name] = value
    return RunBudget(**resolved)


def _consumption(run: AgentRun, *, price_table: ModelPriceTable) -> dict[str, object]:
    """Budget consumption derived from the run's own recorded steps --
    there is no separately-tracked ledger once a run has finished
    (``BudgetLedger`` is per-process, discarded once the worker that
    drove the run exits), so this is recomputed from the one durable
    record: the step list itself."""

    model_call_steps = [step for step in run.steps if step.kind is StepKind.MODEL_CALL]
    total_tokens = 0
    cost_micro_usd = 0
    for step in model_call_steps:
        input_tokens = int(step.detail.get("input_tokens", 0) or 0)
        output_tokens = int(step.detail.get("output_tokens", 0) or 0)
        total_tokens += input_tokens + output_tokens
        try:
            cost_micro_usd += compute_cost_micro_usd(
                price_table,
                provider=str(step.detail.get("provider", "")),
                model=str(step.detail.get("model", "")),
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        except ModelPriceUnavailableError:
            pass
    return {
        BudgetDimension.STEPS.value: len(run.steps),
        BudgetDimension.MODEL_CALLS.value: len(model_call_steps),
        BudgetDimension.TOTAL_TOKENS.value: total_tokens,
        BudgetDimension.COST_MICRO_USD.value: cost_micro_usd,
    }


def _run_header(
    run: AgentRun, *, budget: RunBudget, created_at: datetime, price_table: ModelPriceTable
) -> dict[str, Any]:
    consumption = _consumption(run, price_table=price_table)
    return {
        "run_id": run.run_id,
        "agent_id": run.agent_id,
        "agent_version": run.agent_version,
        "actor": run.actor,
        "state": run.state.value,
        "terminal_reason": run.terminal_reason,
        "created_at": created_at,
        "budget": {field_name: getattr(budget, field_name) for field_name in BUDGET_FIELDS},
        "consumption": consumption,
    }


def _step_summary(step: Any) -> dict[str, Any]:
    return {
        "index": step.index,
        "kind": step.kind.value,
        "detail": dict(step.detail),
    }


def register_agent_routes(
    app: FastAPI,
    *,
    agent_catalog: AgentCatalog,
    run_repository: AgentRunRepository,
    evidence_signer: EvidenceSigner,
    idempotency_store: IdempotencyStorePort | None = None,
    id_generator: IdGenerator | None = None,
    clock: Clock | None = None,
    price_table: ModelPriceTable | None = None,
) -> None:
    """Register the R6-16 agent routes directly on ``app`` (the same
    "directly on ``app``, not via ``include_router``" convention every
    other ``register_*_routes`` in this app already follows)."""

    router = app
    store = idempotency_store or InMemoryIdempotencyStore()
    ids = id_generator or UuidIdGenerator()
    resolved_clock = clock or SystemClock()
    resolved_price_table = price_table or default_price_table()
    idempotency_window = timedelta(hours=24)

    def _load_run(run_id: str, principal: Principal) -> AgentRun:
        run = run_repository.load(run_id)
        if run.tenant_id != principal.tenant_id.value:
            raise NotFoundError(f"agent run {run_id} not found")
        return run

    @router.post("/v1/projects/{project_id}/agent-runs", status_code=202)
    def start_agent_run(
        project_id: str,
        payload: StartAgentRunRequest,
        principal: Principal = Depends(get_principal),
        idempotency_key: str = Header(..., alias="Idempotency-Key"),
    ) -> dict[str, Any]:
        spec = agent_catalog.get(payload.agent_id)
        if spec is None:
            raise NotFoundError(f"agent {payload.agent_id!r} is not registered")
        require_roles(principal, *_roles_at_or_above(spec.required_role))

        scope = IdempotencyScope(
            tenant_id=TenantId(principal.tenant_id.value),
            project_id=ProjectId(project_id),
            operation=f"agent_runs.start:{spec.agent_id}",
            key=idempotency_key,
        )
        request_hash = canonical_request_hash(
            {
                "project_id": project_id,
                "agent_id": payload.agent_id,
                "inputs": payload.inputs,
                "budget_override": payload.budget_override,
            }
        )
        now = resolved_clock.now()
        decision = check_idempotency(store, scope, request_hash, now=now)
        if decision.is_replay:
            assert decision.record is not None
            return dict(decision.record.result)

        budget = _resolve_budget(spec.budget, payload.budget_override)
        run_id = ids.new_id()
        run_repository.enqueue(
            QueuedAgentRun(
                run_id=run_id,
                agent_id=spec.agent_id,
                agent_version=spec.version,
                tenant_id=principal.tenant_id.value,
                project_id=project_id,
                actor=principal.subject,
                correlation_id=run_id,
                budget=budget,
                created_at=now,
            )
        )
        result = jsonable_encoder({"run_id": run_id, "state": AgentRunState.PENDING.value})
        store.put(
            IdempotencyRecord(
                scope=scope,
                request_hash=request_hash,
                result=result,
                created_at=now,
                expires_at=now + idempotency_window,
            )
        )
        return result

    @router.get("/v1/agent-runs/{run_id}")
    def get_agent_run(run_id: str, principal: Principal = Depends(get_principal)) -> dict[str, Any]:
        require_roles(principal, *READ_ROLES)
        run = _load_run(run_id, principal)
        queued = run_repository.queued_info(run_id)
        return jsonable_encoder(
            _run_header(
                run,
                budget=queued.budget,
                created_at=queued.created_at,
                price_table=resolved_price_table,
            )
        )

    @router.get("/v1/agent-runs/{run_id}/steps")
    def get_agent_run_steps(
        run_id: str, after: int | None = None, principal: Principal = Depends(get_principal)
    ) -> dict[str, Any]:
        require_roles(principal, *READ_ROLES)
        run = _load_run(run_id, principal)
        steps = [step for step in run.steps if after is None or step.index > after]
        return jsonable_encoder(
            {"run_id": run_id, "steps": [_step_summary(step) for step in steps]}
        )

    @router.get("/v1/agent-runs/{run_id}/proposal")
    def get_agent_run_proposal(
        run_id: str, principal: Principal = Depends(get_principal)
    ) -> dict[str, Any]:
        require_roles(principal, *READ_ROLES)
        run = _load_run(run_id, principal)
        if run.proposal is None:
            raise NotFoundError(f"agent run {run_id} has no proposal")
        endpoint_template = APPROVAL_ENDPOINT_TEMPLATES.get(run.agent_id)
        return jsonable_encoder(
            {
                "run_id": run_id,
                "agent_id": run.agent_id,
                "proposal": dict(run.proposal),
                "approval_endpoint": endpoint_template,
            }
        )

    @router.post("/v1/agent-runs/{run_id}:cancel")
    def cancel_agent_run(
        run_id: str, principal: Principal = Depends(get_principal)
    ) -> dict[str, Any]:
        run = _load_run(run_id, principal)
        spec = agent_catalog.get(run.agent_id)
        # Whoever could start a run of this agent may cancel it -- the
        # same role gate as the start route, not a separate (and
        # possibly looser) one for the one-way "stop" action.
        require_roles(
            principal, *(_roles_at_or_above(spec.required_role) if spec is not None else READ_ROLES)
        )
        queued = run_repository.queued_info(run_id)
        try:
            cancelled = run.with_state(AgentRunState.CANCELLED)
        except InvalidStateTransitionError as exc:
            # Mapped to 422: cairn_api.errors.STATUS_BY_CODE has no entry
            # for INVALID_STATE_TRANSITION, so this is re-raised as the
            # kernel error type the app's error middleware does map,
            # rather than reaching the caller as an unhandled 500.
            raise ValidationError(str(exc)) from exc
        run_repository.complete(cancelled)
        envelope: EvidenceEnvelope = build_agent_run_evidence_package(
            cancelled,
            project_id=queued.project_id,
            package_id=f"agent-run-{run_id}",
            signer=evidence_signer,
            created_at=resolved_clock.now(),
            price_table=resolved_price_table,
        )
        return jsonable_encoder(
            _run_header(
                cancelled,
                budget=queued.budget,
                created_at=queued.created_at,
                price_table=resolved_price_table,
            )
            | {"evidence_payload_hash": envelope.payload_hash}
        )


__all__ = [
    "APPROVAL_ENDPOINT_TEMPLATES",
    "BUDGET_FIELDS",
    "READ_ROLES",
    "AgentCatalog",
    "StartAgentRunRequest",
    "get_principal",
    "register_agent_routes",
]
