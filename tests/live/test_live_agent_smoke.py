"""R6-20, the end-to-end half: one real Vertex AI Gemini call was never
enough to prove the agentic release actually works, only that the
adapter can talk to a real endpoint (``docs/runbooks/
vertex-live-smoke-test.md``, not committed here on purpose). This test
goes one layer up: it drives the real ``assessment-explainer`` launch
agent (design `docs/specs/r6-agentic-design.md` §3.1) through the real
``cairn_adapters.agent_adk.AdkAgentLoop``, the real ``ModelGateway``
(deny-list / rate limit / circuit breaker / run budget / schema
validation / cost accounting, all live), and the real
``VertexGeminiAdapter`` -- the one combination no test in this
repository's default suite ever exercises, because every other agent
test runs ``DeterministicAgentLoop`` against ``FakeModelAdapter``
(``CHANGELOG.md``'s own R6 entry says so plainly).

**Why ``assessment-explainer``.** Of the three launch agents (design
§3), it is the only one whose entire toolset is ``READ`` -- no
``PROPOSE`` tool, so no real call here can ever reach
``design.generate_target_model``/``planning.generate_roadmap`` or
``transformation.run``/``validate``, the tools that actually write
something (a candidate revision, a transformation run) even inside
CAIRN's own store. A live smoke test has no business being the first
caller of a tool that writes anything, however internal.

**Opt-in, by design, three times over, never in CI:**

1. Skipped unless ``CAIRN_LIVE_MODEL_TEST=1`` **and**
   ``CAIRN_VERTEX_PROJECT``/``CAIRN_VERTEX_LOCATION``/``CAIRN_GEMINI_MODEL``
   are all set -- the same three settings
   ``docs/runbooks/vertex-live-smoke-test.md`` already documents, reused
   rather than inventing a second naming convention.
2. Marked ``@pytest.mark.live_model`` (registered in the root
   ``pyproject.toml``) and excluded by that file's own ``addopts``, so
   a bare ``uv run pytest`` -- what CI actually runs -- never selects
   it even if the three env vars happened to leak into a CI job by
   accident.
3. ``tests/conformance/test_live_model_test_never_runs_in_ci.py``
   asserts, independently, that the CI workflow itself never sets
   ``CAIRN_LIVE_MODEL_TEST`` and never overrides ``-m`` to select
   ``live_model`` -- so there are two independent reasons this can
   never run unattended, not one with a backup copy of itself.

**Authentication and residency, enforced by the real adapter, not by
this test.** ``VertexGeminiSettings`` (R6-06) refuses construction if
``CAIRN_VERTEX_LOCATION`` is outside
``cairn_modules.sovereignty.UK_ALLOWED_REGIONS``, and
``VertexGeminiAdapter`` has no API-key code path at all -- it resolves
only through Application Default Credentials. Running this against a
project you have not authenticated to with ``gcloud auth
application-default login`` fails before a single model call, the same
"fail at startup, not three steps in" shape A5.13 asks for everywhere
else in this codebase.

**One documented judgement call: the tool invoker fills in the
run-identifying arguments.** Every tool this agent's toolset exposes
that is scoped to one assessment run requires the caller to pass
``tenant_id``/``assessment_run_id`` explicitly (ADR-020's defence in
depth, re-checked against the authenticated principal inside each MCP
server's own handler -- see ``apps/mcp-gateway/*_server.py``). No
system prompt shipped under ``prompts/assessment-explainer/`` documents
that convention to the model; teaching it to would be changing a
versioned prompt artefact to suit this smoke test, which is the one
thing A6.prompts says a prompt must never be. So
``_ContextFillingToolInvoker`` below fills in exactly those two
identifying fields when the model's own tool call omits them, and
changes nothing else the model supplied -- the same thing a composition
root's own per-run tool-invoker binding would reasonably do, since
those two values are already fixed for the whole run before the loop
starts. Every other argument (``workload_id``, ``decision_id``,
``version``/``control_id``, the ``mappings.resolve`` fields) is left
entirely to the model; if it gets one of those wrong the tool call
fails and the run can end ``FAILED``, which is real information this
test does not try to paper over.

**What this does not prove.** It does not prove the agent's domain
contract (``assessment_modules.agents.assessment_explainer
.validate_narrative``'s five rules) -- that needs the proposal's
``disposition``/``confidence_stated`` fields to echo the stored
decision exactly, a bar no real model is reliably held to by a
structural JSON-schema contract alone, and the design's own schema
(``NARRATIVE_SCHEMA``) is what ``AgentRun.proposal`` is validated
against on ``COMPLETED``, not those five rules. Proving those against a
real model is future work, not this unit's.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import asdict as dataclass_asdict
from dataclasses import is_dataclass
from dataclasses import replace as dataclass_replace
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path

import pytest
from pydantic import BaseModel

pytestmark = pytest.mark.live_model

ENV_LIVE = "CAIRN_LIVE_MODEL_TEST"
_REQUIRED_VERTEX_ENV = ("CAIRN_VERTEX_PROJECT", "CAIRN_VERTEX_LOCATION", "CAIRN_GEMINI_MODEL")

_missing = [name for name in _REQUIRED_VERTEX_ENV if not os.environ.get(name)]
_SKIP_REASON = (
    f"set {ENV_LIVE}=1 and {', '.join(_REQUIRED_VERTEX_ENV)} to run one real agent run "
    "against your own GCP project (docs/runbooks/vertex-live-smoke-test.md)"
)


@pytest.mark.skipif(os.environ.get(ENV_LIVE) != "1" or bool(_missing), reason=_SKIP_REASON)
def test_one_real_assessment_explainer_run_through_adk_and_vertex() -> None:
    # Imported inside the test, not at module scope: importing
    # ``cairn_adapters.agent_adk``/``cairn_adapters.model.vertex_gemini``
    # must stay side-effect-free for every other test in this suite
    # (neither needs a credential or a network call to *import*), but
    # there is no reason to pay even that import cost for the tests that
    # always skip this one.
    from cairn_adapters.agent_adk import AdkAgentLoop
    from cairn_adapters.model.vertex_gemini import (
        VertexGeminiAdapter,
        VertexGeminiSettings,
        register_vertex_price,
    )
    from cairn_contracts.estate import (
        DecisionStatus,
        Disposition,
        DispositionDecision,
        FactStatus,
        FactValue,
        Workload,
    )
    from cairn_kernel.hex import TenantId
    from cairn_kernel.hex.ports import SystemClock
    from cairn_kernel.model import (
        ModelGateway,
        RunBudgetLimits,
        default_price_table,
        validate_structured_output,
    )
    from cairn_kernel.observability.ai import AiCallRecord
    from cairn_kernel.outbox import InMemoryOutboxStore
    from cairn_kernel.security import Principal
    from cairn_kits.loop import (
        AgentRunContext,
        AgentRunState,
        BudgetLedger,
        InMemoryStepRecorder,
        PromptRegistry,
        RunBudget,
    )
    from cairn_kits.mcp import McpRegistry
    from cairn_mcp_gateway.estate_server import build_estate_server
    from cairn_mcp_gateway.finops_server import build_finops_server
    from cairn_mcp_gateway.ingestion_server import build_ingestion_server
    from cairn_mcp_gateway.mappings_server import build_mappings_server
    from cairn_mcp_gateway.posture_server import build_posture_server
    from cairn_mcp_gateway.registry_factory import REQUIRED_ROLES
    from cairn_modules.agents.assessment_explainer import (
        AGENT_ID,
        NARRATIVE_SCHEMA,
        REQUIRED_ROLE,
        TOOLSET,
        build_spec,
    )
    from cairn_modules.assessment import AssessmentService, InMemoryCheckpointStore
    from cairn_modules.ingestion.run import InMemoryCheckpointStore as IngestionCheckpointStore
    from cairn_modules.posture.assessment import (
        ControlScore,
        ControlScoreStatus,
        CoverageReport,
        PostureAssessment,
    )

    repo_root = Path(__file__).resolve().parents[2]

    tenant_id = "tenant-r6-20-live-smoke"
    project_id = "project-r6-20-live-smoke"
    assessment_run_id = "ar-r6-20-live-smoke"
    model_version = "classifier-v1"
    mapping_version = "classifier-v1"
    now = datetime(2026, 11, 29, tzinfo=UTC)

    # --- settings and the real adapter: fails here, not mid-run, if the
    # three values are missing or the location is outside the UK
    # residency set (A5.13, ADR-007).
    settings = VertexGeminiSettings.from_env()
    adapter = VertexGeminiAdapter(settings)
    price_table = register_vertex_price(default_price_table(), settings)

    call_records: list[AiCallRecord] = []

    class _RecordingAiCallLogger:
        def record(self, call: AiCallRecord) -> None:
            call_records.append(call)

    gateway = ModelGateway(
        adapter=adapter,
        clock=SystemClock(),
        price_table=price_table,
        ai_call_logger=_RecordingAiCallLogger(),
    )
    # --- the synthetic estate fixture: two workloads, both decided
    # REHOST, exactly the shape
    # ``packages/modules/tests/test_assessment_agent.py``'s own fixture
    # already proves this agent's domain contract against -- reused
    # here rather than re-invented, because it is already the minimal
    # fixture this agent needs to have something real to explain.
    def _fact() -> FactValue:
        return FactValue(
            value=4,
            status=FactStatus.OBSERVED,
            source="r6-20-live-smoke-fixture",
            observed_at=now,
            ingested_at=now,
            confidence=None,
            mapping_version=None,
            provenance_ref="r6-20-live-smoke#vcpu",
        )

    def _workload(workload_id: str) -> Workload:
        return Workload(
            workload_id=workload_id,
            tenant_id=tenant_id,
            project_id=project_id,
            name=workload_id,
            environment="prod",
            owner="team-a",
            business_context=None,
            resource_ids=(),
            dependency_ids=(),
            facts={"vcpu": _fact()},
            disposition=Disposition.REHOST,
            disposition_confidence=0.7,
            model_version=model_version,
            mapping_version=mapping_version,
        )

    def _decision(workload_id: str) -> DispositionDecision:
        return DispositionDecision(
            decision_id=f"{project_id}:{workload_id}",
            tenant_id=tenant_id,
            project_id=project_id,
            workload_id=workload_id,
            disposition=Disposition.REHOST,
            rationale="r6-20 live smoke fixture",
            confidence=0.7,
            status=DecisionStatus.PROPOSED,
            decided_by=None,
            decided_at=None,
            model_version=model_version,
            mapping_version=mapping_version,
        )

    posture = PostureAssessment(
        release_version="2026.11.1",
        scores=(
            ControlScore(
                control_id="CTRL-OK",
                release_version="2026.11.1",
                status=ControlScoreStatus.PASS,
                evaluated=True,
                finding_count=0,
                reason="passed",
            ),
        ),
        coverage=CoverageReport(
            release_version="2026.11.1",
            evaluated_control_ids=("CTRL-OK",),
            not_evaluated_control_ids=(),
        ),
    )

    assessment_service = AssessmentService(
        checkpoint_store=InMemoryCheckpointStore(), outbox=InMemoryOutboxStore()
    )
    queued = assessment_service.queue_run(
        run_id=assessment_run_id, tenant_id=tenant_id, project_id=project_id
    )
    context = (
        queued.context.with_artifact("workloads", (_workload("w-1"), _workload("w-2")))
        .with_artifact("resources", ())
        .with_artifact("posture_assessment", posture)
        .with_artifact("cost_records", ())
        .with_artifact("disposition_decisions", (_decision("w-1"), _decision("w-2")))
    )
    assessment_service._store.save(dataclass_replace(queued, context=context))

    # --- the real MCP servers this agent's toolset actually needs,
    # backed by the fixture above -- not ``build_default_registry()``,
    # because that builds its own fresh, empty ``AssessmentService`` and
    # there is no way to hand it this run's fixture afterwards.
    registry = McpRegistry()
    registry.register(build_posture_server())
    registry.register(build_estate_server(assessment_service))
    registry.register(build_mappings_server())
    registry.register(build_ingestion_server(IngestionCheckpointStore(), assessment_service))
    registry.register(build_finops_server(assessment_service))

    principal = Principal(subject="r6-20-live-smoke", tenant_id=TenantId(tenant_id), roles=(REQUIRED_ROLE,))

    _CONTEXT_DEFAULTS = {"tenant_id": tenant_id, "assessment_run_id": assessment_run_id}

    class _ContextFillingToolInvoker:
        """Fills in ``tenant_id``/``assessment_run_id`` when the model's
        tool call omits them (see the module docstring's judgement
        call); every other argument is the model's own. Invokes the
        real registry, not a stub -- a real read against the real
        fixture above."""

        def __init__(self, registry: McpRegistry, principal: Principal) -> None:
            self._registry = registry
            self._principal = principal

        def invoke(self, tool_name: str, arguments: Mapping[str, object]) -> object:
            merged = {**_CONTEXT_DEFAULTS, **dict(arguments)}
            result = self._registry.invoke(tool_name, self._principal, merged)
            return _json_safe(result)

    def _json_safe(value: object) -> object:
        if isinstance(value, BaseModel):
            return value.model_dump(mode="json")
        if is_dataclass(value) and not isinstance(value, type):
            return _json_safe(dataclass_asdict(value))
        if isinstance(value, Enum):
            return value.value
        if isinstance(value, datetime):
            return value.isoformat()
        if isinstance(value, Mapping):
            return {str(k): _json_safe(v) for k, v in value.items()}
        if isinstance(value, (list, tuple, set, frozenset)):
            return [_json_safe(v) for v in value]
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        return str(value)

    tool_invoker = _ContextFillingToolInvoker(registry, principal)

    prompt_registry = PromptRegistry.load(repo_root / "prompts")

    # --- a tight run budget: a few model calls, a small token cap.
    # "completes or ends BUDGET_EXCEEDED cleanly" is the asserted
    # outcome below precisely because this budget is deliberately too
    # tight to be a measurement of anything -- it only has to be enough
    # to prove the wiring, never a production number (the production
    # default is design §3.1's 40 steps / 20 model calls / 300k tokens).
    budget = RunBudget(
        max_steps=12,
        max_model_calls=6,
        max_total_tokens=6_000,
        max_cost_micro_usd=300_000,  # $0.30 ceiling; set your own GCP billing alert too.
        max_wall_clock_seconds=90,
    )

    spec = build_spec(
        prompt_registry=prompt_registry,
        mcp_registry=registry,
        tool_roles=dict(REQUIRED_ROLES),
        budget=budget,
    )
    assert spec.agent_id == AGENT_ID
    assert spec.toolset == TOOLSET

    run_id = "run-r6-20-live-smoke"
    gateway.run_budget_policy.register(
        run_id,
        RunBudgetLimits(
            max_total_tokens=budget.max_total_tokens, max_cost_micro_usd=budget.max_cost_micro_usd
        ),
    )
    run_budget_limits_registered = True

    loop = AdkAgentLoop(
        model_gateway=gateway,
        tool_invoker=tool_invoker,
        mcp_registry=registry,
        prompt_registry=prompt_registry,
        clock=SystemClock(),
    )
    run_context = AgentRunContext(
        run_id=run_id,
        tenant_id=tenant_id,
        actor=principal.subject,
        correlation_id="corr-r6-20-live-smoke",
        budget_ledger=BudgetLedger(),
        step_recorder=InMemoryStepRecorder(),
        project_id=project_id,
    )

    assert run_budget_limits_registered  # the gateway refuses an agent_run_id with none (R6-04)

    run = loop.run(
        spec,
        {
            "tenant_id": tenant_id,
            "project_id": project_id,
            "assessment_run_id": assessment_run_id,
        },
        context=run_context,
    )

    # --- the asserted contract: a clean terminal state, not a crash.
    assert run.state in (AgentRunState.COMPLETED, AgentRunState.BUDGET_EXCEEDED), (
        f"expected a clean terminal state, got {run.state.value}: {run.terminal_reason}"
    )

    proposal_valid = False
    if run.state is AgentRunState.COMPLETED:
        assert run.proposal is not None
        # Belt and suspenders: COMPLETED already means
        # complete_with_proposal validated this against NARRATIVE_SCHEMA
        # (R6-11a); re-checking here is the test documenting that fact,
        # not discovering it.
        validate_structured_output(NARRATIVE_SCHEMA, run.proposal)
        proposal_valid = True
    else:
        assert run.proposal is None  # a spent run proposes nothing (R6-11a)

    # --- nothing executed or approved: this run never touched a
    # PROPOSE tool (the toolset is all READ -- asserted above) or any
    # approval/execution module, which this test never imports.
    assert all(
        registry.capability_of(tool_name).value == "READ" for tool_name in TOOLSET
    )

    # --- every model call went through ModelGateway with cost
    # accounting recorded (R5-02b/R6-04): one record per call, not the
    # adapter's own count, and a real registered price rate means a
    # successful call's cost is never the fake's placeholder zero.
    assert call_records, "the real model gateway logged no AiCallRecord at all"
    for record in call_records:
        assert record.provider == "vertex"
        assert record.agent_run_id == run_id
        if record.outcome == "OK":
            assert record.cost_micro_usd > 0, (
                "a real, priced call logged zero cost -- the price table registration is broken"
            )

    total_input_tokens = sum(r.input_tokens for r in call_records)
    total_output_tokens = sum(r.output_tokens for r in call_records)
    total_cost_micro_usd = sum(r.cost_micro_usd for r in call_records)

    print(
        "\nR6-20 live agent smoke test summary\n"
        f"  agent:            {AGENT_ID}\n"
        f"  model:             {settings.model} (provider=vertex)\n"
        f"  model calls made:  {len(call_records)}\n"
        f"  tokens in/out:     {total_input_tokens}/{total_output_tokens}\n"
        f"  cost (micro USD):  {total_cost_micro_usd}\n"
        f"  run state:         {run.state.value}\n"
        f"  proposal valid:    {'yes' if proposal_valid else 'no (run did not complete)'}\n"
    )
