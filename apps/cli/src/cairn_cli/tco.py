"""``cairn-cli tco``: the TCO calculator's command-line entry point.

A thin argparse wrapper around ``cairn_modules.tco.compute_tco_comparison``
-- every figure the calculator needs is read from plain JSON files the
caller supplies (see docs/specs/tco-calculator.md for the file shapes and
a worked example), with ``migration_day_rate_minor`` and
``people_cost_minor_per_fte_month`` falling back to the versioned default
rate card only when the caller's JSON omits them.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from cairn_modules.tco import (
    CurrentEstateInputs,
    PatternMigrationInput,
    TcoComparisonAssumptions,
    compute_tco_comparison,
    load_rate_card_release,
    to_json_dict,
    to_markdown,
)

DEFAULT_RATE_CARD = "pricing/tco-default-assumptions-seed.yaml"
DEFAULT_HORIZONS_YEARS = (1, 3, 5)


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SystemExit(f"cannot read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise SystemExit(f"invalid JSON in {path}: {exc}") from exc


def _build_current(data: dict[str, Any], rate_card_path: Path) -> CurrentEstateInputs:
    fields = dict(data)
    if "people_cost_minor_per_fte_month" not in fields:
        release = load_rate_card_release(rate_card_path)
        entry = release.get("ops-fte-fully-loaded-monthly-gbp")
        if entry.currency != fields.get("currency"):
            raise SystemExit(
                "current estate currency "
                f"{fields.get('currency')!r} does not match the default rate card's "
                f"{entry.currency!r} -- supply people_cost_minor_per_fte_month explicitly"
            )
        fields["people_cost_minor_per_fte_month"] = entry.unit_amount_minor
    return CurrentEstateInputs(**fields)


def _build_patterns(data: list[dict[str, Any]]) -> tuple[PatternMigrationInput, ...]:
    return tuple(PatternMigrationInput(**item) for item in data)


def _build_assumptions(data: dict[str, Any], rate_card_path: Path) -> TcoComparisonAssumptions:
    fields = dict(data)
    if "migration_day_rate_minor" not in fields:
        release = load_rate_card_release(rate_card_path)
        fields["migration_day_rate_minor"] = release.get("migration-day-rate-gbp").unit_amount_minor
    if "horizons_years" in fields:
        fields["horizons_years"] = tuple(fields["horizons_years"])
    else:
        fields["horizons_years"] = DEFAULT_HORIZONS_YEARS
    return TcoComparisonAssumptions(**fields)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cairn-cli tco", description=__doc__)
    parser.add_argument("--current", type=Path, required=True, help="path to current-estate JSON")
    parser.add_argument("--patterns", type=Path, required=True, help="path to pattern list JSON")
    parser.add_argument("--assumptions", type=Path, required=True, help="path to assumptions JSON")
    parser.add_argument(
        "--rate-card",
        type=Path,
        default=Path(DEFAULT_RATE_CARD),
        help=f"path to the default-assumptions rate card (default: {DEFAULT_RATE_CARD})",
    )
    parser.add_argument("--title", default="TCO comparison", help="title for the markdown summary")
    parser.add_argument("--out-json", type=Path, help="write the JSON result to this path")
    parser.add_argument("--out-markdown", type=Path, help="write the markdown summary to this path")
    return parser


def run(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    current = _build_current(_read_json(args.current), args.rate_card)
    patterns = _build_patterns(_read_json(args.patterns))
    assumptions = _build_assumptions(_read_json(args.assumptions), args.rate_card)

    result = compute_tco_comparison(current, patterns, assumptions)

    wrote_a_file = False
    if args.out_json:
        args.out_json.write_text(json.dumps(to_json_dict(result), indent=2) + "\n", encoding="utf-8")
        wrote_a_file = True
    if args.out_markdown:
        args.out_markdown.write_text(to_markdown(result, title=args.title), encoding="utf-8")
        wrote_a_file = True
    if not wrote_a_file:
        print(json.dumps(to_json_dict(result), indent=2))

    return 0


def main(argv: list[str] | None = None) -> None:
    sys.exit(run(argv))


__all__ = ["build_parser", "main", "run"]
