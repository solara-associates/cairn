# Changelog

All notable changes to this project are documented here, in [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) format.

This project follows the pre-1.0 versioning scheme in `docs/release-process.md`: `0.MINOR.PATCH`, where MINOR tracks a completed R-number milestone and breaking changes may occur between minors.

## [Unreleased]

### Added

- **TCO calculator (`cairn_modules.tco`, `cairn-cli tco`).** Compares a client's current estate against its GCP-modernised target, for use in a modernisation proposal. Reuses R1-13's discount/growth projection formula and CAIRN's own pattern catalogue and GCP price list rather than a parallel costing model. Outputs 1/3/5-year TCO for both sides, payback period, cost per pattern and a sensitivity view of the three biggest cost drivers, exported as JSON or a one-page markdown summary. Every pricing assumption not supplied by the caller comes from a new, versioned, dated and sourced table (`pricing/tco-default-assumptions-seed.yaml`), overridable field by field. See `docs/specs/tco-calculator.md` for the model and a worked example.

### Fixed

- **First live Vertex AI Gemini smoke test (`tests/live/test_live_agent_smoke.py`) — passed after fixing live-model integration gaps.**
  - **Run record (2026-12-01):** `assessment-explainer` on `gemini-3.5-flash` in `europe-west2` (bring-your-own GCP project, ADC auth) — **PASSED** (`run state: COMPLETED`, `proposal valid: yes`, 2 model calls, 2,345 input / 439 output tokens, 7,469 micro-USD). Reproducible steps are documented in `docs/runbooks/vertex-live-smoke-test.md`.
  - `cairn_adapters.model.vertex_gemini`: added active Vertex AI model IDs (`gemini-3.5-flash`, `gemini-3.5-flash-lite`, `gemini-2.5-flash`, `gemini-2.5-pro`) to `_KNOWN_PRICE_RATES` (the previous `-002` IDs return `404 NOT_FOUND` on Vertex AI) and made `thinking_budget` configurable on `VertexGeminiSettings` (optional `CAIRN_GEMINI_THINKING_BUDGET`, default `0`) so thinking tokens on Gemini thinking models do not truncate structured JSON responses under `max_output_tokens`.
  - `cairn_adapters.agent_adk`: constrained `kind` in `AGENT_TURN_EXPECTATION` to `enum: ["tool_call", "final"]`, added `build_agent_turn_expectation(allowed_tools, proposal_schema)` so live models see the agent's declared `spec.toolset` and `spec.output_schema` (normalizing bare `type: array` properties with `items` for Vertex AI), and returned tool-argument `ValidationError`s as `{"error": ...}` tool results so the loop can self-correct within `RunBudget` while still failing closed on authorization/capability errors.

## [0.6.0] - 2026-11-30

### Added

- **The integration-boundary proof now asserts what is true (ADR-020).** The contract test under `tests/contract/` is renamed `test_integration_boundaries.py` -- its old name asserted a claim that stopped being true, and, because that name contained the very string the test forbids repo-wide, no other file could cite it in prose without failing it. It now proves three groups of claims instead of one: the commercial policy substrate is **absent** (the original three scans, unchanged in substance); **VAID is present and confined to core** (one package imports the library, one manifest declares it with an upper bound, and it really is imported, so confinement cannot pass by VAID having disappeared); and that substrate **could only ever attach behind the port** -- the port exists with ADR-020 §4's four concerns, the only implementations of its shape in the shipped tree are the port and the kernel's no-op default (detected *structurally*, so an adapter cannot land under another name unnoticed), the port's module imports nothing but `cairn_kernel` and the standard library, and no kernel flow depends on it.

  The repo-wide text scan now asks **git** which files are tracked, rather than walking the filesystem -- which is what its name and docstring always claimed. It had been failing locally for anyone with an untracked file in their working copy while passing in CI, where a fresh checkout has none; a test that only fails on developers' machines is one people learn to ignore.

  `docs/specs/r5-integration-boundaries.md` is updated to match, as that document's own rule ("update this document first, then add the code") requires: VAID's attach point 1 is recorded as now in use, the other system's status as unchanged but with the port built, and the two things attach point 1 did not anticipate -- attenuating scope, and proof of possession not being checked at an in-process seam -- named explicitly.

- **A governance port, with a no-op default (ADR-020 §4).** `cairn_kernel.governance` defines the port an optional external policy substrate attaches behind: a policy decision before a tool call, a budget check, a revocation check, and a record of what was decided. `evaluate_tool_call` composes the three checks in one fixed order (revocation, then policy, then budget), first denial wins, and the decision is recorded exactly once whether allowed or denied. An adapter that raises **denies** -- nothing is caught, because a governance layer that fails open is worse than none.

  **CAIRN works fully without it.** `NoOpGovernance` allows everything and records nothing, is the bound default at both call sites, and is what every other test in this repository runs against -- so the no-governance path is the tested path, not an untested fallback. Wired at two seams for two different reasons: `McpGateway.call_tool` (the choke point every caller passes, and the only place that knows a tool's declared `READ`/`PROPOSE` capability) and `DeterministicAgentLoop` (which sees `MODEL_CALL` steps the gateway never does, and carries the `run_id`/`project_id`/`correlation_id` a `Principal` cannot). Governance is consulted **after** authentication and the role check and never instead of them: it is an extra layer that can only subtract authority, so nothing bound there can let through a call `authorize` would have refused.

  **No adapter, client, SDK or commercial code for any external governance system is added** -- that comes later, from that system's own side. A denial in the agent loop ends the run `FAILED` with the reason on `terminal_reason`, rather than raising: a run refused by policy part-way through is a run outcome, not a crash.

- **VAID at the MCP gateway (ADR-020 §3, now Accepted).** A caller may present a **VAID** -- a verifiable agent identity with attenuating delegation -- instead of, or in addition to, today's bearer token. `cairn_kernel.vaid` verifies it offline against a pinned trust anchor using the published open-source `vaid-mint` library (pinned `>=0.11,<0.12`, no vendored copy), derives the `Principal` and narrowed scope it carries, and hands that principal to the existing `ToolHandle` path. **Scope can only ever shrink**, on two axes: inside the credential, where a hop widening scope, capabilities, tenant or lifetime relative to its parent is refused even when every document in the chain is individually authentic; and against the bearer token presented alongside it, whose tenant must match and whose roles the VAID's must be a subset of. An unparseable, untrusted, inauthentic, expired or revoked VAID -- or one whose revocation status cannot be determined -- is refused before `authorize` and therefore before the registry.

  **VAID is off by default.** `CAIRN_VAID_ENABLED` unset binds no VAID authenticator, a presented VAID is then refused for want of a pinned anchor, and **callers presenting a bearer token keep today's authentication unchanged**. Enabled-but-unconfigured fails at startup, never with nothing pinned.

  Not implemented, and named rather than skipped: request-level proof of possession (there is no HTTP request at this in-process seam to bind a signature to) and delegation chains that cross issuer kernel keys (no consent attestation is carried, so such a chain is refused). The integration-boundary contract test under `tests/contract/` changes accordingly: VAID is no longer asserted absent -- it is asserted **present and confined to `cairn_kernel`** -- while that file's other half, the negative proof for the system ADR-020 §4 leaves unimplemented, is untouched and still holds.

- **R6 agentic release design.** `ADR-019` (Accepted) decides what an agent is in CAIRN: a bounded plan-act-observe loop, scoped to one project, whose only output is a proposal that a human or a policy must approve. `docs/specs/r6-agentic-design.md`, `docs/specs/r6-run-sheet.md` and `docs/specs/r6-operator-actions.md` design and sequence everything below.

- **The agent loop contract, budgets and prompts-as-artefacts (R6-01 to R6-05).** `cairn_kits.loop` now holds a real, framework-free contract: `AgentSpec`, `AgentRun`, `AgentStep`, the `AgentRunState` state machine (`PENDING`/`RUNNING`/`COMPLETED`/`FAILED`/`BUDGET_EXCEEDED`/`CANCELLED`), `RunBudget` and `BudgetLedger` (five required dimensions, no field defaults to unbounded, debit-before-attempt), and `PromptRegistry` (prompts are versioned files under `prompts/`, never an inline string at a model call -- A6.prompts). A toolset may only name `READ`/`PROPOSE` tools, checked at `AgentSpec.build()` and again before every invocation; `cairn_kits.loop` structurally cannot reach approval or execution authority (`loop-cannot-execute`, enforced by an AST import test and an import-linter contract).

- **Two `AgentLoopPort` implementations: ADK, and a deterministic replay (R6-06, R6-07).** `cairn_adapters.agent_adk.AdkAgentLoop` drives Google's Agent Development Kit (A1's default framework) behind the port (A6.port -- no ADK type appears outside this one package); every model call it makes is routed through the existing `ModelGateway`, so no agent call bypasses the deny-list, rate limiter, circuit breaker, schema validation or cost accounting. `cairn_adapters.model.vertex_gemini.VertexGeminiAdapter` is a real Vertex AI Gemini `ModelPort` adapter (ADC only, no API key, residency-checked) -- registered, startup-validated, and **never called**: `FakeModelAdapter` stays the default, and no test in this repository, including this release's own, has made a real call to Vertex AI or any other model provider. `cairn_kits.loop.DeterministicAgentLoop` replays a scripted step sequence against the same budget/recorder machinery, and is what every test in this release actually runs against.

- **The remaining seven MCP servers and the propagation fix (R6-08 to R6-11, ADR-020).** `estate`, `mappings`, `ingestion` (which also carries the four `assessment` read tools), `finops`, `tenancy`, `design` and `transformation` are now registered bounded-context servers, bringing the total to eight of ADR-011's eight names. Every tool declares a `READ`/`PROPOSE` capability and a required role, and every server has an instantiate-and-call smoke test. Fixed alongside: `ToolHandle` now carries the gateway's own authenticated `Principal` through to every handler (ADR-020 §1/§2), so tenant-scope checks depend on what was actually authenticated, never on a caller-supplied `tenant_id` argument -- closing a gap R6-09's own PR had flagged.

- **The three launch agents (R6-12, R6-13, R6-14).** `cairn_modules.agents.assessment_explainer`, `.design_proposer` and `.modernize_proposer`: each builds an `AgentSpec`, drives it through `AgentLoopPort`, validates the resulting proposal against its own domain contract, and persists or routes it -- an invalid proposal is rejected and never persisted, in all three. None approves anything; `check_separation_of_duties`/`check_agent_cannot_approve` keep the starting principal out of its own approval.

- **Agent run persistence, the worker, the API and the console (R6-15 to R6-17).** Migrations 0009/0010 add `agent_run`/`agent_step` (forced RLS, append-only steps, a database-level mirror of the domain state machine including `CANCELLED`). `apps/worker.run_next_queued_agent_run` claims and drives one queued run to completion with no fire-and-forget, recording every step to audit and sealing one signed evidence envelope per run regardless of outcome. `apps/api` gains the five routes design §8.1 names (idempotent start, run/steps/proposal reads, cancel) -- no approve/reject route exists on an agent run. `apps/console` gains the three screens design §8.2 names. Two things this wave does not build, named rather than left to be discovered: a Postgres-backed `AgentRunRepository` (an in-memory one is what every test, including the worker's and the API's, runs against), and the link from a completed run to the real artefact its proposal becomes (the proposal response carries a static per-agent approval-endpoint template, not a live artefact id).

- **A2A cards for the three launch agents (R6-18).** Each publishes `propose_only: true`, its output schema name, budget, required role and approval endpoint, built only from a real `AgentSpec` and failing closed if no approval endpoint is registered for it. The seven per-server cards are unchanged.

**CAIRN is agentic against deterministic and fake adapters only.** Every agent, budget, prompt, persistence and console path above is real code with real tests -- but `FakeModelAdapter` is still the only `ModelPort` any test calls, `DeterministicAgentLoop` is what every agent test actually runs against, and no module in this repository has ever made a real call to Vertex AI or any other model provider. The one thing that would prove the ADK adapter against a real provider -- R6-20's live smoke test (`tests/live/test_live_agent_smoke.py`) -- is now written, and has not been run here. It is opt-in three times over and never runs in CI: it is skipped unless `CAIRN_LIVE_MODEL_TEST=1` and all three Vertex settings are set, it is marked `live_model` and deselected by the root `pyproject.toml`'s own `addopts`, and `tests/conformance/test_live_model_test_never_runs_in_ci.py` asserts independently that the CI workflow neither sets that variable nor selects that marker. Running it requires GCP operator actions (`docs/specs/r6-operator-actions.md`) that are explicitly out of scope for this open-source project: CAIRN depends on no Solara-owned cloud project and no Solara-paid model call. Whether that test is ever executed is a user's decision, against their own GCP project (`docs/runbooks/vertex-live-smoke-test.md`) -- never an action this repository or its CI takes. Until a user runs that smoke test themselves, "agentic" means exactly what is tested: a real framework, real budgets, real persistence and a real API/console, proven against a fake model.

### Hygiene

- **Launch-readiness pass (s928).** `README.md` and `SECURITY.md` named R6 and its real status for the first time (both had been last updated for `v0.5.0` and said nothing about R6, an omission rather than a false claim, but stale against `main`); the OSS rule is now stated plainly in `README.md` (CAIRN never calls Solara-owned cloud infrastructure; bring your own cloud project and model credentials). `docs/third-party-licenses.md` gained the three direct Python dependencies R6 added and this file had never listed (`google-adk`, `google-genai`, `vaid-mint`, all Apache-2.0). A full-history secrets scan (`gitleaks detect --log-opts="--all"`) and a repo-wide and full-history search for prior-engagement company names and known prior-work codenames both came back clean.

### Known limitations (carried forward, unchanged)

- Everything named in the `[Unreleased]`/R6 section above under "CAIRN is agentic against deterministic and fake adapters only" still holds: no Postgres-backed `AgentRunRepository`, no composition root wiring a real `AgentSpec` catalogue, no link from a completed run to the artefact its proposal becomes, and no real-model proof of the ADK adapter.
- R4's real-cloud proofs and a Postgres-backed agent run repository remain the two largest gaps before a genuinely agentic, real-cloud release.

## [0.5.0] - 2026-11-24

First tagged release. Everything in it has been built and tested against deterministic fake adapters and one synthetic cloud estate. **No code in this repository has ever executed a write against a real cloud account.** Do not point this at a production environment.

### Added

- **Kernel (R0)** -- domain model, provider ports, signed hash-chained evidence envelopes, append-only audit ledger, multi-tenant Postgres with forced row-level security, conformance suite.
- **Assess (R1)** -- estate ingestion, posture checks against a control catalogue, cost/TCO baselines, 6R classification, signed evidence packages.
- **Design (R2)** -- target architecture generation, equivalence mappings, migration plans, pattern library, diagram and plan export.
- **Modernize (R3)** -- clean-room transformation engine for Terraform and Python, with unified-diff review, a Rust patcher and static validation.
- **Govern (R4, partial)** -- risk-tier policy engine, `ProviderExecutionPort` contract, GCP adapter skeleton, Terraform plan orchestration, rollback/compensation engine and approval console. All fake-adapter tested; the real-cloud proofs have not started.
- **Operate (R5)** -- FinOps, LLMOps, MLOps, resilience and sovereignty operate loops, MCP/A2A surfaces, and a first vertical accelerator pack. Complete, but built and tested only against fake/deterministic adapters and one synthetic cloud estate -- no real-cloud operate action has executed anywhere in this codebase.
- `make build` now runs as part of `make test`, so a single documented command sequence (`make bootstrap`, `make build`, `make test`) produces a green run from a clean clone.
- README gains a "Development" section with the exact local build/test commands, and states plainly that the `docker compose` quickstart needs no database.

### Fixed

- The console's nginx configuration (both the built image's default and the local quickstart's dev overlay) did not proxy any `/v1/*` API route to the API container -- every API call from the console silently received the console's own `index.html` instead of JSON, breaking every screen beyond sign-in. Both configs now proxy `/v1/` to the API, consistent with the existing `/healthz`/`/readyz` proxying.
- The local quickstart's OIDC flow never requested the `groups` scope, so dex never populated a `groups` claim and the API-side `CAIRN_OIDC_ROLES_CLAIM=groups` mapping found nothing -- every authenticated request resolved to zero roles and every RBAC-gated route returned `Forbidden`. The console's requested scope now includes `groups`.
- The bundled local demo identity held only `VIEWER`+`ENGINEER`, which cannot create a project (`TENANT_ADMIN`-only per the role model) -- leaving the quickstart's own "explore the read-only assessment screens" promise unreachable, since nothing seeds an initial project. The demo identity now also carries `TENANT_ADMIN`; this is a local, single-developer convenience only, not a real deployment's security posture.

### Removed

- `docs/specs/history-rewrite-spec.md`, superseded by `docs/specs/oss-launch-decisions.md`'s D0 (resolved 2026-11-20): the history rewrite it specified was determined unnecessary, and the document's own blob-hash inventory was no longer reachable in this repository's history.

### Hygiene

- Replaced the real GCP project identifier `solara-cairn-dev`/`-exec` with a neutral `<gcp-project-id>` placeholder in `docs/r4-acceptance.md`, `docs/specs/oss-launch-decisions.md` and a source comment in `cairn_modules.sovereignty.residency_sweep`.
- Renamed a prior-work codename and its description to neutral names across the architecture catalogue, the technical spec, a pattern definition, a contract test fixture and a mapping-registry test.
- Replaced two placeholder/sample email addresses (`REPLACE_ME@solara.associates` in a Terraform example, `alice@gmail.com` in a scanner test fixture) with `example.com` addresses.
- Removed remaining prior-work banking content that the previous pass had renamed rather than removed, in full, from `CAIRN-TECHNICAL-IMPLEMENTATION-SPEC.md`, `CLOUD-ARCHITECTURE-PATTERNS.md`, `docs/specs/reference-register.md`, the `analytics` design pattern (deleted entirely, including its test fixture) and the `data-platform` pattern's evidence citation (pattern kept).

### Known limitations

- No governed customer-environment write exists anywhere in this codebase. R4's production adapter is deliberately unreachable through the execution gate (spec §5.4).
- R4's real-cloud proofs require a GCP project, IAM bindings and plan approvals that do not yet exist.
- `R-COV-01` (per-package coverage floor) is a pending conformance rule under an exception expiring 2027-03-31; there is no enforced coverage gate today.
- One console end-to-end test (design-journey regenerate) is quarantined for flakiness rather than fixed.
- The `docker compose` quickstart runs no database and is a local development convenience only -- it is not a deployment topology, and its data does not persist across restarts.
- No hosted service. No support or warranty promise without a separate engagement.
