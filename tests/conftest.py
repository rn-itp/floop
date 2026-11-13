# ABOUTME: Shared pytest fixtures: an isolated factory home (FLOW_FACTORY_HOME) per test and a
# ABOUTME: helper that runs the real flow-factory CLI in a subprocess against it.
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def ff_home(tmp_path: Path) -> Path:
    home = tmp_path / "ff-home"
    home.mkdir()
    (home / "config.toml").write_text(
        f'flow_paths = ["{(REPO / "flows").as_posix()}"]\nopener = "true"\n'
        'model_override = "haiku"\n'
        # implement-review's implementer may run any command; tests run it on local.
        "allow_any_shell_on_local = true\n"
        '[isolation.local]\nexecutor = "local"\n'
        '[isolation.workspace-readwrite]\nexecutor = "local"\n'
        '[isolation.workspace-readonly]\nexecutor = "local"\n'
    )
    return home


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    """A folder for agents to work in. Not tmp_path itself: that holds the factory home, and
    an executor refuses a workspace that contains it."""
    work = tmp_path / "work"
    work.mkdir()
    return work


@pytest.fixture
def ff(ff_home: Path) -> Callable[..., subprocess.CompletedProcess]:
    def run(
        *args: str, check: bool = True, timeout: float = 60, input: str | None = None
    ) -> subprocess.CompletedProcess:
        env = {**os.environ, "FLOW_FACTORY_HOME": str(ff_home)}
        result = subprocess.run(
            [sys.executable, "-m", "flow_factory.cli", *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            input=input,
        )
        if check and result.returncode != 0:
            raise AssertionError(
                f"flow-factory {' '.join(args)} exited {result.returncode}\n"
                f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
            )
        return result

    return run
