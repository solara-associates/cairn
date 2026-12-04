"""TCO calculator: a client's current estate versus its GCP-modernised
target, for use in a modernisation proposal (see docs/specs/tco-
calculator.md).

Deliberately does not thread either side's monthly total through R1-12's
``CostBaseline``/``CostRecord``: those model billing history already
ingested for a tenant CAIRN is assessing (``cairn_contracts.estate.
CostRecord``). A proposal-stage TCO comparison has no such ingested
billing history on either side -- the current estate's monthly cost is
supplied by the client (often from a BOM/RVTools export CAIRN's own
ingestion adapters already parsed, or from their finance team directly),
and the target's monthly cost has never been billed, because the client
has not bought it yet. Building synthetic ``CostRecord``s purely to
satisfy that type would need fabricated tenant/account/provenance fields
``compute_tco`` never reads, so the two monthly totals are carried as
plain integers instead. What *is* reused, in ``calculator.py``, is R1-13's
exact discount-then-compound projection formula.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from cairn_kernel.errors import ValidationError


def _require_iso_currency(value: str, *, field_name: str) -> None:
    if len(value) != 3 or not value.isupper() or not value.isalpha():
        raise ValidationError(
            f"{field_name} {value!r} must be a 3-letter uppercase ISO 4217 code"
        )


def _require_non_negative(value: float, *, field_name: str) -> None:
    if value < 0:
        raise ValidationError(f"{field_name} cannot be negative")


@dataclass(frozen=True, slots=True)
class CurrentEstateInputs:
    """One calendar month's current-estate running cost, by component.

    All ``*_minor`` figures are minor currency units (e.g. pence), matching
    R1-11/R1-13's existing minor-unit convention. Every component defaults
    to whatever the client's own figures say; none is inferred.
    """

    currency: str
    compute_cost_minor: int
    storage_cost_minor: int
    licence_cost_minor: int
    support_cost_minor: int
    hosting_cost_minor: int
    people_fte: float
    people_cost_minor_per_fte_month: int

    def __post_init__(self) -> None:
        _require_iso_currency(self.currency, field_name="current estate currency")
        for field_name, value in (
            ("current estate compute_cost_minor", self.compute_cost_minor),
            ("current estate storage_cost_minor", self.storage_cost_minor),
            ("current estate licence_cost_minor", self.licence_cost_minor),
            ("current estate support_cost_minor", self.support_cost_minor),
            ("current estate hosting_cost_minor", self.hosting_cost_minor),
            ("current estate people_fte", self.people_fte),
            (
                "current estate people_cost_minor_per_fte_month",
                self.people_cost_minor_per_fte_month,
            ),
        ):
            _require_non_negative(value, field_name=field_name)

    @property
    def people_cost_minor(self) -> int:
        return round(self.people_fte * self.people_cost_minor_per_fte_month)

    @property
    def monthly_total_minor(self) -> int:
        return (
            self.compute_cost_minor
            + self.storage_cost_minor
            + self.licence_cost_minor
            + self.support_cost_minor
            + self.hosting_cost_minor
            + self.people_cost_minor
        )


@dataclass(frozen=True, slots=True)
class PatternMigrationInput:
    """One CAIRN design pattern's migration effort and GCP-mapped running
    cost once modernised.

    ``pattern_id`` is expected to match a published entry in CAIRN's own
    pattern catalogue (``cairn_contracts.mapping.pattern.Pattern.id``, the
    7 seed patterns under ``patterns/*.yaml``) so a proposal's "cost per
    pattern" line is traceable back to a design decision CAIRN already
    recorded. It is not validated against the catalogue here -- a caller
    using a pattern id CAIRN has not published is their decision, not an
    error this dataclass can catch in isolation.
    """

    pattern_id: str
    pattern_name: str
    migration_effort_days: float
    target_monthly_cost_minor: int

    def __post_init__(self) -> None:
        if not self.pattern_id.strip():
            raise ValidationError("pattern migration input pattern_id is required")
        if not self.pattern_name.strip():
            raise ValidationError("pattern migration input pattern_name is required")
        _require_non_negative(
            self.migration_effort_days, field_name="pattern migration_effort_days"
        )
        _require_non_negative(
            self.target_monthly_cost_minor, field_name="pattern target_monthly_cost_minor"
        )


@dataclass(frozen=True, slots=True)
class TcoComparisonAssumptions:
    """Every assumption a current-vs-target comparison depends on, named
    and explicit -- never a hidden default (matching R1-13's
    ``TcoAssumptions`` discipline, which this mirrors rather than
    reuses directly: see ``calculator.py``'s module docstring)."""

    growth_rate: float
    discount_rate: float
    migration_day_rate_minor: int
    horizons_years: tuple[int, ...] = (1, 3, 5)

    def __post_init__(self) -> None:
        if not -1.0 < self.growth_rate:
            raise ValidationError("growth_rate cannot reduce a period's cost below zero")
        if not 0.0 <= self.discount_rate < 1.0:
            raise ValidationError("discount_rate must be in [0.0, 1.0)")
        _require_non_negative(
            self.migration_day_rate_minor, field_name="migration_day_rate_minor"
        )
        if not self.horizons_years:
            raise ValidationError("horizons_years must list at least one horizon")
        if any(years < 1 for years in self.horizons_years):
            raise ValidationError("horizons_years entries must each be at least 1 year")

    @property
    def max_horizon_periods(self) -> int:
        return max(self.horizons_years) * 12


@dataclass(frozen=True, slots=True)
class HorizonTotal:
    """The cumulative cost from month 1 through ``horizon_years``."""

    horizon_years: int
    total_minor: int


@dataclass(frozen=True, slots=True)
class PatternCostLine:
    pattern_id: str
    pattern_name: str
    migration_cost_minor: int
    target_monthly_cost_minor: int
    target_annual_cost_minor: int


@dataclass(frozen=True, slots=True)
class SensitivityLine:
    """One driver's effect on the longest horizon's net saving, at a fixed
    +/-20% band around its base value (see docs/specs/tco-calculator.md
    "Decisions" for why 20%, not a per-driver tuned band)."""

    driver: str
    low_value: float
    base_value: float
    high_value: float
    low_net_saving_minor: int
    base_net_saving_minor: int
    high_net_saving_minor: int


@dataclass(frozen=True, slots=True)
class TcoComparisonResult:
    """A reproducible current-vs-target TCO comparison: the same inputs
    and assumptions always produce an identical result (no clock, no
    randomness, no mutable state in how it is computed -- ``generated_at``
    is the one exception, recorded for the report only)."""

    currency: str
    assumptions: TcoComparisonAssumptions
    current_monthly_total_minor: int
    target_monthly_total_minor: int
    migration_cost_minor: int
    current_total_by_horizon: tuple[HorizonTotal, ...]
    target_total_by_horizon: tuple[HorizonTotal, ...]
    payback_period_months: float | None
    cost_per_pattern: tuple[PatternCostLine, ...]
    sensitivity: tuple[SensitivityLine, ...]
    generated_at: datetime


__all__ = [
    "CurrentEstateInputs",
    "HorizonTotal",
    "PatternCostLine",
    "PatternMigrationInput",
    "SensitivityLine",
    "TcoComparisonAssumptions",
    "TcoComparisonResult",
]
