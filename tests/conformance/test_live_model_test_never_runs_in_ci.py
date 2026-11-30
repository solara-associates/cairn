"""R6-20: asserts, independently of ``pyproject.toml``'s own
``addopts``, that CI can never run
``tests/live/test_live_agent_smoke.py`` -- the opt-in live agent smoke
test that makes one real Vertex AI Gemini call. Two separate reasons
this test can never run unattended is the point: this file would have
to be edited *and* ``pyproject.toml``'s ``addopts`` would have to be
edited, in the same reviewed change, before CI could ever select it.
"""

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).parents[2]
CI_WORKFLOW = REPO_ROOT / ".github/workflows/ci.yml"
PYPROJECT = REPO_ROOT / "pyproject.toml"


def _load_ci() -> dict:
    return yaml.safe_load(CI_WORKFLOW.read_text(encoding="utf-8"))


def _all_text() -> str:
    """Every job/step's own text, concatenated -- deliberately crude
    (not a per-field dig) so a future job added anywhere in this file
    is still covered."""

    return CI_WORKFLOW.read_text(encoding="utf-8")


def test_no_ci_job_sets_the_live_model_opt_in_env_var() -> None:
    text = _all_text()
    assert "CAIRN_LIVE_MODEL_TEST" not in text, (
        "a CI job sets CAIRN_LIVE_MODEL_TEST -- this is the one thing that must never "
        "happen; the live agent smoke test is opt-in, by hand, against a user's own "
        "GCP project only"
    )


def test_no_ci_job_overrides_pytests_marker_selection_to_include_live_model() -> None:
    jobs = _load_ci()["jobs"]
    for job_name, job in jobs.items():
        for step in job.get("steps", []):
            run = step.get("run")
            if not run:
                continue
            assert "pytest" not in run or "-m" not in run, (
                f"job {job_name!r} runs pytest with an explicit -m selection"
                f" ({run!r}); CI must only ever run the bare `uv run pytest` that"
                " pyproject.toml's own addopts already deselects live_model from"
            )


def test_pyprojects_addopts_deselects_live_model_by_default() -> None:
    import tomllib

    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    pytest_opts = data["tool"]["pytest"]["ini_options"]
    assert "live_model" in " ".join(pytest_opts.get("markers", [])), (
        "the live_model marker must be registered so an unmarked/mismarked live test"
        " fails loudly (--strict-markers) rather than silently matching nothing"
    )
    addopts = pytest_opts.get("addopts", "")
    assert "not live_model" in addopts, (
        "pyproject.toml's addopts must deselect -m 'not live_model' by default, so a"
        " bare `uv run pytest` -- all CI ever runs -- never selects the live agent"
        " smoke test"
    )


def test_the_live_smoke_test_itself_is_marked_live_model() -> None:
    live_test = REPO_ROOT / "tests" / "live" / "test_live_agent_smoke.py"
    text = live_test.read_text(encoding="utf-8")
    assert "pytestmark = pytest.mark.live_model" in text or "@pytest.mark.live_model" in text
    assert "CAIRN_LIVE_MODEL_TEST" in text
