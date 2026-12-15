# ABOUTME: Integration tests for the engine: the real toy flow on real LangGraph + SqliteSaver in a
# ABOUTME: temp factory home; gates, reject loops, failures, steps and heartbeats.
import gc
import io
import os
import shutil
import signal
import sqlite3
import subprocess
import threading
import time
from contextlib import redirect_stderr

import pytest

from floop import db
from floop.agents.profile import ProfileError
from floop.agents.runner import check_agents
from floop.config import load_config
from floop.discovery import FlowError, load_flow
from floop.engine import (
    RunClaimedError,
    _watch,
    build_graph,
    continue_run,
    create_run,
    run_and_gate,
    start_run,
    waiting_gate,
)
from floop.node_state import node_rounds, node_writes

from ..conftest import EXAMPLES, TEST_FLOWS
from ..flow_support import find_flow

pytestmark = pytest.mark.integration


@pytest.fixture
def config(ff_home):
    return load_config(ff_home)


def start_toy(config, **args):
    spec = find_flow(config, "toy")
    return start_run(config, spec, spec.args_model(**args), io.StringIO())


def steps_of(config, run_id):
    conn = db.open_db(config.home / "factory.db")
    return [(s.node, s.status) for s in db.list_steps(conn, run_id)]


def test_runs_to_gate(config):
    run_id, outcome = start_toy(config)
    assert outcome.status == "waiting"
    assert outcome.gate["message"] == "Toy flow at round 2."
    assert outcome.gate["artifacts"] == {
        "last": "artifacts/count-r2.txt",
        "page": "artifacts/page-r2.html",
    }
    assert outcome.gate["schema"] == "HumanCheck"
    artifact = config.home / "runs" / run_id / "artifacts" / "count-r2.txt"
    assert artifact.read_text() == "2"
    assert steps_of(config, run_id) == [
        ("start", "done"),
        ("step", "done"),
        ("step", "done"),
        ("human_check", "waiting"),
    ]
    run = db.get_run(db.open_db(config.home / "factory.db"), run_id)
    assert run.status == "waiting"
    assert run_id.startswith("toy-")


def test_reject_loops_then_approve_finishes(config):
    run_id, _ = start_toy(config)
    outcome = continue_run(config, run_id, io.StringIO(), {"decision": "reject", "note": "x"})
    assert outcome.status == "waiting"
    assert outcome.gate["message"] == "Toy flow at round 4."
    outcome = continue_run(config, run_id, io.StringIO(), {"decision": "approve"})
    assert outcome.status == "done"
    run = db.get_run(db.open_db(config.home / "factory.db"), run_id)
    assert run.status == "done"


def test_step_lines_are_printed(config):
    spec = find_flow(config, "toy")
    out = io.StringIO()
    run_id, _ = start_run(config, spec, spec.args_model(), out)
    lines = out.getvalue().splitlines()
    assert lines[0] == f"run {run_id}"
    assert [line.split()[0] for line in lines[1:]] == ["start", "step", "step"]


def test_failure_marks_failed_and_resume_retries(config, capsys):
    run_id, outcome = start_toy(config, fail_at=1)
    assert outcome.status == "failed"
    assert outcome.error == "toy failure"
    run = db.get_run(db.open_db(config.home / "factory.db"), run_id)
    assert (run.status, run.error) == ("failed", "toy failure")
    assert steps_of(config, run_id)[-1] == ("step", "failed")
    outcome = continue_run(config, run_id, io.StringIO())
    assert outcome.status == "failed"
    assert steps_of(config, run_id).count(("start", "done")) == 1
    err = capsys.readouterr().err
    assert err.count("RuntimeError: toy failure") == 2


def test_heartbeat_is_written(config):
    run_id, _ = start_toy(config)
    run = db.get_run(db.open_db(config.home / "factory.db"), run_id)
    assert run.heartbeat_at is not None
    assert run.pid is not None


def test_continue_refuses_run_claimed_elsewhere(config):
    from floop.engine import RunClaimedError

    run_id, _ = start_toy(config)
    conn = db.open_db(config.home / "factory.db")
    seen = db.get_run(conn, run_id)
    steps_before = steps_of(config, run_id)
    assert db.claim_run(conn, run_id, 999_999, expected_status="waiting", expected_pid=seen.pid)
    with pytest.raises(RunClaimedError):
        continue_run(
            config,
            run_id,
            io.StringIO(),
            {"decision": "approve"},
            expected=(seen.status, seen.pid),
        )
    assert steps_of(config, run_id) == steps_before


def test_build_failure_marks_failed(config, tmp_path, capsys):
    from floop.discovery import load_flow

    folder = tmp_path / "boom"
    folder.mkdir()
    (folder / "flow.py").write_text(
        "from pydantic import BaseModel\n\n\nclass Args(BaseModel):\n    pass\n\n\n"
        "def build(ctx):\n    raise RuntimeError('cannot build')\n"
    )
    spec = load_flow("boom", folder)
    run_id, outcome = start_run(config, spec, spec.args_model(), io.StringIO())
    assert (outcome.status, outcome.error) == ("failed", "cannot build")
    assert db.get_run(db.open_db(config.home / "factory.db"), run_id).status == "failed"
    assert "RuntimeError: cannot build" in capsys.readouterr().err
    before = open_connections()
    # The exception's traceback keeps build_graph's frame, and what it did not close, alive.
    with pytest.raises(RuntimeError, match="cannot build") as failed:
        build_graph(config, spec, None, run_id)
    assert open_connections() == before
    del failed


def test_unknown_isolation_refuses_to_start(config, tmp_path):
    flows = tmp_path / "flows"
    shutil.copytree(TEST_FLOWS / "toy_agent", flows / "toy_agent")
    profile = flows / "toy_agent" / "agents" / "echo.toml"
    profile.write_text(profile.read_text().replace('"local"', '"nowhere"'))
    spec = load_flow("toy-agent", flows / "toy_agent")
    with pytest.raises(ProfileError, match="nowhere"):
        start_run(config, spec, spec.args_model(cwd=tmp_path), io.StringIO())
    assert db.list_runs(db.open_db(config.home / "factory.db")) == []


SLOW_FLOW = """
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel


class Args(BaseModel):
    seconds: float = 1.0
    workspace: Path


class State(TypedDict, total=False):
    out: str


def build(ctx):
    def slow(state):
        done = ctx.executor("local", ctx.args.workspace).run(
            ["sleep", str(ctx.args.seconds)], cwd=ctx.args.workspace
        )
        return {"out": str(done.returncode)}

    graph = StateGraph(State)
    graph.add_node("slow", slow)
    graph.add_edge(START, "slow")
    graph.add_edge("slow", END)
    return graph
"""


def test_command_timeout_fails_the_step_and_resume_retries(ff_home, tmp_path, workdir):
    (tmp_path / "slow").mkdir()
    (tmp_path / "slow" / "flow.py").write_text(SLOW_FLOW)
    config_file = ff_home / "config.toml"
    original = config_file.read_text()
    config_file.write_text("command_timeout_min = 0.005\n" + original)
    spec = load_flow("slow", tmp_path / "slow")
    stderr = io.StringIO()
    with redirect_stderr(stderr):
        run_id, outcome = start_run(
            load_config(ff_home), spec, spec.args_model(seconds=2, workspace=workdir), io.StringIO()
        )
    assert outcome.status == "failed"
    assert outcome.error == "sleep timed out after 0.005 min"
    assert "ExecutorTimeout" in stderr.getvalue()
    config_file.write_text(original)
    assert continue_run(load_config(ff_home), run_id, io.StringIO()).status == "done"


@pytest.mark.parametrize("allow", ['"Bash"', '"Bash(*)"'])
def test_any_shell_on_local_refuses_to_start(ff_home, tmp_path, allow):
    text = (ff_home / "config.toml").read_text()
    (ff_home / "config.toml").write_text(text.replace("allow_any_shell_on_local = true\n", ""))
    config = load_config(ff_home)
    flows = tmp_path / "flows"
    shutil.copytree(TEST_FLOWS / "toy_agent", flows / "toy_agent")
    profile = flows / "toy_agent" / "agents" / "echo.toml"
    profile.write_text(profile.read_text() + f"\n[tools]\nallow = [{allow}]\n")
    spec = load_flow("toy-agent", flows / "toy_agent")
    with pytest.raises(ProfileError, match="any shell command.*local.*allow_any_shell_on_local"):
        start_run(config, spec, spec.args_model(cwd=tmp_path / "w"), io.StringIO())
    assert db.list_runs(db.open_db(config.home / "factory.db")) == []


def test_any_shell_allowed_with_the_flag_or_in_a_sandbox(ff_home, tmp_path):
    flows = tmp_path / "flows"
    shutil.copytree(TEST_FLOWS / "toy_agent", flows / "toy_agent")
    profile = flows / "toy_agent" / "agents" / "echo.toml"
    profile.write_text(profile.read_text() + '\n[tools]\nallow = ["Bash"]\n')
    check_agents(load_config(ff_home), flows / "toy_agent")  # conftest sets the flag
    text = (ff_home / "config.toml").read_text().replace("allow_any_shell_on_local = true\n", "")
    sandboxed = text.replace(
        '[isolation.local]\nexecutor = "local"', '[isolation.local]\nexecutor = "sbx"'
    )
    (ff_home / "config.toml").write_text(sandboxed)
    check_agents(load_config(ff_home), flows / "toy_agent")


CALLS_EXECUTOR_FLOW = """
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel


class Args(BaseModel):
    workspace: Path


class State(TypedDict, total=False):
    out: str


def build(ctx):
    def node(state):
        executor = ctx.executor("local", ctx.args.workspace)
        return {"out": executor.run(["echo", "hi"], ctx.args.workspace).stdout}

    graph = StateGraph(State)
    graph.add_node("node", node)
    graph.add_edge(START, "node")
    graph.add_edge("node", END)
    return graph
"""


def test_a_local_executor_records_no_sandbox(ff_home, tmp_path):
    (tmp_path / "ex").mkdir()
    (tmp_path / "ex" / "flow.py").write_text(CALLS_EXECUTOR_FLOW)
    work = tmp_path / "work"
    work.mkdir()
    config = load_config(ff_home)
    spec = load_flow("ex", tmp_path / "ex")
    run_id, outcome = start_run(config, spec, spec.args_model(workspace=work), io.StringIO())
    assert outcome.status == "done"
    assert db.list_run_sandboxes(db.open_db(config.home / "factory.db")) == []


def writes_of(config, run_id):
    import sqlite3

    conn = sqlite3.connect(config.home / "factory.db")
    try:
        return node_writes(conn, run_id)
    finally:
        conn.close()


def test_toy_writes_per_node_execution_through_loop_and_gate(config):
    run_id, _ = start_toy(config)
    continue_run(config, run_id, io.StringIO(), {"decision": "approve", "note": "ok"})
    steps = db.list_steps(db.open_db(config.home / "factory.db"), run_id)
    assert all(s.task_id for s in steps)
    gate_rows = [s for s in steps if s.node == "human_check"]
    assert [s.status for s in gate_rows] == ["waiting", "done"]
    assert gate_rows[0].task_id == gate_rows[1].task_id
    rounds = node_rounds(steps)
    assert len(rounds["step"]) == 2
    writes = writes_of(config, run_id)
    first, second = (writes[t] for t in rounds["step"])
    assert (first["round"], second["round"]) == (1, 2)
    assert first["artifacts"] == ["artifacts/count-r1.txt"]
    assert second["artifacts"] == ["artifacts/count-r1.txt", "artifacts/count-r2.txt"]
    assert writes[gate_rows[0].task_id] == {"decision": "approve", "note": "ok"}
    assert writes[rounds["start"][0]] == {"round": 0, "artifacts": []}


def test_a_failed_attempt_has_no_writes(config, capsys):
    run_id, outcome = start_toy(config, fail_at=2)
    assert outcome.status == "failed"
    steps = db.list_steps(db.open_db(config.home / "factory.db"), run_id)
    failed = [s for s in steps if s.status == "failed"]
    assert [s.node for s in failed] == ["step"]
    assert failed[0].task_id and failed[0].task_id not in writes_of(config, run_id)
    capsys.readouterr()


def test_killed_step_and_its_rerun_share_the_task_id(config):
    import os
    import signal
    import subprocess
    import sys
    import time

    env = {**os.environ, "FLOOP_HOME": str(config.home)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "floop.cli", "run", "toy", "--sleep", "3"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    conn = db.open_db(config.home / "factory.db")
    try:
        run_id = None
        deadline = time.time() + 30
        while time.time() < deadline and run_id is None:
            runs = db.list_runs(conn)
            if runs and len(db.list_steps(conn, runs[0].id)) >= 2:
                run_id = runs[0].id
            time.sleep(0.1)
        assert run_id is not None
        proc.send_signal(signal.SIGKILL)
        proc.wait(timeout=10)
    finally:
        proc.kill()
        proc.wait()
    continue_run(config, run_id, io.StringIO(), expected=("running", proc.pid))
    steps = [s for s in db.list_steps(conn, run_id) if s.node == "step"]
    assert [s.status for s in steps][:2] == ["killed", "done"]
    killed, rerun = steps[0], steps[1]
    assert killed.task_id and killed.task_id == rerun.task_id
    writes = writes_of(config, run_id)
    assert writes[rerun.task_id]["round"] == 1
    assert len(node_rounds(db.list_steps(conn, run_id))["step"]) == 2


def test_parallel_branches_and_fan_out_each_have_their_own_writes(config):
    spec = find_flow(config, "toy-branches")
    run_id, outcome = start_run(config, spec, spec.args_model(), io.StringIO())
    assert outcome.status == "done"
    steps = db.list_steps(db.open_db(config.home / "factory.db"), run_id)
    rounds = node_rounds(steps)
    writes = writes_of(config, run_id)
    assert writes[rounds["left"][0]] == {"left": "L"}
    assert writes[rounds["right"][0]] == {"right": "R"}
    assert writes[rounds["join"][0]] == {"joined": "LR"}
    assert len(set(rounds["copy"])) == 3
    assert sorted(writes[t]["copies"][0] for t in rounds["copy"]) == [1, 2, 3]
    assert all(set(writes[t]) == {"copies"} for t in rounds["copy"])


def test_a_command_run_in_a_node_is_recorded_with_its_task_id(config, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    spec = find_flow(config, "toy-branches")
    args = spec.args_model(command="echo from-left", workspace=str(work))
    run_id, outcome = start_run(config, spec, args, io.StringIO())
    assert outcome.status == "done"
    conn = db.open_db(config.home / "factory.db")
    (row,) = db.list_commands(conn, run_id)
    left = node_rounds(db.list_steps(conn, run_id))["left"][0]
    assert (row.node, row.task_id, row.status) == ("left", left, "done")
    assert row.argv == ["sh", "-c", "echo from-left"]
    assert (config.home / "runs" / run_id / row.log).read_text() == "from-left\n"
    assert row.log == "commands/001-left.log"


def test_waiting_gate_returns_the_payload_and_the_schema(config):
    run_id, _ = start_toy(config)
    run = db.get_run(db.open_db(config.home / "factory.db"), run_id)
    payload, schema = waiting_gate(config, run)
    assert payload["message"] == "Toy flow at round 2."
    assert payload["artifacts"] == {
        "last": "artifacts/count-r2.txt",
        "page": "artifacts/page-r2.html",
    }
    assert payload["schema"] == "HumanCheck"
    assert schema.__name__ == "HumanCheck"
    assert set(schema.model_fields) == {"decision", "note"}


def test_waiting_gate_of_a_done_run_raises(config):
    run_id, _ = start_toy(config)
    continue_run(config, run_id, io.StringIO(), {"decision": "approve"})
    run = db.get_run(db.open_db(config.home / "factory.db"), run_id)
    with pytest.raises(FlowError, match=f"run {run_id} has no open gate"):
        waiting_gate(config, run)


def test_run_and_gate_of_a_waiting_run_gives_its_gate(config):
    run_id, _ = start_toy(config)
    run = db.get_run(db.open_db(config.home / "factory.db"), run_id)
    current, payload = run_and_gate(config, run)
    assert current.status == "waiting"
    assert payload["message"] == "Toy flow at round 2."


def test_run_and_gate_reads_the_run_again_when_an_answer_landed_meanwhile(config):
    run_id, _ = start_toy(config)
    stale = db.get_run(db.open_db(config.home / "factory.db"), run_id)
    continue_run(config, run_id, io.StringIO(), {"decision": "approve"})
    current, payload = run_and_gate(config, stale)
    assert (current.status, payload) == ("done", None)


def sleep_when(config, ready):
    """In a helper thread: once `ready(conn, run_id)` holds for the running run, ask it to sleep
    (the engine drives the run in this test's main thread, where Python delivers the SIGINT)."""
    # Opened here: two connections creating a new database at once can find it locked.
    conn = db.open_db(config.home / "factory.db")

    def go():
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            run_id = next((r.id for r in db.list_runs(conn) if r.status == "running"), None)
            if run_id and ready(conn, run_id):
                db.request_sleep(conn, run_id)
                return
            time.sleep(0.05)

    thread = threading.Thread(target=go, daemon=True)
    thread.start()
    return thread


def steps_are(*nodes):
    def ready(conn, run_id):
        return tuple(s.node for s in db.list_steps(conn, run_id)) == nodes

    return ready


def test_a_sleep_request_stops_the_run_mid_step(config):
    started = time.monotonic()
    sleep_when(config, steps_are("start", "step", "step"))
    run_id, outcome = start_toy(config, sleep=8)
    assert outcome.status == "asleep"
    assert time.monotonic() - started < 14, "the second step's sleep was cut short"
    assert steps_of(config, run_id) == [("start", "done"), ("step", "done"), ("step", "killed")]
    run = db.get_run(db.open_db(config.home / "factory.db"), run_id)
    assert run.status == "asleep"
    assert not db.sleep_requested(db.open_db(config.home / "factory.db"), run_id)


def test_an_asleep_run_resumes_to_its_gate(config):
    sleep_when(config, steps_are("start", "step"))
    run_id, outcome = start_toy(config, sleep=8, rounds=1)
    assert outcome.status == "asleep"
    outcome = continue_run(config, run_id, io.StringIO())
    assert outcome.status == "waiting"
    assert steps_of(config, run_id)[-2:] == [("step", "done"), ("human_check", "waiting")]


def test_a_sleep_kills_a_command_running_in_a_parallel_branch(config, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    spec = find_flow(config, "toy-branches")
    args = spec.args_model(command="sleep 60", workspace=str(work))

    def running(conn, run_id):
        return any(c.status == "running" for c in db.list_commands(conn, run_id))

    sleep_when(config, running)
    started = time.monotonic()
    run_id, outcome = start_run(config, spec, args, io.StringIO())
    assert outcome.status == "asleep"
    assert time.monotonic() - started < 15
    conn = db.open_db(config.home / "factory.db")
    assert [c.status for c in db.list_commands(conn, run_id)] == ["interrupted"]
    assert ("left", "killed") in steps_of(config, run_id)


def test_ctrl_c_kills_a_command_running_in_a_parallel_branch(config, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    spec = find_flow(config, "toy-branches")
    conn = db.open_db(config.home / "factory.db")
    main_thread = threading.get_ident()

    def press_ctrl_c():
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            runs = db.list_runs(conn)
            if runs and any(c.status == "running" for c in db.list_commands(conn, runs[0].id)):
                signal.pthread_kill(main_thread, signal.SIGINT)
                return
            time.sleep(0.05)

    threading.Thread(target=press_ctrl_c, daemon=True).start()
    started = time.monotonic()
    args = spec.args_model(command="sleep 60", workspace=str(work))
    run_id, outcome = start_run(config, spec, args, io.StringIO())
    assert outcome.status == "failed" and "interrupted (Ctrl-C)" in outcome.error
    assert time.monotonic() - started < 15
    assert [c.status for c in db.list_commands(conn, run_id)] == ["interrupted"]
    # The stop is over: a next run in this process starts its commands.
    args = spec.args_model(command="echo again", workspace=str(work))
    assert start_run(config, spec, args, io.StringIO())[1].status == "done"


def slow_once(name):
    """A command that sleeps the first time it runs in a folder and is quick after that."""
    return f"if [ -f {name} ]; then echo again; else touch {name}; sleep 60; fi"


def both_branches_running(conn, run_id):
    return [c.status for c in db.list_commands(conn, run_id)] == ["running", "running"]


def check_both_branches_reran(config, run_id):
    conn = db.open_db(config.home / "factory.db")
    commands = [(c.node, c.status) for c in db.list_commands(conn, run_id)]
    assert sorted(commands[:2]) == [("left", "interrupted"), ("right", "interrupted")]
    assert sorted(commands[2:]) == [("left", "done"), ("right", "done")]
    steps = steps_of(config, run_id)
    for branch in ("left", "right"):
        assert [s for n, s in steps if n == branch] == ["killed", "done"]
    join = node_rounds(db.list_steps(conn, run_id))["join"][0]
    assert writes_of(config, run_id)[join] == {"joined": "LR"}


@pytest.mark.parametrize("stop", ["ctrl-c", "sleep"])
def test_resume_reruns_every_branch_that_was_stopped(config, tmp_path, stop):
    work = tmp_path / "work"
    work.mkdir()
    spec = find_flow(config, "toy-branches")
    args = spec.args_model(
        command=slow_once("left"), right_command=slow_once("right"), workspace=str(work)
    )
    if stop == "sleep":
        sleep_when(config, both_branches_running)
    else:
        conn = db.open_db(config.home / "factory.db")
        main_thread = threading.get_ident()

        def press_ctrl_c():
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                runs = db.list_runs(conn)
                if runs and both_branches_running(conn, runs[0].id):
                    signal.pthread_kill(main_thread, signal.SIGINT)
                    return
                time.sleep(0.05)

        threading.Thread(target=press_ctrl_c, daemon=True).start()
    started = time.monotonic()
    run_id, outcome = start_run(config, spec, args, io.StringIO())
    assert outcome.status == ("asleep" if stop == "sleep" else "failed")
    assert time.monotonic() - started < 15
    assert continue_run(config, run_id, io.StringIO()).status == "done"
    check_both_branches_reran(config, run_id)


FAILS_WHILE_MARKED = """
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel


class Args(BaseModel):
    marker: str
    where: str


class State(TypedDict, total=False):
    out: str


def build(ctx):
    marked = ctx.args is not None and Path(ctx.args.marker).exists()
    if marked and ctx.args.where == "build":
        raise RuntimeError("cannot build")

    def first(state):
        if Path(ctx.args.marker).exists() and ctx.args.where == "node":
            raise RuntimeError("first node failed")
        return {"out": "ok"}

    graph = StateGraph(State)
    graph.add_node("first", first)
    graph.add_edge(START, "first")
    graph.add_edge("first", END)
    return graph
"""


@pytest.mark.parametrize("where", ["build", "node"])
def test_a_run_that_failed_before_its_first_checkpoint_resumes(config, tmp_path, where, capsys):
    folder = tmp_path / "marked"
    folder.mkdir()
    (folder / "flow.py").write_text(FAILS_WHILE_MARKED)
    marker = tmp_path / "marker"
    marker.touch()
    spec = load_flow("marked", folder)
    args = spec.args_model(marker=str(marker), where=where)
    run_id, outcome = start_run(config, spec, args, io.StringIO())
    assert outcome.status == "failed"
    marker.unlink()
    assert continue_run(config, run_id, io.StringIO()).status == "done"
    assert steps_of(config, run_id)[-1] == ("first", "done")
    assert "RuntimeError" in capsys.readouterr().err


def open_connections() -> int:
    """How many SQLite connections of this process are still open."""
    count = 0
    for obj in gc.get_objects():
        if isinstance(obj, sqlite3.Connection):
            try:
                _ = obj.total_changes
            except sqlite3.ProgrammingError:  # closed
                continue
            count += 1
    return count


def test_a_taken_alias_leaves_no_connection_open(config):
    spec = find_flow(config, "toy")
    start_run(config, spec, spec.args_model(), io.StringIO(), name="same")
    before = open_connections()
    # The exception's traceback keeps create_run's frame, and what it did not close, alive.
    with pytest.raises(db.AliasTakenError) as taken:
        create_run(config, spec, spec.args_model(), io.StringIO(), name="same")
    assert open_connections() == before
    del taken


def test_a_refused_claim_leaves_no_connection_open(config):
    run_id, _ = start_toy(config)
    before = open_connections()
    with pytest.raises(RunClaimedError) as refused:
        continue_run(config, run_id, io.StringIO(), expected=("running", 999_999))
    assert open_connections() == before
    del refused


def running_with_pid(config, pid):
    """A toy run at its gate, then shown as running in the process `pid` (as after a crash or a
    wake without `floop sleep`: its heartbeat is old)."""
    run_id, _ = start_toy(config)
    with db.connect(config.home / "factory.db") as conn:
        seen = db.get_run(conn, run_id)
        assert db.claim_run(conn, run_id, pid, expected_status="waiting", expected_pid=seen.pid)
        conn.execute("UPDATE runs SET heartbeat_at = 0 WHERE id = ?", (run_id,))
    return run_id


def test_a_run_whose_process_is_alive_is_not_taken_over(config):
    alive = subprocess.Popen(["sleep", "30"])
    try:
        run_id = running_with_pid(config, alive.pid)
        with pytest.raises(RunClaimedError, match=f"pid {alive.pid}.*--force"):
            continue_run(config, run_id, io.StringIO(), expected=("running", alive.pid))
        with db.connect(config.home / "factory.db") as conn:
            assert db.get_run(conn, run_id).pid == alive.pid
        outcome = continue_run(
            config, run_id, io.StringIO(), expected=("running", alive.pid), force=True
        )
        assert outcome.status == "waiting"
    finally:
        alive.kill()
        alive.wait()


def test_a_run_whose_process_is_gone_is_taken_over(config):
    gone = subprocess.Popen(["true"])
    gone.wait()
    run_id = running_with_pid(config, gone.pid)
    assert continue_run(config, run_id, io.StringIO()).status == "waiting"


def test_a_run_taken_over_by_another_process_stops_and_writes_nothing(config):
    """The heartbeat finds that another process claimed the run: this one stops (here in the
    middle of a 30 s step) and leaves the run, and its steps, to the new owner."""
    taken = {}

    def take_over():
        with db.connect(config.home / "factory.db") as conn:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                run = next(iter(db.list_runs(conn)), None)
                if run and [s.node for s in db.list_steps(conn, run.id)] == ["start", "step"]:
                    assert db.claim_run(conn, run.id, 999_999, "running", os.getpid())
                    taken["steps"] = db.list_steps(conn, run.id)
                    return
                time.sleep(0.05)

    threading.Thread(target=take_over, daemon=True).start()
    started = time.monotonic()
    with pytest.raises(RunClaimedError, match="taken over"):
        start_toy(config, sleep=30)
    assert time.monotonic() - started < 15
    with db.connect(config.home / "factory.db") as conn:
        (run,) = db.list_runs(conn)
        assert (run.status, run.pid, run.error) == ("running", 999_999, None)
        assert db.list_steps(conn, run.id) == taken["steps"]


def test_the_heartbeat_survives_a_locked_database(config, capsys):
    path = config.home / "factory.db"
    with db.connect(path) as conn:
        db.create_run(
            conn,
            db.RunRow(
                id="r",
                flow="toy",
                flow_dir=EXAMPLES / "toy",
                flow_hash="h",
                args_json="{}",
                status="running",
                pid=os.getpid(),
                heartbeat_at=0.0,
                created_at=1.0,
                updated_at=1.0,
                error=None,
            ),
        )
    stop, lost = threading.Event(), threading.Event()
    watch = threading.Thread(
        target=_watch,
        args=(path, "r", os.getpid(), stop, lambda: False, lost.set),
        kwargs={"poll_s": 0.02, "beat_every_s": 0.05, "db_timeout_s": 0.05},
    )
    watch.start()
    try:
        with db.connect(path) as locker:
            locker.execute("BEGIN EXCLUSIVE")
            time.sleep(0.5)
            locker.execute("COMMIT")
        unlocked = time.time()
        with db.connect(path) as conn:
            wait_until(lambda: db.get_run(conn, "r").heartbeat_at > unlocked)
        assert watch.is_alive() and not lost.is_set()
    finally:
        stop.set()
        watch.join()
    assert "warning: heartbeat of run r failed: database is locked" in capsys.readouterr().err


def wait_until(condition, timeout: float = 10) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)
