# ABOUTME: E2E checks of the example flows in docs/examples/flows (the new-flow explainer's): they
# ABOUTME: load and the smallest one runs; the slow test runs the examples' own tests with Haiku.
import os
import subprocess
import sys
from pathlib import Path

import pytest

from ..conftest import REPO
from ..explainers import EXAMPLE_FLOWS

pytestmark = pytest.mark.e2e


@pytest.fixture
def ff_home(tmp_path: Path) -> Path:
    home = tmp_path / "ff-home"
    home.mkdir()
    (home / "config.toml").write_text(
        f'flow_paths = ["{EXAMPLE_FLOWS.as_posix()}"]\nmodel_override = "haiku"\n'
        '[isolation.workspace-readonly]\nexecutor = "local"\n'
    )
    return home


def test_the_examples_load(ff):
    listed = ff("list").stdout
    assert "hello  Say hello." in listed
    assert "release-notes  Draft release notes" in listed


def test_the_smallest_flow_runs(ff, ff_home):
    out = ff("run", "hello").stdout
    run_id = out.split()[1]
    assert f"run {run_id} done" in out
    assert (ff_home / "runs" / run_id / "artifacts" / "hello.txt").read_text() == "hello\n"


@pytest.mark.slow
def test_the_examples_own_tests_pass():
    env = {k: v for k, v in os.environ.items() if k != "FLOW_FACTORY_HOME"}
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            str(EXAMPLE_FLOWS / "tests"),
        ],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "3 passed" in done.stdout
