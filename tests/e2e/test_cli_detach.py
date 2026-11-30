# ABOUTME: E2E tests for --detach on run, respond and resume against the toy flow (no LLM),
# ABOUTME: through the real CLI: the background process, run.log, and foreground failures.
import os
import signal
import time

import pytest

from floop import db

from ..conftest import pid_alive, wait_for
from .cli_support import alias_of, row_pid, run_id_of, status_of

pytestmark = pytest.mark.e2e


def in_node(ff_home, run_id, node) -> bool:
    """The run has started a step of `node`."""
    conn = db.open_db(ff_home / "factory.db")
    try:
        return any(step.node == node for step in db.list_steps(conn, run_id))
    finally:
        conn.close()


def settle(ff_home, run_id, background, ff, status):
    pid = row_pid(ff_home, run_id)
    background.append(pid)
    wait_for(lambda: status_of(ff, run_id) == status)
    wait_for(lambda: not pid_alive(pid))


def test_run_detach_returns_at_once_and_the_run_goes_on(ff, ff_home, background):
    started = time.time()
    result = ff("run", "toy", "--sleep", "1", "--detach")
    assert time.time() - started < 5
    run_id = run_id_of(result)
    lines = result.stdout.splitlines()
    assert len(lines) == 2
    log = ff_home / "runs" / run_id / "run.log"
    assert lines[1] == f"log {log}"
    background.append(row_pid(ff_home, run_id))
    assert status_of(ff, run_id) == "running"
    wait_for(lambda: status_of(ff, run_id) == "waiting")
    text = log.read_text()
    assert " run (pid " in text.splitlines()[0] and text.startswith("--- ")
    assert "start" in text and "step" in text and "gate:" in text
    assert f"log      {log}" in ff("show", run_id).stdout
    wait_for(lambda: not pid_alive(background[0]))


def test_respond_detach_continues_the_run_to_done(ff, ff_home, background):
    first = ff("run", "toy", "--alias", "detached")
    run_id, alias = run_id_of(first), alias_of(first)
    result = ff("respond", alias, "--set", "decision=approve", "--detach")
    assert result.stdout.splitlines()[0] == f"run {run_id} (detached)"
    settle(ff_home, run_id, background, ff, "done")
    assert " respond (pid " in (ff_home / "runs" / run_id / "run.log").read_text()


def test_resume_detach_continues_a_dead_run(ff, ff_home, background):
    result = ff("run", "toy", "--sleep", "3", "--detach")
    run_id = run_id_of(result)
    pid = row_pid(ff_home, run_id)
    background.append(pid)
    # Kill it while the toy's first `step` sleeps, after `start` is checkpointed.
    wait_for(lambda: in_node(ff_home, run_id, "step"))
    os.kill(pid, signal.SIGKILL)
    wait_for(lambda: status_of(ff, run_id) == "dead")
    resumed = ff("resume", run_id, "--detach")
    assert resumed.stdout.splitlines()[0] == f"run {run_id}"
    background.append(row_pid(ff_home, run_id))
    settle(ff_home, run_id, background, ff, "waiting")


def test_bad_flow_argument_fails_in_the_foreground(ff, ff_home):
    result = ff("run", "toy", "--rounds", "x", "--detach", check=False)
    assert result.returncode == 2
    assert not (ff_home / "factory.db").exists() or not db.list_runs(
        db.open_db(ff_home / "factory.db")
    )


def test_respond_detach_with_an_invalid_answer_fails_in_the_foreground(ff):
    run_id = run_id_of(ff("run", "toy"))
    result = ff("respond", run_id, "--set", "decision=maybe", "--detach", check=False)
    assert result.returncode == 1
    assert status_of(ff, run_id) == "waiting"
