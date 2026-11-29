"""R6-15: the worker-side entrypoint that actually drives one queued
agent run to completion (A5.12: no fire-and-forget -- a queued run is
claimed, driven and sealed by this function, never started and left
unsupervised).

``run_next_queued_agent_run`` claims the oldest ``PENDING`` run for one
tenant from an ``AgentRunRepository``, drives it through an
``AgentLoopPort`` with a ``PersistingStepRecorder`` bound to that same
repository and an ``AuditSink`` (so every step is durable and audited as
it happens, not only once the run finishes), persists the terminal
state via :meth:`AgentRunRepository.complete`, and seals one signed
evidence envelope regardless of outcome -- ``COMPLETED``, ``FAILED`` or
``BUDGET_EXCEEDED`` are all sealed (ADR-019 §5).

Like ``cairn_worker.assessment.advance_assessment_run``, this module has
no polling loop of its own: how a deployment decides *when* to call this
(a scheduled hit, a queue-triggered invocation) is that deployment's own
decision, not this function's.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

from cairn_kernel.evidence import EvidenceEnvelope, EvidenceSigner
from cairn_kernel.model.cost import ModelPriceTable
from cairn_kernel.security import AuditSink
from cairn_kits.loop.budget import BudgetLedger
from cairn_kits.loop.contract import AgentRun, AgentSpec
from cairn_kits.loop.ports import AgentLoopPort, AgentRunContext
from cairn_modules.agents.evidence import build_agent_run_evidence_package
from cairn_modules.agents.recorder import PersistingStepRecorder
from cairn_modules.agents.runs import AgentRunRepository


def run_next_queued_agent_run(
    *,
    repository: AgentRunRepository,
    agent_loop: AgentLoopPort,
    spec: AgentSpec,
    tenant_id: str,
    inputs: dict[str, object],
    audit_sink: AuditSink,
    signer: EvidenceSigner,
    price_table: ModelPriceTable | None = None,
    previous_evidence_hash: str | None = None,
) -> tuple[AgentRun, EvidenceEnvelope] | None:
    """Claim and run the next ``PENDING`` run for ``tenant_id`` against
    ``spec``. Returns ``None`` if nothing was queued, otherwise the
    terminal ``AgentRun`` and its sealed evidence envelope.

    ``spec`` is the caller's: this function trusts that the claimed
    run's ``agent_id``/``agent_version`` match the spec the caller is
    about to drive it with (the composition root picks one worker
    process per agent, the same way ``cairn_worker.assessment`` is wired
    per run kind) -- it does not re-resolve a spec from a registry
    itself, which would need a registry this package does not own.
    ``spec.budget`` is overridden with the queued run's own
    ``QueuedAgentRun.budget`` (R6-16: a run's effective budget may be a
    caller's downward-only override of the agent's registered default,
    decided once at start time by ``routes_agents.py``, not re-decided
    here).
    """

    claimed = repository.claim_next_pending(tenant_id=tenant_id)
    if claimed is None:
        return None

    queued = repository.queued_info(claimed.run_id)
    effective_spec = replace(spec, budget=queued.budget)
    step_recorder = PersistingStepRecorder(
        repository=repository,
        audit_sink=audit_sink,
        tenant_id=queued.tenant_id,
        project_id=queued.project_id,
        actor=queued.actor,
        correlation_id=queued.correlation_id,
    )
    context = AgentRunContext(
        run_id=claimed.run_id,
        tenant_id=queued.tenant_id,
        actor=queued.actor,
        correlation_id=queued.correlation_id,
        budget_ledger=BudgetLedger(),
        step_recorder=step_recorder,
        project_id=queued.project_id,
    )

    terminal_run = agent_loop.run(effective_spec, inputs, context=context)
    repository.complete(terminal_run)

    envelope = build_agent_run_evidence_package(
        terminal_run,
        project_id=queued.project_id,
        package_id=f"agent-run-{claimed.run_id}",
        signer=signer,
        created_at=datetime.now(UTC),
        price_table=price_table,
        previous_hash=previous_evidence_hash,
    )
    return terminal_run, envelope


__all__ = ["run_next_queued_agent_run"]
