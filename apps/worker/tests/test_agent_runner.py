"""R6-15: ``apps/worker`` actually executing a queued agent run
(A5.12), and the sealed evidence it produces.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from cairn_kernel.evidence import verify_envelope
from cairn_kernel.hex import TenantId
from cairn_kernel.model.ports import StructuredOutputExpectation
from cairn_kernel.security import InMemoryAuditSink, Role
from cairn_kernel.tenancy import TenantContext, tenant_scope
from cairn_kernel.testing import FakeEvidenceSigner, FakeEvidenceVerifier
from cairn_kits.loop import (
    AgentRunState,
    AgentSpec,
    AgentStep,
    DeterministicAgentLoop,
    PromptRegistry,
    RunBudget,
    StepKind,
)
from cairn_kits.mcp import BoundedContextServer, McpRegistry, ToolCapability
from cairn_modules.agents.runs import FakeAgentRunRepository, QueuedAgentRun
from cairn_worker.agent_runner import run_next_queued_agent_run

TENANT_ID = "11111111-1111-1111-1111-111111111111"
PROJECT_ID = "22222222-2222-2222-2222-222222222222"

_OUTPUT_SCHEMA = StructuredOutputExpectation(
    schema_name="demo_proposal.v1",
    schema={
        "type": "object",
        "required": ["summary"],
        "properties": {"summary": {"type": "string"}},
    },
)
_PROPOSAL: dict[str, object] = {"summary": "a proposal"}


@pytest.fixture
def _ambient_tenant_context() -> Iterator[None]:
    with tenant_scope(
        TenantContext(
            tenant_id=TenantId(TENANT_ID),
            project_id=None,
            actor_id="alice",
            actor_roles=("ENGINEER",),
            correlation_id="r6-15-agent-runner-test",
        )
    ):
        yield


def _budget(**overrides: object) -> RunBudget:
    kwargs: dict[str, object] = {
        "max_steps": 10,
        "max_model_calls": 10,
        "max_wall_clock_seconds": 300,
        "max_total_tokens": 100_000,
        "max_cost_micro_usd": 500_000,
    }
    kwargs.update(overrides)
    return RunBudget(**kwargs)  # type: ignore[arg-type]


def _prompt_registry(tmp_path: Path) -> PromptRegistry:
    agent_dir = tmp_path / "demo-agent"
    agent_dir.mkdir()
    (agent_dir / "system.v1.md").write_text(
        "---\nid: demo-agent/system\nversion: 1\n---\n\nbody\n", encoding="utf-8"
    )
    return PromptRegistry.load(tmp_path)


def _mcp_registry() -> McpRegistry:
    registry = McpRegistry()
    registry.register(
        BoundedContextServer(
            context_id="fixture",
            name="fixture",
            tools=("estate.read_estate",),
            capabilities={"estate.read_estate": ToolCapability.READ},
            handle=lambda tool_name, arguments: None,
        )
    )
    return registry


def _spec(prompt_registry: PromptRegistry, **overrides: object) -> AgentSpec:
    kwargs: dict[str, object] = {
        "agent_id": "demo-agent",
        "version": 1,
        "toolset": ("estate.read_estate",),
        "required_role": Role.ENGINEER,
        "prompt_references": (("demo-agent/system", 1),),
        "budget": _budget(),
        "output_schema": _OUTPUT_SCHEMA,
        "prompt_registry": prompt_registry,
        "mcp_registry": _mcp_registry(),
        "tool_roles": {"estate.read_estate": Role.ENGINEER},
    }
    kwargs.update(overrides)
    return AgentSpec.build(**kwargs)  # type: ignore[arg-type]


def _enqueue(
    repository: FakeAgentRunRepository, run_id: str = "run-1", *, budget: RunBudget | None = None
) -> None:
    repository.enqueue(
        QueuedAgentRun(
            run_id=run_id,
            agent_id="demo-agent",
            agent_version=1,
            tenant_id=TENANT_ID,
            project_id=PROJECT_ID,
            actor="alice",
            correlation_id="corr-1",
            budget=budget if budget is not None else _budget(),
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
    )


class _FixedClock:
    def now(self) -> datetime:
        return datetime(2026, 1, 1, tzinfo=UTC)


def test_run_next_queued_agent_run_returns_none_with_nothing_queued(
    tmp_path: Path, _ambient_tenant_context: None
) -> None:
    result = run_next_queued_agent_run(
        repository=FakeAgentRunRepository(),
        agent_loop=DeterministicAgentLoop((), clock=_FixedClock()),
        spec=_spec(_prompt_registry(tmp_path)),
        tenant_id=TENANT_ID,
        inputs={},
        audit_sink=InMemoryAuditSink(),
        signer=FakeEvidenceSigner(),
    )
    assert result is None


def test_completed_run_is_persisted_and_sealed_with_evidence(
    tmp_path: Path, _ambient_tenant_context: None
) -> None:
    repository = FakeAgentRunRepository()
    _enqueue(repository)
    audit_sink = InMemoryAuditSink()
    spec = _spec(_prompt_registry(tmp_path))
    steps = (
        AgentStep(
            index=0,
            kind=StepKind.MODEL_CALL,
            detail={
                "provider": "fake",
                "model": "fake-model-v1",
                "input_tokens": 100,
                "output_tokens": 50,
                "prompt_id": "demo-agent/system",
                "prompt_version": 1,
            },
        ),
        AgentStep(index=1, kind=StepKind.TOOL_CALL, detail={"tool_name": "estate.read_estate"}),
    )
    loop = DeterministicAgentLoop(steps, clock=_FixedClock(), scripted_proposal=_PROPOSAL)

    result = run_next_queued_agent_run(
        repository=repository,
        agent_loop=loop,
        spec=spec,
        tenant_id=TENANT_ID,
        inputs={},
        audit_sink=audit_sink,
        signer=FakeEvidenceSigner(),
    )
    assert result is not None
    run, envelope = result

    assert run.state is AgentRunState.COMPLETED
    assert run.proposal == _PROPOSAL

    persisted = repository.load("run-1")
    assert persisted.state is AgentRunState.COMPLETED
    assert persisted.steps == steps

    # one audit entry per step (A7.audit-event)
    assert len(audit_sink.entries) == 2
    assert all(entry.action.startswith("agent_step.") for entry in audit_sink.entries)

    # evidence verifies, carries every model call's prompt id/version,
    # model id, parameters and cost, and every tool call.
    verification = verify_envelope(envelope, verifier=FakeEvidenceVerifier())
    assert verification.outcome == "PASS"
    assert len(envelope.model_calls) == 1
    call = envelope.model_calls[0]
    assert call["prompt_id"] == "demo-agent/system"
    assert call["prompt_version"] == 1
    assert call["model_id"] == "fake-model-v1"
    assert call["parameters"] == {"input_tokens": 100, "output_tokens": 50}
    assert call["cost_micro_usd"] is not None
    assert len(envelope.provenance) == 1
    assert "estate.read_estate" in envelope.provenance[0].fact_ref


def test_failed_run_is_sealed_too(tmp_path: Path, _ambient_tenant_context: None) -> None:
    """ADR-019 §5: a dead run is evidence, not an absence of it."""

    repository = FakeAgentRunRepository()
    _enqueue(repository)
    spec = _spec(_prompt_registry(tmp_path))
    loop = DeterministicAgentLoop((), clock=_FixedClock(), scripted_proposal=None)

    result = run_next_queued_agent_run(
        repository=repository,
        agent_loop=loop,
        spec=spec,
        tenant_id=TENANT_ID,
        inputs={},
        audit_sink=InMemoryAuditSink(),
        signer=FakeEvidenceSigner(),
    )
    assert result is not None
    run, envelope = result
    assert run.state is AgentRunState.FAILED
    assert envelope.outcome == "FAIL"
    assert verify_envelope(envelope, verifier=FakeEvidenceVerifier()).outcome == "PASS"


def test_budget_exceeded_run_is_sealed_too(tmp_path: Path, _ambient_tenant_context: None) -> None:
    repository = FakeAgentRunRepository()
    _enqueue(repository, budget=_budget(max_steps=1))
    spec = _spec(_prompt_registry(tmp_path), budget=_budget(max_steps=1))
    steps = (
        AgentStep(index=0, kind=StepKind.TOOL_CALL, detail={"tool_name": "estate.read_estate"}),
        AgentStep(index=1, kind=StepKind.TOOL_CALL, detail={"tool_name": "estate.read_estate"}),
    )
    loop = DeterministicAgentLoop(steps, clock=_FixedClock())

    result = run_next_queued_agent_run(
        repository=repository,
        agent_loop=loop,
        spec=spec,
        tenant_id=TENANT_ID,
        inputs={},
        audit_sink=InMemoryAuditSink(),
        signer=FakeEvidenceSigner(),
    )
    assert result is not None
    run, envelope = result
    assert run.state is AgentRunState.BUDGET_EXCEEDED
    assert run.proposal is None
    assert envelope.outcome == "FAIL"


def test_the_queued_runs_own_budget_overrides_the_specs_default(
    tmp_path: Path, _ambient_tenant_context: None
) -> None:
    """R6-16: a start-route budget override is carried on the queued
    run, not on the registered agent spec -- the worker must use the
    former."""

    repository = FakeAgentRunRepository()
    _enqueue(repository, budget=_budget(max_steps=1))
    spec = _spec(_prompt_registry(tmp_path))  # the agent's generous registered default
    steps = (
        AgentStep(index=0, kind=StepKind.TOOL_CALL, detail={"tool_name": "estate.read_estate"}),
        AgentStep(index=1, kind=StepKind.TOOL_CALL, detail={"tool_name": "estate.read_estate"}),
    )
    loop = DeterministicAgentLoop(steps, clock=_FixedClock())

    result = run_next_queued_agent_run(
        repository=repository,
        agent_loop=loop,
        spec=spec,
        tenant_id=TENANT_ID,
        inputs={},
        audit_sink=InMemoryAuditSink(),
        signer=FakeEvidenceSigner(),
    )
    assert result is not None
    run, _envelope = result
    assert run.state is AgentRunState.BUDGET_EXCEEDED


def test_tampering_with_a_recorded_step_is_detected(
    tmp_path: Path, _ambient_tenant_context: None
) -> None:
    """R-EVID-01: tampering with one step's recorded hash is detected."""

    repository = FakeAgentRunRepository()
    _enqueue(repository)
    spec = _spec(_prompt_registry(tmp_path))
    steps = (
        AgentStep(
            index=0,
            kind=StepKind.MODEL_CALL,
            detail={
                "provider": "fake",
                "model": "fake-model-v1",
                "input_tokens": 10,
                "output_tokens": 5,
            },
        ),
    )
    loop = DeterministicAgentLoop(steps, clock=_FixedClock(), scripted_proposal=_PROPOSAL)

    result = run_next_queued_agent_run(
        repository=repository,
        agent_loop=loop,
        spec=spec,
        tenant_id=TENANT_ID,
        inputs={},
        audit_sink=InMemoryAuditSink(),
        signer=FakeEvidenceSigner(),
    )
    assert result is not None
    _run, envelope = result

    tampered = replace(
        envelope,
        model_calls=(
            {
                **envelope.model_calls[0],
                "parameters": {"input_tokens": 999_999, "output_tokens": 5},
            },
        ),
    )

    verification = verify_envelope(tampered, verifier=FakeEvidenceVerifier())
    assert verification.outcome == "FAIL"
    assert not verification.hash_valid
