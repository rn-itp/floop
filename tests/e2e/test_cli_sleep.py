# ABOUTME: E2E tests for `floop sleep` and `floop wake` on the toy flows (no LLM), through the
# ABOUTME: real CLI: detached and terminal runs stop, go asleep, and wake where they were.
import os
import shutil
import signal
import subprocess
import sys
import time

import pytest

from floop import db

from ..conftest import REPO, pid_alive, wait_for
from .cli_support import row_pid, run_id_of, status_of

pytestmark = pytest.mark.e2e


def steps_of(ff_home, run_id):
    conn = db.open_db(ff_home / "factory.db")
    try:
        return [(s.node, s.status) for s in db.list_steps(conn, run_id)]
    finally:
        conn.close()


def started_steps(ff_home, run_id, count):
    return lambda: len(steps_of(ff_home, run_id)) >= count


def detached_toy(ff, ff_home, background, alias, *args):
    run_id = run_id_of(ff("run", "toy", "--alias", alias, "--detach", *args))
    background.append(row_pid(ff_home, run_id))
    return run_id


def test_sleep_stops_the_running_runs_and_wake_continues_them(ff, ff_home, background):
    first = detached_toy(ff, ff_home, background, "first", "--sleep", "6", "--rounds", "3")
    second = detached_toy(ff, ff_home, background, "second", "--sleep", "6", "--rounds", "3")
    wait_for(started_steps(ff_home, first, 2))
    wait_for(started_steps(ff_home, second, 2))
    started = time.time()
    out = ff("sleep").stdout.splitlines()
    assert time.time() - started < 10
    assert out[0] == "stopping 2 run(s)"
    assert sorted(out[1:3]) == ["first  asleep", "second  asleep"]
    assert out[3:] == ["all runs asleep; safe to close the lid"]
    for run_id in (first, second):
        assert status_of(ff, run_id) == "asleep"
        assert steps_of(ff_home, run_id)[-1] == ("step", "killed")
        wait_for(lambda run_id=run_id: not pid_alive(row_pid(ff_home, run_id)))
    assert "── asleep (2)" in ff("status").stdout

    woken = ff("wake").stdout.splitlines()
    assert sorted(line.split(",")[0] for line in woken[:2]) == ["first  awake", "second  awake"]
    assert woken[2:] == ["all runs awake"]
    for run_id in (first, second):
        background.append(row_pid(ff_home, run_id))
    for run_id in (first, second):
        wait_for(lambda run_id=run_id: status_of(ff, run_id) == "waiting", 60)
        assert "gate: Toy flow at round 3." in ff("show", run_id).stdout
    log = (ff_home / "runs" / first / "run.log").read_text()
    assert " resume (pid " in log


def test_a_run_in_a_terminal_goes_to_sleep_and_says_so(ff, ff_home):
    env = {**os.environ, "FLOOP_HOME": str(ff_home)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "floop.cli", "run", "toy", "--sleep", "8", "--alias", "fg"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    run_id = proc.stdout.readline().split()[1]
    wait_for(started_steps(ff_home, run_id, 2))
    out = ff("sleep", "fg").stdout.splitlines()
    assert out == ["stopping 1 run(s)", "fg  asleep"]
    stdout, _ = proc.communicate(timeout=10)
    assert proc.returncode == 0
    assert f"run {run_id} asleep; wake it with: floop wake fg" in stdout


def test_resume_wakes_one_asleep_run_in_the_terminal(ff, ff_home, background):
    # A step longer than the stop takes: a toy step is pure Python (no process to kill), so
    # it is interrupted only after engine.SLEEP_INTERRUPT_AFTER_S.
    run_id = detached_toy(ff, ff_home, background, "one", "--sleep", "8", "--rounds", "1")
    wait_for(started_steps(ff_home, run_id, 2))
    ff("sleep", "one")
    result = ff("resume", "one")
    assert "gate: Toy flow at round 1." in result.stdout
    assert status_of(ff, run_id) == "waiting"


def test_sleep_and_wake_say_when_there_is_nothing_to_do_and_refuse_other_statuses(ff):
    assert ff("sleep").stdout == "no running runs\n"
    assert ff("wake").stdout == "no asleep runs\n"
    run_id = run_id_of(ff("run", "toy", "--alias", "gated"))
    refused = ff("sleep", "gated", check=False)
    assert refused.returncode == 1
    assert f"error: run {run_id} is waiting, not running" in refused.stderr
    refused = ff("wake", "gated", check=False)
    assert refused.returncode == 1
    assert f"error: run {run_id} is waiting, not asleep" in refused.stderr


def test_a_command_in_a_parallel_branch_is_killed_by_sleep(ff, ff_home, workdir, background):
    run_id = run_id_of(
        ff(
            "run",
            "toy-branches",
            "--command",
            "sleep 60",
            "--workspace",
            str(workdir),
            "--alias",
            "branches",
            "--detach",
        )
    )
    background.append(row_pid(ff_home, run_id))
    conn = db.open_db(ff_home / "factory.db")
    wait_for(lambda: any(c.status == "running" for c in db.list_commands(conn, run_id)))
    started = time.time()
    assert ff("sleep").stdout.splitlines()[1] == "branches  asleep"
    assert time.time() - started < 15
    assert [c.status for c in db.list_commands(conn, run_id)] == ["interrupted"]


def slow_once(name):
    """A command that sleeps the first time it runs in a folder and is quick after that."""
    return f"if [ -f {name} ]; then echo again; else touch {name}; sleep 60; fi"


def test_ctrl_c_kills_the_commands_of_parallel_branches_and_resume_reruns_them(
    ff, ff_home, workdir
):
    env = {**os.environ, "FLOOP_HOME": str(ff_home)}
    argv = ["run", "toy-branches", "--workspace", str(workdir)]
    argv += ["--command", slow_once("left"), "--right-command", slow_once("right")]
    proc = subprocess.Popen(
        [sys.executable, "-m", "floop.cli", *argv],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    run_id = proc.stdout.readline().split()[1]
    conn = db.open_db(ff_home / "factory.db")
    wait_for(lambda: len([c for c in db.list_commands(conn, run_id) if c.status == "running"]) == 2)
    # A command row is "running" before its shell ran `touch`: wait until both are in their
    # sleep, or the rerun after resume sleeps again.
    wait_for(lambda: (workdir / "left").exists() and (workdir / "right").exists())
    started = time.time()
    proc.send_signal(signal.SIGINT)
    _, err = proc.communicate(timeout=30)
    # Done quickly: the branch's thread waited on the command, so the command was killed.
    assert time.time() - started < 10
    assert proc.returncode == 1 and f"floop resume {run_id}" in err
    assert "Traceback" not in err
    assert [c.status for c in db.list_commands(conn, run_id)] == ["interrupted", "interrupted"]
    ff("resume", run_id)
    assert status_of(ff, run_id) == "done"
    reran = sorted((c.node, c.status) for c in db.list_commands(conn, run_id)[2:])
    assert reran == [("left", "done"), ("right", "done")]


@pytest.fixture
def own_toy(ff_home, tmp_path):
    """The toy flow copied into a flows folder of the test's own, so a test can change it."""
    flows = tmp_path / "my-flows"
    shutil.copytree(REPO / "flows" / "toy", flows / "toy")
    config = (ff_home / "config.toml").read_text()
    (ff_home / "config.toml").write_text(
        config.replace((REPO / "flows").as_posix(), flows.as_posix())
    )
    return flows / "toy"


def test_wake_skips_a_run_whose_flow_changed(ff, ff_home, own_toy, background):
    run_id = detached_toy(ff, ff_home, background, "changed", "--sleep", "8", "--rounds", "2")
    wait_for(started_steps(ff_home, run_id, 2))
    ff("sleep")
    flow_file = own_toy / "flow.py"
    flow_file.write_text(flow_file.read_text() + "\n# changed\n")
    result = ff("wake", check=False)
    assert result.returncode == 1
    assert (
        "warning: skipped changed: flow toy changed since the run started; "
        "resume it with: floop resume changed --force"
    ) in result.stderr
    assert "all runs awake" not in result.stdout
    assert status_of(ff, run_id) == "asleep"


def test_ctrl_c_of_sleep_leaves_the_request_in_place(ff, ff_home, background):
    run_id = detached_toy(ff, ff_home, background, "slow", "--sleep", "8", "--rounds", "2")
    wait_for(started_steps(ff_home, run_id, 2))
    env = {**os.environ, "FLOOP_HOME": str(ff_home)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "floop.cli", "sleep"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout.readline() == "stopping 1 run(s)\n"
    proc.send_signal(signal.SIGINT)
    _, err = proc.communicate(timeout=10)
    if proc.returncode != 0:  # interrupted before the run stopped
        assert proc.returncode == 130
        assert "the runs still go to sleep; check with: floop status" in err
    wait_for(lambda: status_of(ff, run_id) == "asleep")
