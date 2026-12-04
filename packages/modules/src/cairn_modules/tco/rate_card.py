"""Loader for the TCO calculator's versioned, dated default-assumptions
table (``pricing/tco-default-assumptions-seed.yaml``).

Mirrors R1-13's ``PriceListRelease`` immutability discipline (one
``source``/``source_date`` per line, a release is never edited once
``PUBLISHED``, a correction publishes a new version) without reusing that
pydantic model directly -- a price-list entry is a GCP SKU
(``provider``/``service``/``sku``/``region``); a default-assumption entry
is a flat day-rate or FTE-month figure with no such shape. Forcing one
into the other's fields would misrepresent what the figure is.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml
from cairn_kernel.errors import ValidationError


@dataclass(frozen=True, slots=True)
class RateCardEntry:
    id: str
    description: str
    unit: str
    unit_amount_minor: int
    currency: str
    source: str
    source_date: date
    notes: str = ""

    def __post_init__(self) -> None:
        if self.unit_amount_minor < 0:
            raise ValidationError(f"rate card entry {self.id} unit_amount_minor cannot be negative")
        if len(self.currency) != 3 or not self.currency.isupper():
            raise ValidationError(
                f"rate card entry {self.id} currency {self.currency!r} must be a 3-letter"
                " uppercase ISO 4217 code"
            )
        if not self.source.strip():
            raise ValidationError(f"rate card entry {self.id} must record a source")


@dataclass(frozen=True, slots=True)
class RateCardRelease:
    version: str
    released_at: datetime
    status: str
    entries: tuple[RateCardEntry, ...]

    def __post_init__(self) -> None:
        if self.released_at.tzinfo is None or self.released_at.utcoffset() is None:
            raise ValidationError(f"rate card release {self.version} released_at must include a timezone")
        if not self.entries:
            raise ValidationError(f"rate card release {self.version} must contain at least one entry")
        ids = [entry.id for entry in self.entries]
        if len(set(ids)) != len(ids):
            raise ValidationError(f"rate card release {self.version} entry ids must be unique")

    def get(self, entry_id: str) -> RateCardEntry:
        for entry in self.entries:
            if entry.id == entry_id:
                return entry
        raise ValidationError(f"rate card release {self.version} has no entry {entry_id!r}")


def load_rate_card_release(path: Path | str) -> RateCardRelease:
    release_path = Path(path)
    try:
        raw = release_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValidationError(f"cannot read rate card release {release_path}: {exc}") from exc

    try:
        payload: Any = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise ValidationError(f"invalid YAML in rate card release {release_path}: {exc}") from exc

    if not isinstance(payload, dict):
        raise ValidationError(f"rate card release {release_path} must be a YAML mapping")

    try:
        entries = tuple(
            RateCardEntry(
                id=entry["id"],
                description=str(entry["description"]).strip(),
                unit=entry["unit"],
                unit_amount_minor=int(entry["unit_amount_minor"]),
                currency=entry["currency"],
                source=str(entry["source"]).strip(),
                source_date=date.fromisoformat(str(entry["source_date"])),
                notes=str(entry.get("notes", "")).strip(),
            )
            for entry in payload["entries"]
        )
        return RateCardRelease(
            version=payload["version"],
            released_at=datetime.fromisoformat(str(payload["released_at"])),
            status=payload["status"],
            entries=entries,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValidationError(f"invalid rate card release {release_path}: {exc}") from exc


__all__ = ["RateCardEntry", "RateCardRelease", "load_rate_card_release"]
