# ABOUTME: E2E tests (no LLM) for rerunning a step after a crash: a step killed after writing an
# ABOUTME: artifact may overwrite it on resume; a step that failed may not; Ctrl-C counts as a kill.
import os
import signal
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.e2e

FLOW = """
import time
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel


class Args(BaseModel):
    slow: Path
    marker: Path


class State(TypedDict, total=False):
    stamp: str


def build(ctx):
    def write(state):
        rel = ctx.write_artifact("stamp.txt", str(time.time_ns()))
        deadline = time.monotonic() + 30
        while ctx.args.slow.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        if not ctx.args.marker.exists():
            raise RuntimeError("no marker yet")
        return {"stamp": rel}

    graph = StateGraph(State)
    graph.add_node("write", write)
    graph.add_edge(START, "write")
    graph.add_edge("write", END)
    return graph
"""


@pytest.fixture
def setup(ff_home, tmp_path):
    flows = tmp_path / "flows"
    (flows / "stamp").mkdir(parents=True)
    (flows / "stamp" / "flow.py").write_text(FLOW)
    (ff_home / "config.toml").write_text(f'flow_paths = ["{flows.as_posix()}"]\n')
    slow, marker = tmp_path / "slow", tmp_path / "marker"
    return ff_home, slow, marker


def start(ff_home, slow, marker):
    env = {**os.environ, "FLOW_FACTORY_HOME": str(ff_home)}
    argv = [sys.executable, "-m", "flow_factory.cli", "run", "stamp"]
    argv += ["--slow", str(slow), "--marker", str(marker)]
    return subprocess.Popen(
        argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )


def wait_for_stamp(ff_home, run_id):
    path = ff_home / "runs" / run_id / "artifacts" / "stamp.txt"
    deadline = time.monotonic() + 30
    while not (path.exists() and path.read_text()):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    return path


def test_killed_step_overwrites_its_artifact_on_resume(ff, setup):
    ff_home, slow, marker = setup
    slow.touch()
    marker.touch()
    proc = start(ff_home, slow, marker)
    run_id = proc.stdout.readline().split()[1]
    stamp = wait_for_stamp(ff_home, run_id)
    first = stamp.read_text()
    proc.kill()
    proc.communicate()
    slow.unlink()
    ff("resume", run_id)
    assert stamp.read_text() != first


def test_failed_step_cannot_overwrite_its_artifact(ff, setup):
    ff_home, slow, marker = setup
    result = ff("run", "stamp", "--slow", str(slow), "--marker", str(marker), check=False)
    run_id = result.stdout.split()[1]
    assert result.returncode == 1 and "no marker yet" in result.stderr
    marker.touch()
    again = ff("resume", run_id, check=False)
    assert again.returncode == 1
    assert "artifact 'stamp.txt' already exists" in again.stderr


def test_ctrl_c_fails_the_run_and_resume_overwrites(ff, setup):
    ff_home, slow, marker = setup
    slow.touch()
    marker.touch()
    proc = start(ff_home, slow, marker)
    run_id = proc.stdout.readline().split()[1]
    stamp = wait_for_stamp(ff_home, run_id)
    first = stamp.read_text()
    proc.send_signal(signal.SIGINT)
    out, err = proc.communicate(timeout=30)
    assert proc.returncode == 1
    assert f"flow-factory resume {run_id}" in err
    assert "Traceback" not in err
    assert " failed " in ff("status").stdout
    slow.unlink()
    ff("resume", run_id)
    assert stamp.read_text() != first


TWO_NODES = """
import time
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel


class Args(BaseModel):
    slow: Path


class State(TypedDict, total=False):
    done: bool


def build(ctx):
    def first(state):
        ctx.write_artifact("shared.txt", "from first")
        return {}

    def second(state):
        ctx.write_artifact("own.txt", str(time.time_ns()))
        deadline = time.monotonic() + 30
        while ctx.args.slow.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        ctx.write_artifact("shared.txt", "from second")
        return {"done": True}

    graph = StateGraph(State)
    graph.add_node("first", first)
    graph.add_node("second", second)
    graph.add_edge(START, "first")
    graph.add_edge("first", "second")
    graph.add_edge("second", END)
    return graph
"""


def test_killed_step_cannot_overwrite_another_steps_artifact(ff, ff_home, tmp_path):
    flows = tmp_path / "flows2"
    (flows / "two").mkdir(parents=True)
    (flows / "two" / "flow.py").write_text(TWO_NODES)
    (ff_home / "config.toml").write_text(f'flow_paths = ["{flows.as_posix()}"]\n')
    slow = tmp_path / "slow"
    slow.touch()
    env = {**os.environ, "FLOW_FACTORY_HOME": str(ff_home)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "flow_factory.cli", "run", "two", "--slow", str(slow)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    run_id = proc.stdout.readline().split()[1]
    wait_for_stamp_named(ff_home, run_id, "own.txt")
    proc.kill()
    proc.communicate()
    slow.unlink()
    again = ff("resume", run_id, check=False)
    assert again.returncode == 1
    assert "artifact 'shared.txt' already exists" in again.stderr
    shared = ff_home / "runs" / run_id / "artifacts" / "shared.txt"
    assert shared.read_text() == "from first"


def wait_for_stamp_named(ff_home, run_id, name):
    path = ff_home / "runs" / run_id / "artifacts" / name
    deadline = time.monotonic() + 30
    while not (path.exists() and path.read_text()):
        assert time.monotonic() < deadline
        time.sleep(0.05)
