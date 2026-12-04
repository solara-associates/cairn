"""CAIRN cairn_modules.tco: a total-cost-of-ownership calculator comparing
a client's current estate against its GCP-modernised target, built from
CAIRN's own design patterns (``cairn_modules.design``). See docs/specs/
tco-calculator.md for the model, the worked example and how to update
the pricing table.
"""

from cairn_modules.tco.calculator import (
    SENSITIVITY_BAND,
    compute_tco_comparison,
    cost_per_pattern,
    payback_period_months,
    sensitivity_view,
)
from cairn_modules.tco.model import (
    CurrentEstateInputs,
    HorizonTotal,
    PatternCostLine,
    PatternMigrationInput,
    SensitivityLine,
    TcoComparisonAssumptions,
    TcoComparisonResult,
)
from cairn_modules.tco.rate_card import RateCardEntry, RateCardRelease, load_rate_card_release
from cairn_modules.tco.report import to_json_dict, to_markdown

__all__ = [
    "SENSITIVITY_BAND",
    "CurrentEstateInputs",
    "HorizonTotal",
    "PatternCostLine",
    "PatternMigrationInput",
    "RateCardEntry",
    "RateCardRelease",
    "SensitivityLine",
    "TcoComparisonAssumptions",
    "TcoComparisonResult",
    "compute_tco_comparison",
    "cost_per_pattern",
    "load_rate_card_release",
    "payback_period_months",
    "sensitivity_view",
    "to_json_dict",
    "to_markdown",
]
