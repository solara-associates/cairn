"""Tests for ``cairn-cli tco`` (``cairn_cli.tco``)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from cairn_cli import main
from cairn_cli.tco import run

REPO_ROOT = Path(__file__).resolve().parents[3]
RATE_CARD_PATH = REPO_ROOT / "pricing" / "tco-default-assumptions-seed.yaml"

CURRENT = {
    "currency": "GBP",
    "compute_cost_minor": 200_000,
    "storage_cost_minor": 50_000,
    "licence_cost_minor": 150_000,
    "support_cost_minor": 100_000,
    "hosting_cost_minor": 300_000,
    "people_fte": 2.0,
    "people_cost_minor_per_fte_month": 500_000,
}
PATTERNS = [
    {
        "pattern_id": "web-app",
        "pattern_name": "Three-tier web application",
        "migration_effort_days": 40,
        "target_monthly_cost_minor": 600_000,
    }
]
ASSUMPTIONS = {
    "growth_rate": 0.0,
    "discount_rate": 0.0,
    "migration_day_rate_minor": 60_000,
}


def _write_inputs(tmp_path: Path) -> tuple[Path, Path, Path]:
    current_path = tmp_path / "current.json"
    patterns_path = tmp_path / "patterns.json"
    assumptions_path = tmp_path / "assumptions.json"
    current_path.write_text(json.dumps(CURRENT), encoding="utf-8")
    patterns_path.write_text(json.dumps(PATTERNS), encoding="utf-8")
    assumptions_path.write_text(json.dumps(ASSUMPTIONS), encoding="utf-8")
    return current_path, patterns_path, assumptions_path


def test_run_prints_json_to_stdout_by_default(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    current_path, patterns_path, assumptions_path = _write_inputs(tmp_path)

    exit_code = run(
        [
            "--current",
            str(current_path),
            "--patterns",
            str(patterns_path),
            "--assumptions",
            str(assumptions_path),
            "--rate-card",
            str(RATE_CARD_PATH),
        ]
    )

    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["migration_cost_minor"] == 2_400_000
    assert payload["payback_period_months"] == 2.0


def test_run_writes_json_and_markdown_files(tmp_path: Path) -> None:
    current_path, patterns_path, assumptions_path = _write_inputs(tmp_path)
    out_json = tmp_path / "tco.json"
    out_markdown = tmp_path / "tco.md"

    exit_code = run(
        [
            "--current",
            str(current_path),
            "--patterns",
            str(patterns_path),
            "--assumptions",
            str(assumptions_path),
            "--rate-card",
            str(RATE_CARD_PATH),
            "--out-json",
            str(out_json),
            "--out-markdown",
            str(out_markdown),
        ]
    )

    assert exit_code == 0
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["migration_cost_minor"] == 2_400_000
    assert out_markdown.read_text(encoding="utf-8").startswith("# TCO comparison")


def test_run_falls_back_to_the_rate_card_for_missing_figures(tmp_path: Path) -> None:
    current_path = tmp_path / "current.json"
    patterns_path = tmp_path / "patterns.json"
    assumptions_path = tmp_path / "assumptions.json"
    current_without_people_rate = dict(CURRENT)
    del current_without_people_rate["people_cost_minor_per_fte_month"]
    assumptions_without_day_rate = {"growth_rate": 0.0, "discount_rate": 0.0}

    current_path.write_text(json.dumps(current_without_people_rate), encoding="utf-8")
    patterns_path.write_text(json.dumps(PATTERNS), encoding="utf-8")
    assumptions_path.write_text(json.dumps(assumptions_without_day_rate), encoding="utf-8")

    exit_code = run(
        [
            "--current",
            str(current_path),
            "--patterns",
            str(patterns_path),
            "--assumptions",
            str(assumptions_path),
            "--rate-card",
            str(RATE_CARD_PATH),
        ]
    )

    assert exit_code == 0


def test_main_dispatches_to_the_tco_subcommand(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    current_path, patterns_path, assumptions_path = _write_inputs(tmp_path)

    with pytest.raises(SystemExit) as exc_info:
        main(
            [
                "tco",
                "--current",
                str(current_path),
                "--patterns",
                str(patterns_path),
                "--assumptions",
                str(assumptions_path),
                "--rate-card",
                str(RATE_CARD_PATH),
            ]
        )

    assert exc_info.value.code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["currency"] == "GBP"


def test_main_rejects_an_unknown_command(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["not-a-real-command"])

    assert exc_info.value.code == 2
