"""R6-20: proves, by actually invoking pytest as a subprocess, that the
live agent smoke test never runs unless *both* of its independent
guards are deliberately bypassed by hand -- not just that the code
reads as if it should.

``test_live_model_test_never_runs_in_ci.py`` checks the *configuration*
(the marker is registered, ``addopts`` deselects it, no CI job sets the
opt-in env var or overrides the selection). This file checks the
*behaviour*: a plain run collects but does not execute the live test,
and an explicit ``-m live_model`` selection with the opt-in env var
unset still skips it rather than attempting a real call.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).parents[2]
LIVE_TEST = "tests/live/test_live_agent_smoke.py"


def _run_pytest(*args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pytest", LIVE_TEST, "-q", *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _env_without_live_model_vars() -> dict[str, str]:
    """A copy of this process's own environment with every env var the
    live test reads removed -- so this proves the skip holds even if
    one of them happens to be set in whatever shell runs the suite,
    not only in a shell that was never configured for it."""

    blocked = {"CAIRN_LIVE_MODEL_TEST", "CAIRN_VERTEX_PROJECT", "CAIRN_VERTEX_LOCATION", "CAIRN_GEMINI_MODEL"}
    return {key: value for key, value in os.environ.items() if key not in blocked}


def test_a_plain_run_collects_but_does_not_execute_the_live_test() -> None:
    result = _run_pytest(env=_env_without_live_model_vars())
    assert "1 deselected" in result.stdout or "deselected" in result.stdout, result.stdout
    assert "test_one_real_assessment_explainer_run_through_adk_and_vertex PASSED" not in result.stdout
    assert "RefreshError" not in result.stdout
    assert "RefreshError" not in result.stderr


def test_an_explicit_marker_selection_with_no_opt_in_env_var_still_skips() -> None:
    """Even someone who deliberately types ``-m live_model`` -- bypassing
    the ``addopts`` default -- still gets a skip, not a real call,
    unless they also set ``CAIRN_LIVE_MODEL_TEST=1`` and the three
    Vertex settings. This is the guard that matters most: the one
    inside the test file itself, not the one in configuration."""

    result = _run_pytest("-m", "live_model", env=_env_without_live_model_vars())
    assert "1 skipped" in result.stdout, result.stdout
    assert "RefreshError" not in result.stdout
    assert "RefreshError" not in result.stderr


def test_setting_only_the_opt_in_flag_without_vertex_settings_still_skips() -> None:
    """``CAIRN_LIVE_MODEL_TEST=1`` alone is not enough -- the skip
    condition is an AND, not an OR, so a half-configured environment
    does not accidentally attempt a real call either."""

    env = _env_without_live_model_vars()
    env["CAIRN_LIVE_MODEL_TEST"] = "1"
    result = _run_pytest("-m", "live_model", env=env)
    assert "1 skipped" in result.stdout, result.stdout
