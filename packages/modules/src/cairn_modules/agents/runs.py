"""R6-15: persisting one agent run and its steps (migration 0009,
ADR-019 §5).

Only an in-memory ``AgentRunRepository`` is implemented here. No
deployed database is wired to an agent run yet -- R6-16's routes and
``apps/worker`` both run against this adapter in every test, the same
"in-memory implementations for tests" scope the run sheet names for this
unit. A ``PostgresAgentRunRepository``, against migration 0009's
``agent_run``/``agent_step`` tables, is future work for whichever unit
first wires a deployed agent run to a real database (judgement call,
documented rather than silently assumed -- see ``~/solara/reports/s926/
REPORT-s926.md``).

This module is the one place ``cairn_kits.loop.contract.AgentRun`` is
turned into rows and back; the migration's own constraints (the
PENDING-only-start transition table, the proposal/state biconditional,
append-only steps) are mirrored here only where the in-memory adapter
needs to reject the same thing the database would -- not duplicated for
its own sake.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from cairn_kernel.errors import NotFoundError, ValidationError
from cairn_kernel.hex import TenantId
from cairn_kernel.hex.primitives import Port
from cairn_kernel.tenancy import assert_tenant_allowed, current_tenant_context
from cairn_kits.loop.budget import RunBudget
from cairn_kits.loop.contract import AgentRun, AgentRunState, AgentStep


@dataclass(frozen=True, slots=True)
class QueuedAgentRun:
    """What ``enqueue`` needs to start a ``PENDING`` row: everything
    ``AgentRun`` itself carries, plus ``project_id``, which ADR-019 §1
    scopes a run to but which ``AgentRun`` (``cairn_kits.loop``) does not
    carry as a field -- the repository is the first place it is actually
    required, paired with its run.

    ``budget`` (R6-16) is this run's own effective ``RunBudget`` -- the
    agent's registered default, or a caller's downward-only override --
    carried alongside the run because the worker that eventually drives
    it is a separate process with no other way to learn which budget
    this particular run was started under."""

    run_id: str
    agent_id: str
    agent_version: int
    tenant_id: str
    project_id: str
    actor: str
    correlation_id: str
    budget: RunBudget
    created_at: datetime

    def __post_init__(self) -> None:
        for field_name, value in (
            ("run_id", self.run_id),
            ("agent_id", self.agent_id),
            ("tenant_id", self.tenant_id),
            ("project_id", self.project_id),
            ("actor", self.actor),
            ("correlation_id", self.correlation_id),
        ):
            if not value.strip():
                raise ValidationError(f"queued agent run {field_name} must not be blank")
        if not isinstance(self.agent_version, int) or self.agent_version <= 0:
            raise ValidationError("queued agent run agent_version must be a positive integer")
        if not isinstance(self.budget, RunBudget):
            raise ValidationError("queued agent run budget must be a RunBudget")


class AgentRunRepository(Port, Protocol):
    def enqueue(self, queued: QueuedAgentRun) -> AgentRun:
        """Insert a new ``PENDING`` run with no steps. Raises
        ``ValidationError`` if ``queued.run_id`` is already known."""

    def claim_next_pending(self, *, tenant_id: str) -> AgentRun | None:
        """Atomically move the oldest ``PENDING`` run for ``tenant_id`` to
        ``RUNNING`` and return it, or ``None`` if there is nothing queued.
        A run claimed this way is never handed to a second caller."""

    def append_step(self, run_id: str, step: AgentStep) -> None:
        """Durably record one step. Raises ``ValidationError`` if
        ``step.index`` is not the next expected index for this run --
        the same append-only, monotonic discipline migration 0009's own
        triggers enforce."""

    def complete(self, run: AgentRun) -> None:
        """Persist ``run``'s terminal state, proposal (if any) and
        ``content_hash``. Raises ``ValidationError`` if the stored run is
        not ``RUNNING``, or if ``run``'s own steps disagree with what was
        already recorded via :meth:`append_step`."""

    def load(self, run_id: str) -> AgentRun:
        """Reconstruct the run exactly as recorded: identity, every step
        in order, terminal state and proposal. Raises ``NotFoundError``
        if ``run_id`` is unknown."""

    def queued_info(self, run_id: str) -> QueuedAgentRun:
        """The ``QueuedAgentRun`` this run was started from -- its
        ``project_id`` and ``correlation_id`` in particular, needed by
        callers (the worker, evidence sealing) that must act under the
        run's own project/correlation context but were handed only a
        run id. Raises ``NotFoundError`` if ``run_id`` is unknown."""


@dataclass(slots=True)
class _StoredRun:
    queued: QueuedAgentRun
    run: AgentRun


@dataclass(slots=True)
class FakeAgentRunRepository:
    """Thread-safe, process-local ``AgentRunRepository``. The reference
    adapter for every test in this wave, the same role
    ``FakeTransformationRunRepository``/``InMemoryCheckpointStore`` play
    elsewhere -- and the one this unit's acceptance test exercises for
    its write-restart-read round trip: "restart" here means a second,
    independent read off the same store, exactly as
    ``test_resume_after_crash_does_not_reprocess_completed_files``
    already establishes that pattern means in this codebase."""

    _lock: threading.Lock = field(default_factory=threading.Lock)
    _runs: dict[str, _StoredRun] = field(default_factory=dict)
    _pending_order: list[str] = field(default_factory=list)

    def enqueue(self, queued: QueuedAgentRun) -> AgentRun:
        assert_tenant_allowed(current_tenant_context(), TenantId(queued.tenant_id))
        with self._lock:
            if queued.run_id in self._runs:
                raise ValidationError(f"agent run {queued.run_id} is already enqueued")
            run = AgentRun(
                run_id=queued.run_id,
                agent_id=queued.agent_id,
                agent_version=queued.agent_version,
                tenant_id=queued.tenant_id,
                actor=queued.actor,
                state=AgentRunState.PENDING,
            )
            self._runs[queued.run_id] = _StoredRun(queued=queued, run=run)
            self._pending_order.append(queued.run_id)
            return run

    def claim_next_pending(self, *, tenant_id: str) -> AgentRun | None:
        assert_tenant_allowed(current_tenant_context(), TenantId(tenant_id))
        with self._lock:
            for index, run_id in enumerate(self._pending_order):
                stored = self._runs[run_id]
                if stored.queued.tenant_id != tenant_id:
                    continue
                if stored.run.state is not AgentRunState.PENDING:
                    continue
                stored.run = stored.run.with_state(AgentRunState.RUNNING)
                del self._pending_order[index]
                return stored.run
            return None

    def append_step(self, run_id: str, step: AgentStep) -> None:
        with self._lock:
            stored = self._require(run_id)
            stored.run = stored.run.with_step(step)

    def complete(self, run: AgentRun) -> None:
        with self._lock:
            stored = self._require(run.run_id)
            #: A run reaches COMPLETED/FAILED/BUDGET_EXCEEDED only from
            #: RUNNING (the worker's own terminal states). CANCELLED
            #: (R6-16) is the one exception: a caller may cancel a run
            #: a worker never claimed, so PENDING -> CANCELLED is also
            #: accepted here.
            still_pending_cancel = (
                stored.run.state is AgentRunState.PENDING and run.state is AgentRunState.CANCELLED
            )
            if stored.run.state is not AgentRunState.RUNNING and not still_pending_cancel:
                raise ValidationError(
                    f"agent run {run.run_id} is {stored.run.state.value}; only a RUNNING run"
                    " can be completed, or a PENDING run cancelled"
                )
            if tuple(stored.run.steps) != tuple(run.steps):
                raise ValidationError(
                    f"agent run {run.run_id}: steps recorded via append_step disagree"
                    " with the steps on the run being completed"
                )
            stored.run = run

    def load(self, run_id: str) -> AgentRun:
        with self._lock:
            return self._require(run_id).run

    def queued_info(self, run_id: str) -> QueuedAgentRun:
        with self._lock:
            return self._require(run_id).queued

    def _require(self, run_id: str) -> _StoredRun:
        try:
            return self._runs[run_id]
        except KeyError:
            raise NotFoundError(f"agent run {run_id} not found") from None


__all__ = [
    "AgentRunRepository",
    "FakeAgentRunRepository",
    "QueuedAgentRun",
]
