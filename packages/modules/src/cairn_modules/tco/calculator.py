"""TCO calculator: pure functions comparing a current estate's monthly run
cost against a GCP-modernised target built from CAIRN design patterns.

Reuses R1-13's exact projection formula (``cairn_modules.finops.tco.
compute_tco``: discount the monthly total once by ``discount_rate``, then
compound ``growth_rate`` per period) rather than inventing a second one --
see ``_project_periods`` below and ``model.py``'s module docstring for why
it is not called directly.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from cairn_modules.tco.model import (
    CurrentEstateInputs,
    HorizonTotal,
    PatternCostLine,
    PatternMigrationInput,
    SensitivityLine,
    TcoComparisonAssumptions,
    TcoComparisonResult,
)

# +/-20% around each driver's base value. A fixed, named band rather than a
# per-driver tuned one -- see docs/specs/tco-calculator.md "Decisions".
SENSITIVITY_BAND = 0.20


def _project_periods(total_minor: int, assumptions: TcoComparisonAssumptions) -> tuple[int, ...]:
    discounted = total_minor * (1 - assumptions.discount_rate)
    return tuple(
        round(discounted * (1 + assumptions.growth_rate) ** period)
        for period in range(1, assumptions.max_horizon_periods + 1)
    )


def _horizon_totals(
    periods: Sequence[int], assumptions: TcoComparisonAssumptions, *, extra_upfront_minor: int = 0
) -> tuple[HorizonTotal, ...]:
    return tuple(
        HorizonTotal(
            horizon_years=years,
            total_minor=sum(periods[: years * 12]) + extra_upfront_minor,
        )
        for years in sorted(assumptions.horizons_years)
    )


def cost_per_pattern(
    patterns: Sequence[PatternMigrationInput], assumptions: TcoComparisonAssumptions
) -> tuple[PatternCostLine, ...]:
    return tuple(
        PatternCostLine(
            pattern_id=pattern.pattern_id,
            pattern_name=pattern.pattern_name,
            migration_cost_minor=round(
                pattern.migration_effort_days * assumptions.migration_day_rate_minor
            ),
            target_monthly_cost_minor=pattern.target_monthly_cost_minor,
            target_annual_cost_minor=pattern.target_monthly_cost_minor * 12,
        )
        for pattern in patterns
    )


def payback_period_months(
    migration_cost_minor: int, current_monthly_minor: int, target_monthly_minor: int
) -> float | None:
    """Months of post-migration savings needed to recover the migration
    cost, or ``None`` if the target does not cost less per month than the
    current estate -- there is then no payback to report, because the
    migration never recovers its cost from run-cost savings alone."""
    monthly_saving = current_monthly_minor - target_monthly_minor
    if monthly_saving <= 0:
        return None
    return migration_cost_minor / monthly_saving


def _net_saving_minor(
    *,
    current_monthly_minor: int,
    target_monthly_minor: int,
    migration_cost_minor: int,
    assumptions: TcoComparisonAssumptions,
    horizon_years: int,
) -> int:
    current_total = sum(_project_periods(current_monthly_minor, assumptions)[: horizon_years * 12])
    target_total = (
        sum(_project_periods(target_monthly_minor, assumptions)[: horizon_years * 12])
        + migration_cost_minor
    )
    return round(current_total - target_total)


def sensitivity_view(
    current: CurrentEstateInputs,
    patterns: Sequence[PatternMigrationInput],
    assumptions: TcoComparisonAssumptions,
) -> tuple[SensitivityLine, ...]:
    """The three biggest monthly (or one-off) cost drivers among the
    inputs, each swung +/-20% with every other figure held constant, and
    the effect on the net saving over the longest requested horizon."""
    longest_years = max(assumptions.horizons_years)
    target_monthly_minor = sum(pattern.target_monthly_cost_minor for pattern in patterns)
    base_migration_cost_minor = sum(line.migration_cost_minor for line in cost_per_pattern(patterns, assumptions))

    drivers: dict[str, int] = {
        "current estate: compute": current.compute_cost_minor,
        "current estate: storage": current.storage_cost_minor,
        "current estate: licences": current.licence_cost_minor,
        "current estate: support": current.support_cost_minor,
        "current estate: hosting / data centre": current.hosting_cost_minor,
        "current estate: people (FTE cost)": current.people_cost_minor,
        "migration effort (one-off)": base_migration_cost_minor,
    }
    top_three = [
        (name, base_value)
        for name, base_value in sorted(drivers.items(), key=lambda item: item[1], reverse=True)
        if base_value > 0
    ][:3]

    def net_saving_at(value: float, *, is_migration: bool, base_value: float) -> int:
        if is_migration:
            return _net_saving_minor(
                current_monthly_minor=current.monthly_total_minor,
                target_monthly_minor=target_monthly_minor,
                migration_cost_minor=round(value),
                assumptions=assumptions,
                horizon_years=longest_years,
            )
        swing_minor = round(value - base_value)
        return _net_saving_minor(
            current_monthly_minor=current.monthly_total_minor + swing_minor,
            target_monthly_minor=target_monthly_minor,
            migration_cost_minor=base_migration_cost_minor,
            assumptions=assumptions,
            horizon_years=longest_years,
        )

    lines: list[SensitivityLine] = []
    for name, base_value in top_three:
        is_migration = name.startswith("migration")
        low_value = base_value * (1 - SENSITIVITY_BAND)
        high_value = base_value * (1 + SENSITIVITY_BAND)

        lines.append(
            SensitivityLine(
                driver=name,
                low_value=low_value,
                base_value=base_value,
                high_value=high_value,
                low_net_saving_minor=net_saving_at(
                    low_value, is_migration=is_migration, base_value=base_value
                ),
                base_net_saving_minor=net_saving_at(
                    base_value, is_migration=is_migration, base_value=base_value
                ),
                high_net_saving_minor=net_saving_at(
                    high_value, is_migration=is_migration, base_value=base_value
                ),
            )
        )
    return tuple(lines)


def compute_tco_comparison(
    current: CurrentEstateInputs,
    patterns: Sequence[PatternMigrationInput],
    assumptions: TcoComparisonAssumptions,
) -> TcoComparisonResult:
    """Compare ``current``'s monthly run cost against the target built
    from ``patterns``, over every horizon in ``assumptions.horizons_years``.

    Pure in its arithmetic: the same ``current``, ``patterns`` and
    ``assumptions`` always produce the same totals, payback period, cost
    per pattern and sensitivity view. Only ``generated_at`` varies between
    calls, and only the report (JSON/markdown export) reads it.
    """
    if not patterns:
        raise ValueError("at least one pattern migration input is required")

    pattern_lines = cost_per_pattern(patterns, assumptions)
    migration_cost_minor = sum(line.migration_cost_minor for line in pattern_lines)
    target_monthly_minor = sum(pattern.target_monthly_cost_minor for pattern in patterns)

    current_periods = _project_periods(current.monthly_total_minor, assumptions)
    target_periods = _project_periods(target_monthly_minor, assumptions)

    payback = payback_period_months(
        migration_cost_minor, current.monthly_total_minor, target_monthly_minor
    )

    return TcoComparisonResult(
        currency=current.currency,
        assumptions=assumptions,
        current_monthly_total_minor=current.monthly_total_minor,
        target_monthly_total_minor=target_monthly_minor,
        migration_cost_minor=migration_cost_minor,
        current_total_by_horizon=_horizon_totals(current_periods, assumptions),
        target_total_by_horizon=_horizon_totals(
            target_periods, assumptions, extra_upfront_minor=migration_cost_minor
        ),
        payback_period_months=payback,
        cost_per_pattern=pattern_lines,
        sensitivity=sensitivity_view(current, patterns, assumptions),
        generated_at=datetime.now(UTC),
    )


__all__ = [
    "SENSITIVITY_BAND",
    "compute_tco_comparison",
    "cost_per_pattern",
    "payback_period_months",
    "sensitivity_view",
]
