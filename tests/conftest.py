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
DEV = REPO / ".floop" / "flows"
TEST_FLOWS = REPO / "tests" / "flows"


def link_flows(home: Path, *folders: Path) -> None:
    """Make flows general flows of a test's floop home: a symlink in `<home>/flows/` to each flow
    folder. A folder given may be one flow (it has flow.py) or hold flow folders."""
    target = home / "flows"
    target.mkdir(parents=True, exist_ok=True)
    for folder in folders:
        flows = [folder] if (folder / "flow.py").is_file() else sorted(folder.iterdir())
        for flow in flows:
            if (flow / "flow.py").is_file() and not (target / flow.name).exists():
                (target / flow.name).symlink_to(flow)


def swap_flows(home: Path, folder: Path) -> None:
    """Link the flows of `folder` into the home, replacing a linked flow of the same name: a test
    that edits a copy of a flow runs the copy."""
    for flow in sorted(folder.iterdir()):
        link = home / "flows" / flow.name
        link.unlink(missing_ok=True)
    link_flows(home, folder)


def only_flows(home: Path, *folders: Path) -> None:
    """Like link_flows, after removing every flow already linked in the home."""
    for link in (home / "flows").glob("*"):
        link.unlink()
    link_flows(home, *folders)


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
    link_flows(home, EXAMPLES, TEST_FLOWS)
    (home / "config.toml").write_text(
        'opener = "true"\n'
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
def ff(ff_home: Path, tmp_path: Path) -> Callable[..., subprocess.CompletedProcess]:
    def run(
        *args: str, check: bool = True, timeout: float = 60, input: str | None = None
    ) -> subprocess.CompletedProcess:
        env = {**os.environ, "FLOOP_HOME": str(ff_home)}
        result = subprocess.run(
            [sys.executable, "-m", "floop.cli", *args],
            env=env,
            cwd=tmp_path,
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
