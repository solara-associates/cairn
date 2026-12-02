# Live Vertex AI Gemini smoke test (bring your own GCP project)

Status: R6-20, rewritten under the 926 OSS rule -- CAIRN depends on no
Solara-owned cloud project and no Solara-paid model call. This document is
**documentation only**: the one-call walkthrough below adds no test file,
does not run in CI, and is never executed by Solara against
`solara-cairn-dev` or any other Solara account. It is the exact
walkthrough a CAIRN user follows against **their own** GCP project, once,
by hand, to prove `cairn_adapters.model.vertex_gemini.VertexGeminiAdapter`
(R6-06) actually talks to a real Vertex AI Gemini endpoint -- the one
thing every other test in this repository cannot prove, because every
other test runs against `FakeModelAdapter`/`DeterministicAgentLoop` by
design (see `CHANGELOG.md`'s R6 entry).

R6-20 does also ship an automated end-to-end version of this proof,
`tests/live/test_live_agent_smoke.py`, which is opt-in, marked
`live_model`, deselected by the root `pyproject.toml`'s own `addopts`,
and likewise never run in CI or by Solara.

## What this proves, and what it does not

`FakeModelAdapter` is the default `ModelPort` everywhere in this
repository, and `DeterministicAgentLoop` is what every agent test
actually runs against. `VertexGeminiAdapter` is real, shipped code
(request/response translation, residency-checked location, ADC-only
authentication, no API key path -- see the module's own docstring) that
**no test in this repository calls**. Running the steps below once,
against your own project, is the only way to find out whether that
adapter actually works against a real Gemini endpoint. It proves one
call. It does not replace the fake-adapter test suite, and it is not a
load test, a cost benchmark, or a residency audit.

## Prerequisites: your own GCP project

Everything below is your own project, your own credentials, your own
cost. None of it touches a Solara-owned project, account, or billing
line.

1. Enable the Vertex AI API on your project:

   ```
   gcloud services enable aiplatform.googleapis.com --project=<your-project-id>
   ```

2. Authenticate so the Vertex client's application-default-credentials
   path (the only authentication path `VertexGeminiAdapter` has --
   there is no API key anywhere in that module) resolves to you or a
   service account you control:

   ```
   gcloud auth application-default login
   gcloud auth application-default set-quota-project <your-project-id>
   ```

   If you would rather authenticate as a service account, grant it
   `roles/aiplatform.user` -- the least-privilege role that permits
   `generateContent`, and nothing else (no tuning, no dataset access,
   no deployment).

3. Pick a region from `cairn_modules.sovereignty.UK_ALLOWED_REGIONS` --
   `VertexGeminiSettings` refuses any other location at construction
   time (ADR-007's residency choice; see `vertex_gemini.py`'s own
   docstring for why).

4. Pick an exact Gemini model id with a registered price rate in
   `vertex_gemini.py`'s `_KNOWN_PRICE_RATES` (for example,
   `gemini-3.5-flash`, `gemini-3.5-flash-lite`, `gemini-2.5-flash`, or
   `gemini-2.5-pro`; note that older `-002` IDs return `404 NOT_FOUND`
   on Vertex AI in `europe-west2`) -- an unregistered model id fails
   closed in `price_rate_for_model` rather than being silently priced
   at zero. Reverify these rates against Vertex AI's current public
   price list before trusting the cost figure this smoke test reports;
   they are a point-in-time read, not a live lookup.

5. Set the three non-secret settings the adapter validates at
   construction (A5.13 -- a missing one fails at startup, never three
   steps into a run):

   ```
   export CAIRN_VERTEX_PROJECT=<your-project-id>
   export CAIRN_VERTEX_LOCATION=<a UK_ALLOWED_REGIONS region>
   export CAIRN_GEMINI_MODEL=<an exact model id from _KNOWN_PRICE_RATES>
   ```

## The smoke test itself

Save this as `tests/integration/test_vertex_gemini_live.py` **in your own
checkout only** -- it is deliberately not committed to this repository,
so that no CI run and no Solara-operated checkout can ever select it by
accident:

```python
import os

import pytest
from cairn_adapters.model.vertex_gemini import VertexGeminiAdapter, VertexGeminiSettings
from cairn_kernel.model.ports import ModelRequest, SafetyParameters, StructuredOutputExpectation

pytestmark = pytest.mark.live_model

_SCHEMA = StructuredOutputExpectation(
    schema_name="live_smoke.v1",
    schema={
        "type": "object",
        "required": ["answer"],
        "properties": {"answer": {"type": "string"}},
    },
)


@pytest.mark.skipif(
    os.environ.get("CAIRN_LIVE_MODEL_SMOKE") != "1",
    reason="set CAIRN_LIVE_MODEL_SMOKE=1 to make one real Vertex AI call",
)
def test_one_real_vertex_call_returns_a_schema_valid_response() -> None:
    settings = VertexGeminiSettings(
        project=os.environ["CAIRN_VERTEX_PROJECT"],
        location=os.environ["CAIRN_VERTEX_LOCATION"],
        model=os.environ["CAIRN_GEMINI_MODEL"],
    )
    adapter = VertexGeminiAdapter(settings)

    response = adapter.generate(
        ModelRequest(
            prompt="Reply with a JSON object: {\"answer\": \"ok\"}",
            structured_output=_SCHEMA,
            safety=SafetyParameters(max_output_tokens=64),
            tenant_id="live-smoke-tenant",
            correlation_id="live-smoke-correlation",
        )
    )

    assert response.output.get("answer")
    assert response.input_tokens > 0
    assert response.output_tokens > 0
```

Register the marker in your own `pyproject.toml` (or add a local
`pytest.ini`) so `-m live_model` resolves and an unmarked default run
does not pick it up by accident:

```toml
[tool.pytest.ini_options]
markers = ["live_model: makes a real call to a configured model provider"]
```

## Running it

Confirm the default run still collects a non-empty suite and does
**not** select the live test:

```
uv run pytest -q
```

Then make the one real call, by hand, against your own project:

```
CAIRN_LIVE_MODEL_SMOKE=1 uv run pytest -m live_model -q
```

A pass means: one real Vertex AI Gemini call, a schema-valid response,
non-zero input and output token counts, and (via
`cairn_kernel.model.cost.compute_cost_micro_usd` against the price rate
you registered) a non-zero computed cost for that one call.

## Cost and budget

Three things bound the cost of running this, and they are the same
design commitments `docs/specs/r6-operator-actions.md`'s own cost
section already names: the per-run budgets `RunBudget` enforces (five
dimensions, none unbounded), the fact that `FakeModelAdapter` stays the
default everywhere else so nothing else in your deployment calls a real
provider unless you explicitly opt it in the way this runbook does, and
the fact that this is one call with a tiny, fixed prompt. Set a billing
budget alert on your own GCP project before running this, the same way
you would before running any other paid API call for the first time.

## What this does not do

It does not deploy CAIRN. It does not wire a real `AgentLoopPort` run
through `VertexGeminiAdapter` end to end (that composition -- binding a
real `AgentLoopPort`, a real `ModelPort` and a real `ToolInvokerPort`
together -- is the deployment's own composition root to build, per
ADR-019 §2, not something this repository does for you). It is the one
call that proves the adapter itself talks to a real endpoint; everything
above that call is still proven only against `FakeModelAdapter` and
`DeterministicAgentLoop`, as `CHANGELOG.md`'s own R6 entry says plainly.

## The agent-level smoke test (one real launch agent, end to end)

The call above proves the adapter. It does not prove the agent: the
real `AgentLoopPort` implementation (`cairn_adapters.agent_adk.
AdkAgentLoop`), the real `ModelGateway` policy chain (deny-list, rate
limit, circuit breaker, run budget, schema validation, cost accounting)
and the real MCP tool servers, all driving one real launch agent
(`assessment-explainer`, design §3.1 -- the only one of the three whose
whole toolset is `READ`, so a live run here can never reach a tool that
writes anything). Unlike the raw adapter call above, **this test is
committed to the repository** --
`tests/live/test_live_agent_smoke.py` -- because it needs the real
agent spec, the real prompts and the real MCP servers this repository
already ships, not a copy pasted into your own checkout.

It is still opt-in, three times over, and never runs in CI: it is
skipped unless `CAIRN_LIVE_MODEL_TEST=1` **and** the same three Vertex
settings as above are set; it is marked `@pytest.mark.live_model`,
which `pyproject.toml`'s own `addopts` deselects from every bare
`uv run pytest` run (the only form CI ever runs); and
`tests/conformance/test_live_model_test_never_runs_in_ci.py` asserts,
independently, that no CI job ever sets `CAIRN_LIVE_MODEL_TEST` or
overrides that marker selection.

Confirm the default run still collects a non-empty suite and does
**not** select it:

```
uv run pytest -q
```

Then, with ADC authenticated to your own project (step 2 above) and the
three settings exported (step 5 above), run the one command:

```
CAIRN_LIVE_MODEL_TEST=1 uv run pytest tests/live/test_live_agent_smoke.py -m live_model -q -s
```

A pass means: one real agent run drove end to end through
`AdkAgentLoop` and `VertexGeminiAdapter`, via `ModelGateway` as every
other model call in this codebase goes; the run ended `COMPLETED` or
`BUDGET_EXCEEDED` (both are a clean stop -- a tight, deliberately small
budget is what keeps the cost of running this low, not a measurement of
the agent's real needs); a `COMPLETED` run's proposal validated against
the agent's own output schema; every model call it made was logged by
the real `ModelGateway` with a real, non-zero cost; and nothing was
executed, approved, or written anywhere outside this test's own
in-memory fixture. The test prints a short summary (model used, calls
made, tokens in/out, run state, proposal valid yes/no) and nothing of
the prompt or response bodies themselves.

Set a billing budget alert on your own GCP project first, same as
above -- this makes a handful of real calls, not one.

## Recorded live runs

| Date (UTC) | Agent | Model | Region | Outcome | Calls | Tokens (in/out) | Cost (micro-USD) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-01 | `assessment-explainer` | `gemini-3.5-flash` | `europe-west2` | `PASSED` (`COMPLETED`, proposal valid: `yes`) | 2 | 2,345 / 439 | 7,469 |

### Reproducing the 2026-12-01 run

```bash
# 1. Enable Vertex AI on your own GCP project (with a billing budget alert set)
gcloud services enable aiplatform.googleapis.com --project=<your-project-id>

# 2. Authenticate Application Default Credentials
gcloud auth application-default login
gcloud auth application-default set-quota-project <your-project-id>

# 3. Install dependencies and confirm the default suite excludes live_model
uv sync --all-packages --dev
uv run pytest tests/conformance/test_live_model_test_never_runs_in_ci.py -q

# 4. Run the opt-in live agent smoke test
CAIRN_LIVE_MODEL_TEST=1 \
CAIRN_VERTEX_PROJECT=<your-project-id> \
CAIRN_VERTEX_LOCATION=europe-west2 \
CAIRN_GEMINI_MODEL=gemini-3.5-flash \
uv run pytest tests/live/test_live_agent_smoke.py -m live_model -q -s
```
