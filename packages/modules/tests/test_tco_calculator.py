"""Tests for the TCO calculator (``cairn_modules.tco``).

The scenario here is exactly docs/specs/tco-calculator.md's worked
example, with ``growth_rate`` and ``discount_rate`` both zero so every
expected figure below can be checked by hand: see that document's
"Worked example" section for the arithmetic.
"""

from __future__ import annotations

import pytest
from cairn_kernel.errors import ValidationError
from cairn_modules.tco import (
    CurrentEstateInputs,
    PatternMigrationInput,
    TcoComparisonAssumptions,
    compute_tco_comparison,
)


def _current(**overrides: object) -> CurrentEstateInputs:
    fields: dict = {
        "currency": "GBP",
        "compute_cost_minor": 200_000,
        "storage_cost_minor": 50_000,
        "licence_cost_minor": 150_000,
        "support_cost_minor": 100_000,
        "hosting_cost_minor": 300_000,
        "people_fte": 2.0,
        "people_cost_minor_per_fte_month": 500_000,
    }
    fields.update(overrides)
    return CurrentEstateInputs(**fields)


def _patterns(**overrides: object) -> tuple[PatternMigrationInput, ...]:
    fields: dict = {
        "pattern_id": "web-app",
        "pattern_name": "Three-tier web application",
        "migration_effort_days": 40,
        "target_monthly_cost_minor": 600_000,
    }
    fields.update(overrides)
    return (PatternMigrationInput(**fields),)


def _assumptions(**overrides: object) -> TcoComparisonAssumptions:
    fields: dict = {
        "growth_rate": 0.0,
        "discount_rate": 0.0,
        "migration_day_rate_minor": 60_000,
    }
    fields.update(overrides)
    return TcoComparisonAssumptions(**fields)


# --- the worked example, by hand -------------------------------------------


def test_current_estate_monthly_total() -> None:
    assert _current().monthly_total_minor == 1_800_000


def test_worked_example_horizon_totals() -> None:
    result = compute_tco_comparison(_current(), _patterns(), _assumptions())

    current_by_years = {h.horizon_years: h.total_minor for h in result.current_total_by_horizon}
    target_by_years = {h.horizon_years: h.total_minor for h in result.target_total_by_horizon}

    assert current_by_years == {1: 21_600_000, 3: 64_800_000, 5: 108_000_000}
    assert target_by_years == {1: 9_600_000, 3: 24_000_000, 5: 38_400_000}


def test_worked_example_migration_cost_and_payback() -> None:
    result = compute_tco_comparison(_current(), _patterns(), _assumptions())

    assert result.migration_cost_minor == 2_400_000
    assert result.payback_period_months == pytest.approx(2.0)


def test_worked_example_cost_per_pattern() -> None:
    result = compute_tco_comparison(_current(), _patterns(), _assumptions())

    assert len(result.cost_per_pattern) == 1
    line = result.cost_per_pattern[0]
    assert line.pattern_id == "web-app"
    assert line.migration_cost_minor == 2_400_000
    assert line.target_monthly_cost_minor == 600_000
    assert line.target_annual_cost_minor == 7_200_000


def test_worked_example_sensitivity_drivers_and_values() -> None:
    result = compute_tco_comparison(_current(), _patterns(), _assumptions())

    by_driver = {line.driver: line for line in result.sensitivity}
    assert set(by_driver) == {
        "migration effort (one-off)",
        "current estate: people (FTE cost)",
        "current estate: hosting / data centre",
    }

    migration = by_driver["migration effort (one-off)"]
    assert migration.base_net_saving_minor == 69_600_000
    assert migration.low_net_saving_minor == 70_080_000
    assert migration.high_net_saving_minor == 69_120_000

    people = by_driver["current estate: people (FTE cost)"]
    assert people.base_net_saving_minor == 69_600_000
    assert people.low_net_saving_minor == 57_600_000
    assert people.high_net_saving_minor == 81_600_000

    hosting = by_driver["current estate: hosting / data centre"]
    assert hosting.base_net_saving_minor == 69_600_000
    assert hosting.low_net_saving_minor == 66_000_000
    assert hosting.high_net_saving_minor == 73_200_000


# --- reproducibility and general properties --------------------------------


def test_same_inputs_produce_an_identical_result_every_run() -> None:
    current, patterns, assumptions = _current(), _patterns(), _assumptions()

    first = compute_tco_comparison(current, patterns, assumptions)
    second = compute_tco_comparison(current, patterns, assumptions)

    assert first.current_total_by_horizon == second.current_total_by_horizon
    assert first.target_total_by_horizon == second.target_total_by_horizon
    assert first.migration_cost_minor == second.migration_cost_minor
    assert first.sensitivity == second.sensitivity


def test_growth_rate_increases_the_projection() -> None:
    flat = compute_tco_comparison(_current(), _patterns(), _assumptions(growth_rate=0.0))
    growing = compute_tco_comparison(_current(), _patterns(), _assumptions(growth_rate=0.05))

    flat_5yr = next(h.total_minor for h in flat.current_total_by_horizon if h.horizon_years == 5)
    growing_5yr = next(
        h.total_minor for h in growing.current_total_by_horizon if h.horizon_years == 5
    )
    assert growing_5yr > flat_5yr


def test_no_payback_when_target_is_not_cheaper() -> None:
    expensive_pattern = _patterns(target_monthly_cost_minor=2_000_000)
    result = compute_tco_comparison(_current(), expensive_pattern, _assumptions())

    assert result.payback_period_months is None


def test_at_least_one_pattern_is_required() -> None:
    with pytest.raises(ValueError, match="at least one pattern"):
        compute_tco_comparison(_current(), (), _assumptions())


# --- validation --------------------------------------------------------------


@pytest.mark.parametrize(
    "overrides",
    [
        {"compute_cost_minor": -1},
        {"people_fte": -1},
        {"currency": "gbp"},
        {"currency": "GB"},
    ],
)
def test_current_estate_rejects_nonsensical_values(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _current(**overrides)


@pytest.mark.parametrize(
    "overrides",
    [
        {"migration_effort_days": -1},
        {"target_monthly_cost_minor": -1},
        {"pattern_id": ""},
    ],
)
def test_pattern_input_rejects_nonsensical_values(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _patterns(**overrides)


@pytest.mark.parametrize(
    "overrides",
    [
        {"growth_rate": -1.0},
        {"discount_rate": 1.0},
        {"discount_rate": -0.1},
        {"migration_day_rate_minor": -1},
        {"horizons_years": ()},
        {"horizons_years": (0,)},
    ],
)
def test_assumptions_reject_nonsensical_values(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _assumptions(**overrides)
