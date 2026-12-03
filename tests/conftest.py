# ABOUTME: Shared pytest setup: a tier-marker check, an isolated factory home (FLOOP_HOME) per
# ABOUTME: test, the real floop CLI against it, process and polling helpers, detached cleanup.
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
# The example flows floop ships, floop's own working flows, and the flows only floop's own
# tests use.
EXAMPLES = REPO / "flows" / "examples"
DEV = REPO / "flows" / "dev"
TEST_FLOWS = REPO / "tests" / "flows"


def flow_paths_toml(*paths: Path) -> str:
    """The `flow_paths = [...]` line of a test config."""
    return "flow_paths = [" + ", ".join(f'"{p.as_posix()}"' for p in paths) + "]\n"


TIERS = ("unit", "integration", "e2e")


def untiered(items) -> list[str]:
    """The node ids of the tests that carry none of the tier markers."""
    return [
        item.nodeid for item in items if not any(item.get_closest_marker(tier) for tier in TIERS)
    ]


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    """Every test must carry a tier marker, else `just test-unit` and friends silently skip it."""
    missing = untiered(items)
    if missing:
        raise pytest.UsageError(
            f"tests without a tier marker ({', '.join(TIERS)}):\n" + "\n".join(missing)
        )


@pytest.fixture
def ff_home(tmp_path: Path) -> Path:
    home = tmp_path / "ff-home"
    home.mkdir()
    (home / "config.toml").write_text(
        flow_paths_toml(EXAMPLES, TEST_FLOWS) + 'opener = "true"\n'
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
        env = {**os.environ, "FLOOP_HOME": str(ff_home)}
        result = subprocess.run(
            [sys.executable, "-m", "floop.cli", *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            input=input,
        )
        if check and result.returncode != 0:
            raise AssertionError(
                f"floop {' '.join(args)} exited {result.returncode}\n"
                f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
            )
        return result

    return run


def pid_alive(pid: int) -> bool:
    """A process with this pid exists (an exited child not yet reaped by its parent counts)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def gone(pid: int) -> bool:
    """The process has exited: no process has this pid, or only its zombie is left (an orphan
    on Linux without an init that reaps it can stay a zombie)."""
    ps = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return ps.returncode != 0 or ps.stdout.strip().startswith("Z")


def wait_for(condition, timeout: float = 30, interval: float = 0.1):
    """Poll `condition` until it returns a truthy value, and return that value."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = condition()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError("timed out")


@pytest.fixture
def background(ff_home):
    """Every test ends only when the detached processes it started have exited."""
    seen: list[int] = []
    yield seen
    for pid in seen:
        if pid_alive(pid):
            os.kill(pid, signal.SIGKILL)
        wait_for(lambda pid=pid: not pid_alive(pid), 10)
