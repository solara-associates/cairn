"""Tests for the TCO calculator's JSON and markdown export."""

from __future__ import annotations

import json

from cairn_modules.tco import (
    CurrentEstateInputs,
    PatternMigrationInput,
    TcoComparisonAssumptions,
    compute_tco_comparison,
    to_json_dict,
    to_markdown,
)


def _result():
    current = CurrentEstateInputs(
        currency="GBP",
        compute_cost_minor=200_000,
        storage_cost_minor=50_000,
        licence_cost_minor=150_000,
        support_cost_minor=100_000,
        hosting_cost_minor=300_000,
        people_fte=2.0,
        people_cost_minor_per_fte_month=500_000,
    )
    patterns = (
        PatternMigrationInput(
            pattern_id="web-app",
            pattern_name="Three-tier web application",
            migration_effort_days=40,
            target_monthly_cost_minor=600_000,
        ),
    )
    assumptions = TcoComparisonAssumptions(
        growth_rate=0.0, discount_rate=0.0, migration_day_rate_minor=60_000
    )
    return compute_tco_comparison(current, patterns, assumptions)


def test_to_json_dict_round_trips_through_json_dumps() -> None:
    payload = to_json_dict(_result())

    serialized = json.dumps(payload)
    reloaded = json.loads(serialized)

    assert reloaded["currency"] == "GBP"
    assert reloaded["migration_cost_minor"] == 2_400_000
    assert reloaded["payback_period_months"] == 2.0
    assert {h["horizon_years"] for h in reloaded["current_total_by_horizon"]} == {1, 3, 5}
    assert len(reloaded["cost_per_pattern"]) == 1
    assert len(reloaded["sensitivity"]) == 3


def test_to_markdown_is_a_one_page_summary_with_every_total() -> None:
    markdown = to_markdown(_result(), title="Acme Corp TCO comparison")

    assert markdown.startswith("# Acme Corp TCO comparison")
    assert "GBP 216,000.00" in markdown  # 1-year current total
    assert "GBP 96,000.00" in markdown  # 1-year target total
    assert "2.0 months" in markdown
    assert "Three-tier web application" in markdown
    assert "## Sensitivity" in markdown
    assert "## Assumptions" in markdown
