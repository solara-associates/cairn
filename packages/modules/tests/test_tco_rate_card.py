"""Tests for the TCO calculator's default-assumptions rate card loader."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from cairn_kernel.errors import ValidationError
from cairn_modules.tco import load_rate_card_release

REPO_ROOT = Path(__file__).resolve().parents[3]
SEED_PATH = REPO_ROOT / "pricing" / "tco-default-assumptions-seed.yaml"


def test_loads_the_seed_rate_card() -> None:
    release = load_rate_card_release(SEED_PATH)

    assert release.version == "2026.12.1"
    assert release.status == "PUBLISHED"
    assert len(release.entries) == 2


def test_every_entry_carries_a_source_and_a_date() -> None:
    release = load_rate_card_release(SEED_PATH)

    for entry in release.entries:
        assert entry.source
        assert isinstance(entry.source_date, date)


def test_get_returns_the_named_entry() -> None:
    release = load_rate_card_release(SEED_PATH)

    day_rate = release.get("migration-day-rate-gbp")
    assert day_rate.unit == "day"
    assert day_rate.unit_amount_minor == 60_000
    assert day_rate.currency == "GBP"

    fte_rate = release.get("ops-fte-fully-loaded-monthly-gbp")
    assert fte_rate.unit == "fte-month"
    assert fte_rate.unit_amount_minor == 595_833


def test_unknown_entry_id_raises() -> None:
    release = load_rate_card_release(SEED_PATH)

    with pytest.raises(ValidationError, match="no entry"):
        release.get("not-a-real-entry")


def test_missing_file_raises() -> None:
    with pytest.raises(ValidationError, match="cannot read"):
        load_rate_card_release(REPO_ROOT / "pricing" / "does-not-exist.yaml")
