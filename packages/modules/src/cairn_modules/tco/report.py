"""JSON and one-page markdown export for a ``TcoComparisonResult``, for use
in a modernisation proposal (see docs/specs/tco-calculator.md)."""

from __future__ import annotations

from typing import Any

from cairn_modules.tco.model import TcoComparisonResult


def _minor_to_major(amount_minor: int) -> float:
    return amount_minor / 100


def _fmt(amount_minor: int, currency: str) -> str:
    return f"{currency} {_minor_to_major(amount_minor):,.2f}"


def to_json_dict(result: TcoComparisonResult) -> dict[str, Any]:
    """A plain, JSON-serializable dict -- pass to ``json.dumps`` directly."""
    return {
        "currency": result.currency,
        "assumptions": {
            "growth_rate": result.assumptions.growth_rate,
            "discount_rate": result.assumptions.discount_rate,
            "migration_day_rate_minor": result.assumptions.migration_day_rate_minor,
            "horizons_years": list(result.assumptions.horizons_years),
        },
        "current_monthly_total_minor": result.current_monthly_total_minor,
        "target_monthly_total_minor": result.target_monthly_total_minor,
        "migration_cost_minor": result.migration_cost_minor,
        "current_total_by_horizon": [
            {"horizon_years": h.horizon_years, "total_minor": h.total_minor}
            for h in result.current_total_by_horizon
        ],
        "target_total_by_horizon": [
            {"horizon_years": h.horizon_years, "total_minor": h.total_minor}
            for h in result.target_total_by_horizon
        ],
        "payback_period_months": result.payback_period_months,
        "cost_per_pattern": [
            {
                "pattern_id": line.pattern_id,
                "pattern_name": line.pattern_name,
                "migration_cost_minor": line.migration_cost_minor,
                "target_monthly_cost_minor": line.target_monthly_cost_minor,
                "target_annual_cost_minor": line.target_annual_cost_minor,
            }
            for line in result.cost_per_pattern
        ],
        "sensitivity": [
            {
                "driver": line.driver,
                "low_value": line.low_value,
                "base_value": line.base_value,
                "high_value": line.high_value,
                "low_net_saving_minor": line.low_net_saving_minor,
                "base_net_saving_minor": line.base_net_saving_minor,
                "high_net_saving_minor": line.high_net_saving_minor,
            }
            for line in result.sensitivity
        ],
        "generated_at": result.generated_at.isoformat(),
    }


def to_markdown(result: TcoComparisonResult, *, title: str = "TCO comparison") -> str:
    """A one-page proposal summary. Every number here is reproduced from
    ``to_json_dict(result)`` -- this is a rendering, not a second
    calculation."""
    currency = result.currency
    lines: list[str] = [f"# {title}", ""]
    lines.append(f"_Generated {result.generated_at.date().isoformat()}._")
    lines.append("")

    lines.append("## Total cost of ownership")
    lines.append("")
    lines.append("| Horizon | Current estate | GCP target (incl. one-off migration) | Saving |")
    lines.append("|---|---|---|---|")
    current_by_years = {h.horizon_years: h.total_minor for h in result.current_total_by_horizon}
    target_by_years = {h.horizon_years: h.total_minor for h in result.target_total_by_horizon}
    for years in sorted(current_by_years):
        current_total = current_by_years[years]
        target_total = target_by_years[years]
        saving = current_total - target_total
        lines.append(
            f"| {years}-year | {_fmt(current_total, currency)} | {_fmt(target_total, currency)} "
            f"| {_fmt(saving, currency)} |"
        )
    lines.append("")

    lines.append("## Payback period")
    lines.append("")
    if result.payback_period_months is None:
        lines.append(
            "Not reached: the target's monthly run cost is not lower than the current "
            "estate's, so the one-off migration cost is not recovered from run-cost savings alone."
        )
    else:
        lines.append(f"{result.payback_period_months:.1f} months from go-live.")
    lines.append("")

    lines.append("## Cost per pattern")
    lines.append("")
    lines.append("| Pattern | Migration cost (one-off) | Target monthly cost | Target annual cost |")
    lines.append("|---|---|---|---|")
    for line in result.cost_per_pattern:
        lines.append(
            f"| {line.pattern_name} | {_fmt(line.migration_cost_minor, currency)} "
            f"| {_fmt(line.target_monthly_cost_minor, currency)} "
            f"| {_fmt(line.target_annual_cost_minor, currency)} |"
        )
    lines.append("")

    longest_years = max(current_by_years)
    lines.append(f"## Sensitivity: {longest_years}-year net saving (biggest drivers, +/-20%)")
    lines.append("")
    lines.append("| Driver | -20% | Base | +20% |")
    lines.append("|---|---|---|---|")
    for line in result.sensitivity:
        lines.append(
            f"| {line.driver} | {_fmt(line.low_net_saving_minor, currency)} "
            f"| {_fmt(line.base_net_saving_minor, currency)} "
            f"| {_fmt(line.high_net_saving_minor, currency)} |"
        )
    lines.append("")

    lines.append("## Assumptions")
    lines.append("")
    lines.append(f"- Annual cost growth: {result.assumptions.growth_rate:.1%}")
    lines.append(f"- Discount rate: {result.assumptions.discount_rate:.1%}")
    lines.append(
        "- Migration day rate: "
        f"{_fmt(result.assumptions.migration_day_rate_minor, currency)} per day"
    )
    lines.append(
        "- One-off migration cost is added in full to every horizon's GCP target total "
        "(it is incurred once, before any horizon's run-cost savings begin)."
    )
    lines.append("")

    return "\n".join(lines)


__all__ = ["to_json_dict", "to_markdown"]
