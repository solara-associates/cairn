"""R6-15: ``FakeAgentRunRepository``'s write-restart-read round trip
(A8.persistence-roundtrip) and its append-only/terminal guards.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from cairn_kernel.errors import NotFoundError, ValidationError
from cairn_kernel.hex import TenantId
from cairn_kernel.tenancy import TenantContext, tenant_scope
from cairn_kits.loop.budget import RunBudget
from cairn_kits.loop.contract import AgentRunState, AgentStep, StepKind
from cairn_modules.agents.runs import FakeAgentRunRepository, QueuedAgentRun

TENANT_ID = "11111111-1111-1111-1111-111111111111"
PROJECT_ID = "22222222-2222-2222-2222-222222222222"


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


@pytest.fixture
def _ambient_tenant_context() -> Iterator[None]:
    with tenant_scope(
        TenantContext(
            tenant_id=TenantId(TENANT_ID),
            project_id=None,
            actor_id="alice",
            actor_roles=("ENGINEER",),
            correlation_id="r6-15-agent-run-repository-test",
        )
    ):
        yield


def _queued(run_id: str = "run-1") -> QueuedAgentRun:
    return QueuedAgentRun(
        run_id=run_id,
        agent_id="assessment-explainer",
        agent_version=1,
        tenant_id=TENANT_ID,
        project_id=PROJECT_ID,
        actor="alice",
        correlation_id="corr-1",
        budget=_budget(),
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_enqueue_starts_pending_with_no_steps(_ambient_tenant_context: None) -> None:
    repo = FakeAgentRunRepository()
    run = repo.enqueue(_queued())
    assert run.state is AgentRunState.PENDING
    assert run.steps == ()


def test_enqueuing_the_same_run_id_twice_is_rejected(_ambient_tenant_context: None) -> None:
    repo = FakeAgentRunRepository()
    repo.enqueue(_queued())
    with pytest.raises(ValidationError):
        repo.enqueue(_queued())


def test_claim_next_pending_moves_to_running_and_is_claimed_once(
    _ambient_tenant_context: None,
) -> None:
    repo = FakeAgentRunRepository()
    repo.enqueue(_queued("run-1"))
    repo.enqueue(_queued("run-2"))

    claimed = repo.claim_next_pending(tenant_id=TENANT_ID)
    assert claimed is not None
    assert claimed.run_id == "run-1"
    assert claimed.state is AgentRunState.RUNNING

    second = repo.claim_next_pending(tenant_id=TENANT_ID)
    assert second is not None
    assert second.run_id == "run-2"

    assert repo.claim_next_pending(tenant_id=TENANT_ID) is None


def test_claim_next_pending_is_scoped_to_its_own_tenant() -> None:
    other_tenant = "99999999-9999-9999-9999-999999999999"
    repo = FakeAgentRunRepository()
    with tenant_scope(
        TenantContext(
            tenant_id=TenantId(other_tenant),
            project_id=None,
            actor_id="bob",
            actor_roles=("ENGINEER",),
            correlation_id="r6-15-other-tenant",
        )
    ):
        repo.enqueue(
            QueuedAgentRun(
                run_id="run-other-tenant",
                agent_id="assessment-explainer",
                agent_version=1,
                tenant_id=other_tenant,
                project_id=PROJECT_ID,
                actor="bob",
                correlation_id="corr-2",
                budget=_budget(),
                created_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
        )
    with tenant_scope(
        TenantContext(
            tenant_id=TenantId(TENANT_ID),
            project_id=None,
            actor_id="alice",
            actor_roles=("ENGINEER",),
            correlation_id="r6-15-agent-run-repository-test",
        )
    ):
        assert repo.claim_next_pending(tenant_id=TENANT_ID) is None


def test_write_restart_read_round_trip_returns_every_step_in_order(
    _ambient_tenant_context: None,
) -> None:
    """The A8.persistence-roundtrip proof: steps appended one at a time
    are returned, via a fresh ``load`` call standing in for "after a
    restart", in exactly the order they were written."""

    repo = FakeAgentRunRepository()
    repo.enqueue(_queued())
    repo.claim_next_pending(tenant_id=TENANT_ID)

    steps = tuple(AgentStep(index=i, kind=StepKind.MODEL_CALL, detail={"i": i}) for i in range(5))
    for step in steps:
        repo.append_step("run-1", step)

    reloaded = repo.load("run-1")
    assert reloaded.steps == steps
    assert [step.index for step in reloaded.steps] == list(range(5))


def test_append_step_out_of_order_is_rejected(_ambient_tenant_context: None) -> None:
    repo = FakeAgentRunRepository()
    repo.enqueue(_queued())
    repo.claim_next_pending(tenant_id=TENANT_ID)
    with pytest.raises(ValidationError):
        repo.append_step("run-1", AgentStep(index=1, kind=StepKind.MODEL_CALL))


def test_complete_persists_terminal_state_and_proposal(_ambient_tenant_context: None) -> None:
    from cairn_kernel.model import StructuredOutputExpectation

    repo = FakeAgentRunRepository()
    repo.enqueue(_queued())
    claimed = repo.claim_next_pending(tenant_id=TENANT_ID)
    assert claimed is not None

    step = AgentStep(index=0, kind=StepKind.MODEL_CALL, detail={"model": "fake-model-v1"})
    repo.append_step("run-1", step)
    run = claimed.with_step(step)

    schema = StructuredOutputExpectation(
        schema_name="agent_proposal.v1",
        schema={"type": "object", "properties": {"ok": {"type": "boolean"}}},
    )

    class _Spec:
        output_schema = schema

    run = run.with_proposal(_Spec(), {"ok": True})
    repo.complete(run)

    loaded = repo.load("run-1")
    assert loaded.state is AgentRunState.COMPLETED
    assert loaded.proposal == {"ok": True}
    assert loaded.steps == (step,)


def test_complete_requires_a_running_stored_run(_ambient_tenant_context: None) -> None:
    repo = FakeAgentRunRepository()
    claimed = repo.enqueue(_queued())
    with pytest.raises(ValidationError):
        # never claimed (still PENDING in storage): complete must reject it.
        repo.complete(claimed.with_state(AgentRunState.RUNNING).with_state(AgentRunState.FAILED))


def test_load_unknown_run_raises_not_found() -> None:
    repo = FakeAgentRunRepository()
    with pytest.raises(NotFoundError):
        repo.load("no-such-run")


def test_queued_info_returns_the_original_project_and_correlation_id(
    _ambient_tenant_context: None,
) -> None:
    repo = FakeAgentRunRepository()
    repo.enqueue(_queued())
    info = repo.queued_info("run-1")
    assert info.project_id == PROJECT_ID
    assert info.correlation_id == "corr-1"
