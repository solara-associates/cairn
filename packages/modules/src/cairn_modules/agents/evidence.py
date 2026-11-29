"""R6-15: sealing one signed evidence envelope per agent run (ADR-019
§5), through the same ``cairn_kernel.evidence.seal_evidence`` machinery
``cairn_modules.transformation.evidence.build_transformation_evidence_package``
already reuses -- no new hashing, signing, canonicalization or chain
logic, and no cloud credential or KMS call made by this module. A run
that ends ``FAILED`` or ``BUDGET_EXCEEDED`` is sealed too (ADR-019 §5:
"a dead run is evidence, not an absence of it") -- this function takes
no branch on ``run.state`` beyond choosing the envelope's ``outcome``.

``model_calls`` carries, per ``MODEL_CALL`` step, exactly what ADR-019
§5 and the run sheet's R6-15 acceptance test both name: prompt id and
version, model id, parameters (the provider and token counts the step
actually recorded) and cost -- computed from those token counts through
``cairn_kernel.model.cost``, the same real per-call pricing R6-06's
``ModelGateway`` already uses, never a second pricing mechanism.
``provenance`` carries every ``TOOL_CALL`` step and its result
reference.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from cairn_kernel.errors import ModelPriceUnavailableError
from cairn_kernel.evidence import (
    EvidenceEnvelope,
    EvidenceOutput,
    EvidenceSigner,
    EvidenceSubject,
    ProvenanceRecord,
    payload_hash,
    seal_evidence,
)
from cairn_kernel.model.cost import ModelPriceTable, compute_cost_micro_usd, default_price_table
from cairn_kits.loop.contract import AgentRun, StepKind

EVIDENCE_SUBJECT_KIND = "agent_run"
PRODUCER = {"name": "cairn-agent-loop", "version": "r6-15-v1"}


def _outcome(run: AgentRun) -> str:
    return "PASS" if run.state.value == "COMPLETED" else "FAIL"


def _model_call_entry(
    step_index: int, detail: Mapping[str, object], table: ModelPriceTable
) -> dict[str, object]:
    provider = str(detail.get("provider", ""))
    model = str(detail.get("model", ""))
    input_tokens = int(detail.get("input_tokens", 0) or 0)
    output_tokens = int(detail.get("output_tokens", 0) or 0)
    cost_micro_usd: int | None
    try:
        cost_micro_usd = compute_cost_micro_usd(
            table,
            provider=provider,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
    except ModelPriceUnavailableError:
        cost_micro_usd = None
    return {
        "step_index": step_index,
        "prompt_id": detail.get("prompt_id"),
        "prompt_version": detail.get("prompt_version"),
        "model_id": model,
        "provider": provider,
        "parameters": {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        },
        "cost_micro_usd": cost_micro_usd,
    }


def build_agent_run_evidence_package(
    run: AgentRun,
    *,
    project_id: str,
    package_id: str,
    signer: EvidenceSigner,
    created_at: datetime,
    price_table: ModelPriceTable | None = None,
    previous_hash: str | None = None,
) -> EvidenceEnvelope:
    table = price_table if price_table is not None else default_price_table()
    subject = EvidenceSubject(kind=EVIDENCE_SUBJECT_KIND, id=run.run_id)

    model_calls: list[Mapping[str, object]] = []
    provenance: list[ProvenanceRecord] = []
    for step in run.steps:
        if step.kind is StepKind.MODEL_CALL:
            model_calls.append(_model_call_entry(step.index, step.detail, table))
        else:
            tool_name = str(step.detail.get("tool_name", ""))
            provenance.append(
                ProvenanceRecord(
                    fact_ref=f"agent_step:{run.run_id}:{step.index}:{tool_name}",
                    source="cairn-agent-loop",
                )
            )

    outputs: tuple[EvidenceOutput, ...] = ()
    if run.proposal is not None:
        outputs = (
            EvidenceOutput(
                kind="agent_proposal",
                ref=run.run_id,
                hash=payload_hash(dict(run.proposal)),
            ),
        )

    return seal_evidence(
        signer=signer,
        package_id=package_id,
        tenant_id=run.tenant_id,
        project_id=project_id,
        subject=subject,
        created_at=created_at,
        producer=PRODUCER,
        provenance=tuple(provenance),
        model_calls=tuple(model_calls),
        outputs=outputs,
        outcome=_outcome(run),
        previous_hash=previous_hash,
    )


__all__ = ["EVIDENCE_SUBJECT_KIND", "PRODUCER", "build_agent_run_evidence_package"]
