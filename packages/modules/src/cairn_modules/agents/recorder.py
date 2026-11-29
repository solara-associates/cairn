"""R6-15: the real ``StepRecorder`` (``cairn_kits.loop.ports.StepRecorder``)
-- durable persistence plus one audit entry per step (ADR-019 §5, A7.audit-
event), through mechanisms that already exist: ``AgentRunRepository.
append_step`` for persistence, ``cairn_kernel.security.AuditSink`` for
audit. No new logging path.

``operation_class`` is ``OperationClass.READ`` for every step,
unconditionally: an agent step is either a model call (no mutation at
all) or a ``READ``/``PROPOSE`` tool call (``AgentSpec.build`` refuses
anything else, R-AGENT-03) -- a ``PROPOSE`` tool writes a candidate
artefact into CAIRN's own proposal store, which is not one of the
``OperationClass`` mutation classes an approval/execution-gated action
uses (``cairn_kits.loop`` cannot reach that gate at all,
``loop-cannot-execute``). Classifying it as ``READ`` is therefore not a
loophole; there is no higher class this package could reach even by
mistake.
"""

from __future__ import annotations

from cairn_kernel.hex import OperationClass, ProjectId, TenantId
from cairn_kernel.security import AuditEntry, AuditSink

from cairn_kits.loop.contract import AgentStep

from cairn_modules.agents.runs import AgentRunRepository


class PersistingStepRecorder:
    """Wraps an ``AgentRunRepository`` and an ``AuditSink`` behind the
    one method ``AgentLoopPort`` calls per step."""

    def __init__(
        self,
        *,
        repository: AgentRunRepository,
        audit_sink: AuditSink,
        tenant_id: str,
        project_id: str,
        actor: str,
        correlation_id: str,
    ) -> None:
        self._repository = repository
        self._audit_sink = audit_sink
        self._tenant_id = tenant_id
        self._project_id = project_id
        self._actor = actor
        self._correlation_id = correlation_id

    def record(self, run_id: str, step: AgentStep) -> None:
        self._repository.append_step(run_id, step)
        self._audit_sink.append(
            AuditEntry(
                tenant_id=TenantId(self._tenant_id),
                project_id=ProjectId(self._project_id),
                actor=self._actor,
                action=f"agent_step.{step.kind.value.lower()}",
                operation_class=OperationClass.READ,
                payload={"run_id": run_id, "step_index": step.index, **dict(step.detail)},
                correlation_id=self._correlation_id,
            )
        )


__all__ = ["PersistingStepRecorder"]
