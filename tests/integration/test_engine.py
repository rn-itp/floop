# ABOUTME: Integration tests for the engine: the real toy flow on real LangGraph + SqliteSaver in a
# ABOUTME: temp factory home; gates, reject loops, failures, steps and heartbeats.
import io
import shutil
from contextlib import redirect_stderr

import pytest

from flow_factory import db
from flow_factory.agents.profile import ProfileError
from flow_factory.agents.runner import check_agents
from flow_factory.config import load_config
from flow_factory.discovery import find_flow, load_flow
from flow_factory.engine import continue_run, start_run

from ..conftest import REPO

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
    assert outcome.gate["artifacts"] == {"last": "artifacts/count-r2.txt"}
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
    from flow_factory.engine import RunClaimedError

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
    from flow_factory.discovery import load_flow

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


def test_unknown_isolation_refuses_to_start(config, tmp_path):
    flows = tmp_path / "flows"
    shutil.copytree(REPO / "flows" / "toy_agent", flows / "toy_agent")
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


class State(TypedDict, total=False):
    out: str


def build(ctx):
    def slow(state):
        done = ctx.executor("local", Path.cwd()).run(
            ["sleep", str(ctx.args.seconds)], cwd=Path.cwd()
        )
        return {"out": str(done.returncode)}

    graph = StateGraph(State)
    graph.add_node("slow", slow)
    graph.add_edge(START, "slow")
    graph.add_edge("slow", END)
    return graph
"""


def test_command_timeout_fails_the_step_and_resume_retries(ff_home, tmp_path):
    (tmp_path / "slow").mkdir()
    (tmp_path / "slow" / "flow.py").write_text(SLOW_FLOW)
    config_file = ff_home / "config.toml"
    original = config_file.read_text()
    config_file.write_text("command_timeout_min = 0.005\n" + original)
    spec = load_flow("slow", tmp_path / "slow")
    stderr = io.StringIO()
    with redirect_stderr(stderr):
        run_id, outcome = start_run(
            load_config(ff_home), spec, spec.args_model(seconds=2), io.StringIO()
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
    shutil.copytree(REPO / "flows" / "toy_agent", flows / "toy_agent")
    profile = flows / "toy_agent" / "agents" / "echo.toml"
    profile.write_text(profile.read_text() + f"\n[tools]\nallow = [{allow}]\n")
    spec = load_flow("toy-agent", flows / "toy_agent")
    with pytest.raises(ProfileError, match="any shell command.*local.*allow_any_shell_on_local"):
        start_run(config, spec, spec.args_model(cwd=tmp_path / "w"), io.StringIO())
    assert db.list_runs(db.open_db(config.home / "factory.db")) == []


def test_any_shell_allowed_with_the_flag_or_in_a_sandbox(ff_home, tmp_path):
    flows = tmp_path / "flows"
    shutil.copytree(REPO / "flows" / "toy_agent", flows / "toy_agent")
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
