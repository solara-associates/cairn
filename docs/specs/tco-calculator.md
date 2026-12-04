# TCO calculator

**Purpose:** compare a client's current estate against its GCP-modernised
target, for use in a CAIRN-based modernisation proposal. Library:
`cairn_modules.tco` (`packages/modules/src/cairn_modules/tco/`). CLI:
`cairn-cli tco` (`apps/cli/src/cairn_cli/tco.py`).

## What it reuses from CAIRN

- **The projection formula.** `cairn_modules.tco.calculator._project_periods`
  is R1-13's exact discount-then-compound formula from
  `cairn_modules.finops.tco.compute_tco` (discount the monthly total once
  by `discount_rate`, then compound `growth_rate` per period), applied to
  each side's monthly total. It is not called directly -- see
  "Decisions" below for why.
- **The pattern catalogue.** `PatternMigrationInput.pattern_id` is meant
  to match a published entry in CAIRN's own pattern catalogue
  (`cairn_contracts.mapping.pattern.Pattern.id`, seeded at
  `patterns/*.yaml`): `web-app`, `data-platform`, `ai-app`,
  `landing-zone`, `event-driven`, `migration`,
  `resilient-multi-region`. A pattern's `target_monthly_cost_minor` is
  expected to be derived from CAIRN's own GCP price list
  (`pricing/gcp-price-list-seed.yaml`, R1-13's `PriceListRelease`) for
  the services that pattern's `outputs` name -- see the worked example.
- **The minor-currency-unit convention.** Every cost figure is in minor
  units (e.g. pence), matching R1-11/R1-13.

## Inputs

### `CurrentEstateInputs` -- one calendar month, by component

| Field | Meaning |
|---|---|
| `currency` | ISO 4217, e.g. `GBP` |
| `compute_cost_minor` | current compute spend |
| `storage_cost_minor` | current storage spend |
| `licence_cost_minor` | current software licence spend |
| `support_cost_minor` | current vendor/support contract spend |
| `hosting_cost_minor` | current data-centre or hosting spend |
| `people_fte` | FTEs operating the current estate |
| `people_cost_minor_per_fte_month` | fully-loaded monthly cost per FTE |

Every figure is the client's own number. None is inferred from CAIRN's
assessment output automatically in this release -- see "What this
release does not do" below.

### `PatternMigrationInput` -- one pattern being applied

| Field | Meaning |
|---|---|
| `pattern_id`, `pattern_name` | identify the CAIRN pattern |
| `migration_effort_days` | one-off effort to apply the pattern |
| `target_monthly_cost_minor` | the pattern's GCP-mapped running cost |

### `TcoComparisonAssumptions`

| Field | Meaning | Default source |
|---|---|---|
| `growth_rate` | annual cost growth, compounded monthly | none -- always supplied |
| `discount_rate` | monthly discount rate | none -- always supplied |
| `migration_day_rate_minor` | day rate for migration effort | `pricing/tco-default-assumptions-seed.yaml` entry `migration-day-rate-gbp`, if omitted |
| `horizons_years` | which horizons to report | `(1, 3, 5)` |

`CurrentEstateInputs.people_cost_minor_per_fte_month` falls back the
same way, to that file's `ops-fte-fully-loaded-monthly-gbp` entry.
**Every one of these defaults is a placeholder a client's own figure
should replace** -- see the pricing table below.

## Outputs

`TcoComparisonResult` carries, for every horizon in `horizons_years`:
cumulative current-estate cost, cumulative GCP-target cost (including
the one-off migration cost, added once, up front, to every horizon),
payback period in months (`None` if the target does not cost less to
run per month), cost per pattern, and a sensitivity view of the three
biggest cost drivers at +/-20%. `cairn_modules.tco.to_json_dict` and
`to_markdown` export it as JSON and as a one-page markdown summary.

## The pricing table

`pricing/tco-default-assumptions-seed.yaml` -- versioned (CalVer,
`YYYY.MM.N`, matching `pricing/gcp-price-list-seed.yaml`), dated, with a
named `source` and `source_date` on every entry:

| Entry | Default | Source | Date |
|---|---|---|---|
| `migration-day-rate-gbp` | GBP 600.00/day | itjobswatch.co.uk, UK "Cloud architect" contract day rate, median of advertised rates, 6 months to 2026-08-20 | 2026-08-20 |
| `ops-fte-fully-loaded-monthly-gbp` | GBP 5,958.33/month | itjobswatch.co.uk, UK "Infrastructure Engineer" median advertised salary (GBP 55,000/year), 6 months to 2026-11-20, loaded at 1.3x for employer NI/pension/overhead | 2026-11-20 |

**How to update it:** add a new, higher `version` with new `entries`,
each carrying its own `source` and `source_date`. Do not edit an entry
under a `status: PUBLISHED` release in place -- the same immutability
rule R1-13's `PriceListRelease` uses, so a correction is always visible
as a new version, not a silent edit. A client's own figure always
overrides these defaults directly (pass it on `CurrentEstateInputs` or
`TcoComparisonAssumptions`); the rate card is read only when the
caller's input omits the figure.

The GCP-side pricing for a pattern's `target_monthly_cost_minor` comes
from the existing `pricing/gcp-price-list-seed.yaml` (R1-13), not a
second table -- see the worked example for how.

## Worked example

A client currently runs a single customer-facing web application
on-premises, and is modernising it onto GCP using CAIRN's `web-app`
pattern (`patterns/web-app.yaml`: Cloud Run, Cloud SQL for PostgreSQL).

**Current estate, per month** (`CurrentEstateInputs`):

| Component | Amount |
|---|---|
| Compute | GBP 2,000.00 |
| Storage | GBP 500.00 |
| Licences | GBP 1,500.00 |
| Support | GBP 1,000.00 |
| Hosting / data centre | GBP 3,000.00 |
| People | 2.0 FTE x GBP 5,000.00/month = GBP 10,000.00 |
| **Monthly total** | **GBP 18,000.00** |

**Target** (`PatternMigrationInput`, one pattern): 40 days of migration
effort at GBP 600.00/day (the default rate card), and a GCP-mapped
running cost of GBP 6,000.00/month -- a Cloud Run service plus a Cloud
SQL for PostgreSQL instance sized for this workload, read from
`pricing/gcp-price-list-seed.yaml`'s `compute-n2-standard-4-europe-west2`
and `cloudsql-db-n1-standard-2-europe-west2` entries at the hours a
month implies, then rounded for this example's readability.

**Assumptions:** `growth_rate = 0.0`, `discount_rate = 0.0` (flat, so
every figure below can be checked by hand), `migration_day_rate_minor`
= the default GBP 600.00/day.

With both rates at zero, every month's cost equals the monthly total,
so each horizon's cumulative cost is simply `monthly_total * horizon_months`:

- Current, 1/3/5-year: `18,000 * 12 = 216,000`; `18,000 * 36 = 648,000`;
  `18,000 * 60 = 1,080,000` GBP.
- Migration cost (one-off): `40 days * GBP 600.00 = GBP 24,000.00`.
- Target, 1/3/5-year: `6,000 * 12 + 24,000 = 96,000`;
  `6,000 * 36 + 24,000 = 240,000`; `6,000 * 60 + 24,000 = 384,000` GBP.
- Saving, 1/3/5-year: `120,000`; `408,000`; `696,000` GBP.
- Payback: monthly saving is `18,000 - 6,000 = 12,000` GBP;
  `24,000 / 12,000 = 2.0 months`.
- Sensitivity (5-year net saving, three biggest drivers -- migration
  effort, people cost, and hosting/data-centre cost -- at +/-20%):

  | Driver | -20% | Base | +20% |
  |---|---|---|---|
  | Migration effort (one-off) | 700,800 | 696,000 | 691,200 |
  | People (FTE cost) | 576,000 | 696,000 | 816,000 |
  | Hosting / data centre | 660,000 | 696,000 | 732,000 |

`packages/modules/tests/test_tco_calculator.py` asserts every one of
these figures in minor units (pence); a reader can check any of them by
hand from the formulas above.

### Reproducing it on the command line

```bash
cat > /tmp/current.json <<'EOF'
{"currency": "GBP", "compute_cost_minor": 200000, "storage_cost_minor": 50000,
 "licence_cost_minor": 150000, "support_cost_minor": 100000,
 "hosting_cost_minor": 300000, "people_fte": 2.0,
 "people_cost_minor_per_fte_month": 500000}
EOF
cat > /tmp/patterns.json <<'EOF'
[{"pattern_id": "web-app", "pattern_name": "Three-tier web application",
  "migration_effort_days": 40, "target_monthly_cost_minor": 600000}]
EOF
cat > /tmp/assumptions.json <<'EOF'
{"growth_rate": 0.0, "discount_rate": 0.0, "migration_day_rate_minor": 60000}
EOF

uv run cairn-cli tco --current /tmp/current.json --patterns /tmp/patterns.json \
  --assumptions /tmp/assumptions.json --out-json /tmp/tco.json --out-markdown /tmp/tco.md
```

## Decisions

Recorded here per the generation-discipline rule to state assumptions
before writing code, where the request's wording did not match what the
repository actually contains:

1. **"22 patterns."** The repository implements **7** patterns (spec
   7.4, `patterns/*.yaml`), not 22. `CLOUD-ARCHITECTURE-PATTERNS.md`
   separately documents 24 patterns (P1-P24) as design evidence only --
   "nothing is reused as code" (that document's own framing). The
   calculator's `pattern_id` is built against the 7 implemented,
   published patterns, since those are what CAIRN's own catalogue
   actually produces; a caller citing one of the 24 documentation-only
   patterns is using an id CAIRN has not published, which is allowed
   (see `PatternMigrationInput`'s docstring) but not validated against
   the catalogue in this release.
2. **No current-estate cost, people-effort or migration-effort schema
   existed anywhere in the codebase before this change** (confirmed by
   reading `cairn_contracts.estate.model`, `cairn_modules.planning.
   roadmap`, and the pattern contracts). `CurrentEstateInputs`,
   `PatternMigrationInput` and `TcoComparisonAssumptions` are new,
   added in `cairn_modules.tco.model` rather than extended onto an
   existing contract, since none of sections 7-13 of the technical
   specification claims this shape and extending one would have implied
   a contract change this feature does not need.
3. **The projection formula is duplicated, not called, from
   `compute_tco`.** `compute_tco`'s result type stamps a GCP
   `PriceListRelease`'s version and timestamp for provenance. The
   current estate's on-premises total has no GCP price list behind it,
   and forcing one in just to satisfy the type would misrepresent where
   the number came from. The four-line formula itself is reused
   verbatim; only the wrapping result type is not.
4. **Monthly totals are not threaded through `CostBaseline`/
   `CostRecord`.** Those model billing history already ingested for a
   tenant CAIRN is assessing. A proposal-stage comparison has no such
   ingested history on either side -- see `calculator.py`'s module
   docstring.
5. **Sensitivity picks the three biggest drivers by value**, among the
   current estate's six cost components plus the one-off migration
   cost, rather than a fixed three -- "the three biggest drivers" is
   read literally. The swing band is a fixed +/-20%, not tuned per
   driver, since the request named no specific band and a fixed,
   documented one is simpler than an invented one.
6. **The default day rate and FTE cost are UK, GBP figures** sourced
   from itjobswatch.co.uk (see the pricing table above), matching the
   existing `pricing/gcp-price-list-seed.yaml`'s GBP/europe-west2
   convention. A client outside the UK, or with their own numbers,
   overrides both directly.
7. **No new ADR.** This is new application-level composition over
   existing kernel/contracts primitives, not a change to a contract in
   sections 7-13 of the technical specification, so `CONTRIBUTING.md`'s
   "a change to a contract needs an ADR" does not apply.

## What this release does not do

- It does not read CAIRN's estate-ingestion or posture-assessment output
  automatically to populate `CurrentEstateInputs` -- that would require
  a mapping from `Resource.facts`/`CostRecord` to these six cost
  components, which no existing CAIRN output carries today (see
  "Decisions" #2). A caller fills in `CurrentEstateInputs` from their
  own assessment, BOM/RVTools export, or finance team's figures.
- It does not validate `pattern_id` against the published pattern
  catalogue.
- It does not call any pricing API, live or otherwise -- every figure
  not supplied by the caller comes from the versioned file above.

## Publishing

Code and docs only, as scoped. Before this ships as part of a tagged
CAIRN release:

- Add a `[Unreleased]` entry to `CHANGELOG.md` under the next tagged
  release (done as part of this PR).
- Decide whether `pricing/tco-default-assumptions-seed.yaml`'s GBP/UK
  defaults should gain additional currency/region variants before
  external use -- currently GBP-only, matching the existing GCP price
  list.
- No package version bump or PyPI/registry publish is needed:
  `cairn-cli` and `cairn-modules` are not published as standalone
  packages (`docs/release-process.md`); this ships as part of the next
  repository-level tag, which only Allan creates.
