# ABOUTME: E2E tests for run, status, show, respond and resume against the toy flow, through the
# ABOUTME: real CLI in subprocesses: gates, answers, kill -9 + resume, and changed-flow checks.
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

import pytest

from floop import db

from ..conftest import REPO

pytestmark = pytest.mark.e2e


def run_id_of(result) -> str:
    first = result.stdout.splitlines()[0]
    assert first.startswith("run ")
    return first.split()[1]


def alias_of(result) -> str:
    """The alias in the first line, `run <id> (<alias>)`."""
    first = result.stdout.splitlines()[0]
    assert first.endswith(")") and " (" in first
    return first.split(" (", 1)[1][:-1]


def status_of(ff, run_id) -> str:
    for line in ff("status").stdout.splitlines():
        parts = line.split()
        if parts and parts[1] == run_id:
            return parts[3]
    raise AssertionError(f"{run_id} not in status output")


def start_background(ff_home, *args):
    env = {**os.environ, "FLOOP_HOME": str(ff_home)}
    return subprocess.Popen(
        [sys.executable, "-m", "floop.cli", "run", "toy", *args],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def wait_for_steps(ff_home, nodes_started: int, timeout: float = 30) -> str:
    """Wait until the newest run has started `nodes_started` steps; return its id."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if (ff_home / "factory.db").exists():
            conn = db.open_db(ff_home / "factory.db")
            runs = db.list_runs(conn)
            if runs and len(db.list_steps(conn, runs[0].id)) >= nodes_started:
                return runs[0].id
            conn.close()
        time.sleep(0.1)
    raise AssertionError("run did not reach the expected step")


def test_run_stops_at_gate_and_status_shows_waiting(ff):
    result = ff("run", "toy")
    run_id = run_id_of(result)
    assert "Toy flow at round 2." in result.stdout
    assert "artifacts/count-r2.txt" in result.stdout
    assert f"floop respond {run_id}" in result.stdout
    assert status_of(ff, run_id) == "waiting"


def test_flow_help_lists_args(ff):
    out = ff("run", "toy", "--help").stdout
    for option in ("--rounds", "--sleep", "--fail-at"):
        assert option in out
    assert "Loop iterations before the gate" in out


def test_respond_invalid_answer_rejected(ff):
    run_id = run_id_of(ff("run", "toy"))
    result = ff("respond", run_id, "--set", "decision=maybe", check=False)
    assert result.returncode == 1
    assert "decision" in result.stderr
    assert "approve" in result.stderr
    assert status_of(ff, run_id) == "waiting"


def test_respond_unknown_field_rejected(ff):
    run_id = run_id_of(ff("run", "toy"))
    result = ff("respond", run_id, "--set", "colour=red", check=False)
    assert result.returncode == 1
    assert "colour" in result.stderr
    assert status_of(ff, run_id) == "waiting"


def test_respond_valid_answer_continues(ff):
    run_id = run_id_of(ff("run", "toy"))
    result = ff("respond", run_id, "--set", "decision=reject", "--set", "note=again")
    assert "Toy flow at round 4." in result.stdout
    assert status_of(ff, run_id) == "waiting"
    ff("respond", run_id, "--set", "decision=approve")
    assert status_of(ff, run_id) == "done"


def test_respond_on_done_run_refused(ff):
    run_id = run_id_of(ff("run", "toy"))
    ff("respond", run_id, "--set", "decision=approve")
    result = ff("respond", run_id, "--set", "decision=approve", check=False)
    assert result.returncode == 1
    assert f"run {run_id} is done, not waiting" in result.stderr


def test_kill_9_then_resume(ff, ff_home):
    proc = start_background(ff_home, "--sleep", "3")
    try:
        run_id = wait_for_steps(ff_home, nodes_started=2)
        proc.send_signal(signal.SIGKILL)
        proc.wait(timeout=10)
    finally:
        proc.kill()
        proc.wait()
    assert status_of(ff, run_id) == "dead"
    result = ff("resume", run_id)
    assert "Toy flow at round 2." in result.stdout
    assert status_of(ff, run_id) == "waiting"
    conn = db.open_db(ff_home / "factory.db")
    assert [s.node for s in db.list_steps(conn, run_id)].count("start") == 1


def test_resume_on_live_run_refused(ff, ff_home):
    proc = start_background(ff_home, "--sleep", "5")
    try:
        run_id = wait_for_steps(ff_home, nodes_started=2)
        result = ff("resume", run_id, check=False)
        assert result.returncode == 1
        assert "still running" in result.stderr
    finally:
        proc.kill()
        proc.wait()


@pytest.mark.parametrize("detach", [False, True])
def test_a_suspended_run_is_taken_over_only_with_force_and_then_stops(ff, ff_home, detach):
    """A suspended process (as in a laptop's sleep) is alive with a stale heartbeat: `status`
    shows the run dead, but resume needs --force. Woken up, the old process stops without
    touching the run."""
    env = {**os.environ, "FLOOP_HOME": str(ff_home)}
    old = subprocess.Popen(
        [sys.executable, "-m", "floop.cli", "run", "toy", "--sleep", "2"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        run_id = wait_for_steps(ff_home, nodes_started=2)
        old.send_signal(signal.SIGSTOP)
        with db.connect(ff_home / "factory.db") as conn:
            conn.execute("UPDATE runs SET heartbeat_at = 0 WHERE id = ?", (run_id,))
        assert status_of(ff, run_id) == "dead"
        refused = ff("resume", run_id, check=False)
        assert refused.returncode == 1
        assert f"still running in pid {old.pid}" in refused.stderr
        assert "--force" in refused.stderr
        if detach:
            ff("resume", run_id, "--force", "--detach")
            deadline = time.monotonic() + 30
            while status_of(ff, run_id) != "waiting":
                assert time.monotonic() < deadline
                time.sleep(0.2)
        else:
            assert "Toy flow at round 2." in ff("resume", run_id, "--force").stdout
        old.send_signal(signal.SIGCONT)
        _, stderr = old.communicate(timeout=30)
        assert old.returncode == 1
        assert f"error: run {run_id} was taken over by another process; stopped" in stderr
        assert status_of(ff, run_id) == "waiting"
    finally:
        old.kill()
        old.communicate()


def test_resume_on_waiting_run_points_to_respond(ff):
    run_id = run_id_of(ff("run", "toy"))
    result = ff("resume", run_id, check=False)
    assert result.returncode == 1
    assert "respond" in result.stderr


def test_failed_run_exit_1_and_resume_allowed(ff):
    result = ff("run", "toy", "--fail-at", "1", check=False)
    assert result.returncode == 1
    assert "RuntimeError: toy failure" in result.stderr
    run_id = run_id_of(result)
    assert status_of(ff, run_id) == "failed"
    again = ff("resume", run_id, check=False)
    assert again.returncode == 1
    assert "RuntimeError: toy failure" in again.stderr


def test_changed_flow_requires_force(ff, ff_home, tmp_path):
    flows = tmp_path / "my-flows"
    shutil.copytree(REPO / "flows" / "toy", flows / "toy")
    (ff_home / "config.toml").write_text(f'flow_paths = ["{flows.as_posix()}"]\n')
    run_id = run_id_of(ff("run", "toy"))
    with (flows / "toy" / "flow.py").open("a") as f:
        f.write("# changed\n")
    result = ff("respond", run_id, "--set", "decision=approve", check=False)
    assert result.returncode == 1
    assert "--force" in result.stderr
    assert status_of(ff, run_id) == "waiting"
    forced = ff("respond", run_id, "--set", "decision=approve", "--force")
    assert "changed" in forced.stderr
    assert status_of(ff, run_id) == "done"


def test_status_row_of_a_run_at_its_gate_shows_human_check(ff):
    run_id = run_id_of(ff("run", "toy"))
    row = next(x for x in ff("status").stdout.splitlines() if run_id in x)
    assert row.endswith("human_check")


def test_show_lists_steps_and_gate(ff):
    run_id = run_id_of(ff("run", "toy"))
    out = ff("show", run_id).stdout
    assert "toy" in out
    assert "waiting" in out
    for node in ("start", "step", "human_check"):
        assert node in out
    assert "Toy flow at round 2." in out
    assert "count-r2.txt" in out


def test_unknown_run_is_an_error(ff):
    result = ff("show", "nope", check=False)
    assert result.returncode == 1
    assert "unknown run" in result.stderr


def test_respond_prompts_for_each_field(ff):
    run_id = run_id_of(ff("run", "toy"))
    result = ff("respond", run_id, input="approve\nlooks good\n")
    assert "decision (approve/reject)" in result.stdout
    assert "note" in result.stdout
    assert status_of(ff, run_id) == "done"


def test_respond_prompt_rejects_invalid_choice(ff):
    run_id = run_id_of(ff("run", "toy"))
    result = ff("respond", run_id, input="maybe\n\n", check=False)
    assert result.returncode == 1
    assert "approve" in result.stderr
    assert status_of(ff, run_id) == "waiting"


def test_respond_on_changed_flow_does_not_import_it(ff, ff_home, tmp_path):
    flows = tmp_path / "my-flows"
    shutil.copytree(REPO / "flows" / "toy", flows / "toy")
    (ff_home / "config.toml").write_text(f'flow_paths = ["{flows.as_posix()}"]\n')
    run_id = run_id_of(ff("run", "toy"))
    marker = tmp_path / "imported"
    with (flows / "toy" / "flow.py").open("a") as f:
        f.write(f"\nopen({str(marker)!r}, 'w').close()\n")
    result = ff("respond", run_id, "--set", "decision=approve", check=False)
    assert result.returncode == 1
    assert not marker.exists()


def test_missing_flow_folder_is_clean_error(ff, ff_home, tmp_path):
    flows = tmp_path / "my-flows"
    shutil.copytree(REPO / "flows" / "toy", flows / "toy")
    (ff_home / "config.toml").write_text(f'flow_paths = ["{flows.as_posix()}"]\n')
    run_id = run_id_of(ff("run", "toy"))
    shutil.rmtree(flows / "toy")
    for args in (["respond", run_id, "--set", "decision=approve", "--force"], ["show", run_id]):
        result = ff(*args, check=False)
        assert result.returncode == 1, args
        assert "error: " in result.stderr, args
        assert "Traceback" not in result.stderr, args


def test_status_groups_waiting_before_done(ff):
    done_id = run_id_of(ff("run", "toy"))
    ff("respond", done_id, "--set", "decision=approve")
    waiting_id = run_id_of(ff("run", "toy"))
    out = ff("status").stdout
    assert "── waiting (1) " in out and "── done (1) " in out
    assert out.index("── waiting") < out.index(waiting_id) < out.index("── done")
    assert out.index("── done") < out.index(done_id)


def test_show_never_fails_while_answers_land(ff):
    """`show` of a run being answered sees it waiting at a gate or running, never waiting
    without a gate (an answer landing between its reads)."""
    run_id = run_id_of(ff("run", "toy", "--rounds", "1", "--sleep", "0.3"))
    stop = threading.Event()
    failures = []

    def show_in_a_loop():
        while not stop.is_set():
            result = ff("show", run_id, check=False)
            if result.returncode != 0:
                failures.append(result.stderr)

    showers = [threading.Thread(target=show_in_a_loop) for _ in range(4)]
    for shower in showers:
        shower.start()
    try:
        for _ in range(10):
            ff("respond", run_id, "--set", "decision=reject")
    finally:
        stop.set()
        for shower in showers:
            shower.join()
    assert failures == []


def test_show_prints_one_row_per_gate(ff):
    run_id = run_id_of(ff("run", "toy"))
    waiting = [x for x in ff("show", run_id).stdout.splitlines() if "human_check" in x]
    assert len(waiting) == 1 and waiting[0].endswith("human: waiting")
    ff("respond", run_id, "--set", "decision=approve")
    steps = ff("show", run_id).stdout.split("calls:")[0]
    gate = [x for x in steps.splitlines() if "human_check" in x]
    assert len(gate) == 1 and gate[0].endswith("human: answered  wrote: decision, note")
    assert not [x for x in steps.splitlines() if x.endswith(" waiting")]


def test_run_without_a_name_has_no_alias(ff):
    result = ff("run", "toy")
    run_id = run_id_of(result)
    assert result.stdout.splitlines()[0] == f"run {run_id}"
    assert re.search(rf"^-\s+{run_id}\s", ff("status").stdout, re.M)
    assert "\nalias " not in ff("show", run_id).stdout


def test_name_is_used_and_shown_everywhere(ff):
    result = ff("run", "toy", "--alias", "Mine")
    run_id = run_id_of(result)
    assert result.stdout.splitlines()[0] == f"run {run_id} (mine)"
    assert "floop respond mine" in result.stdout
    assert re.search(rf"^mine\s+{run_id}\s", ff("status").stdout, re.M)
    shown = ff("show", "mine").stdout
    assert f"run      {run_id}" in shown and "alias    mine" in shown
    assert f"run      {run_id}" in ff("show", "MINE").stdout


def test_a_taken_name_refuses_to_start(ff, ff_home):
    first = run_id_of(ff("run", "toy", "--alias", "mine"))
    result = ff("run", "toy", "--alias", "mine", check=False)
    assert result.returncode == 1
    assert result.stderr.strip() == (
        f"error: alias mine is taken by run {first}; choose another with --alias"
    )
    conn = db.open_db(ff_home / "factory.db")
    assert [r.id for r in db.list_runs(conn)] == [first]
    assert [p.name for p in (ff_home / "runs").iterdir()] == [first]


def test_a_bad_name_is_a_usage_error_and_creates_nothing(ff, ff_home):
    result = ff("run", "toy", "--alias", "bad name", check=False)
    assert result.returncode == 2
    assert result.stderr.startswith("error: bad alias 'bad name'")
    assert len(result.stderr.strip().splitlines()) == 1
    assert not (ff_home / "factory.db").exists() or not db.list_runs(
        db.open_db(ff_home / "factory.db")
    )


def test_run_help_shows_alias(ff):
    assert "--alias" in ff("run", "toy", "--help").stdout


def test_respond_works_with_an_alias(ff):
    ff("run", "toy", "--alias", "mine")
    result = ff("respond", "mine", "--set", "decision=approve")
    assert "done" in result.stdout
    assert status_of(ff, run_id_of(ff("run", "toy"))) == "waiting"


def test_resume_works_with_an_alias(ff):
    result = ff("run", "toy", "--fail-at", "1", "--alias", "broken", check=False)
    assert result.returncode == 1
    again = ff("resume", "broken", check=False)
    assert "unknown run" not in again.stderr
    assert "toy failure" in again.stderr


def test_delete_works_with_an_alias_and_frees_it(ff, ff_home):
    kept = run_id_of(ff("run", "toy", "--alias", "keep"))
    gone = run_id_of(ff("run", "toy", "--alias", "gone"))
    out = ff("delete", "gone", kept, "--yes").stdout
    assert "deleted 2 run(s)" in out
    assert re.search(rf"^gone\s+{gone}\s", out, re.M)
    assert not (ff_home / "runs" / gone).exists()
    assert run_id_of(ff("run", "toy", "--alias", "gone"))
    assert ff("delete", "nope", "--yes", check=False).returncode == 1


def test_show_prints_what_each_step_wrote(ff):
    run_id = run_id_of(ff("run", "toy"))
    out = ff("show", run_id).stdout
    step_lines = [line for line in out.splitlines() if " step " in line and "done" in line]
    assert len(step_lines) == 2
    assert step_lines[0].endswith("wrote: round, artifacts")
    gate_line = next(line for line in out.splitlines() if "human_check" in line)
    assert "wrote:" not in gate_line
    ff("respond", run_id, "--set", "decision=approve", "--set", "note=fine")
    gate_line = next(
        line for line in ff("show", run_id).stdout.splitlines() if "human_check" in line
    )
    assert gate_line.endswith("human: answered  wrote: decision, note")


def test_show_node_prints_the_values_of_a_round(ff):
    run_id = run_id_of(ff("run", "toy"))
    first = ff("show", run_id, "--node", "step", "--round", "1").stdout
    assert "node step, round 1 of 2" in first
    assert "    1\n" in first and "artifacts/count-r1.txt" in first
    assert "count-r2.txt" not in first
    last = ff("show", run_id, "--node", "step").stdout
    assert "round 2 of 2" in last and "artifacts/count-r2.txt" in last


def test_show_node_errors(ff):
    run_id = run_id_of(ff("run", "toy"))
    out_of_range = ff("show", run_id, "--node", "step", "--round", "9", check=False)
    assert out_of_range.returncode == 1
    assert "no round 9" in out_of_range.stderr and "1, 2" in out_of_range.stderr
    unknown = ff("show", run_id, "--node", "nope", check=False)
    assert unknown.returncode == 1
    assert f"error: run {run_id} has no step nope" in unknown.stderr
    both = ff("show", run_id, "--node", "step", "--call", "1", check=False)
    assert both.returncode == 2
    assert "cannot be given together" in both.stderr


def test_show_has_no_commands_for_the_toy_flow(ff):
    run_id = run_id_of(ff("run", "toy"))
    assert "commands: none" in ff("show", run_id).stdout


def test_show_lists_the_commands_a_run_made_and_delete_removes_them(ff, ff_home, workdir):
    result = ff("run", "toy-branches", "--command", "echo hi", "--workspace", str(workdir))
    run_id = run_id_of(result)
    out = ff("show", run_id).stdout
    section = out.split("commands:")[1].splitlines()
    assert section[0] == ""
    row = section[1].split()
    assert row[:3] == ["1", "left", "done"] and row[3] == "0"
    assert "sh -c 'echo hi'" in section[1] and section[1].endswith("commands/001-left.log")
    assert (ff_home / "runs" / run_id / "commands" / "001-left.log").read_text() == "hi\n"
    node = ff("show", run_id, "--node", "left").stdout
    assert "commands:" in node and "sh -c 'echo hi'" in node
    other = ff("show", run_id, "--node", "right").stdout
    assert "commands: none" in other
    ff("delete", run_id, "--yes")
    conn = db.open_db(ff_home / "factory.db")
    assert db.list_commands(conn, run_id) == []
    assert not (ff_home / "runs" / run_id).exists()
