# ABOUTME: Integration tests for the local executor: real subprocesses for run (captured output,
# ABOUTME: cwd, env, exit codes, timeout) and spawn (streamed stdout, stderr file, process group).
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from floop import db
from floop.command_log import CommandLog
from floop.config import Config
from floop.executor import ExecutorError, ExecutorTimeout, LocalExecutor

pytestmark = pytest.mark.integration


def test_run_captures_output_and_exit_code(tmp_path):
    done = LocalExecutor().run(["sh", "-c", "echo out; echo err >&2; exit 3"], cwd=tmp_path)
    assert done.returncode == 3
    assert done.stdout == "out\n"
    assert done.stderr == "err\n"


def test_run_uses_cwd_and_extra_env(tmp_path):
    done = LocalExecutor().run(["sh", "-c", 'pwd; echo "$FF_X"'], cwd=tmp_path, env={"FF_X": "y"})
    assert done.stdout.splitlines() == [str(tmp_path.resolve()), "y"]


def test_run_keeps_host_env(tmp_path):
    done = LocalExecutor().run(["sh", "-c", 'echo "$HOME"'], cwd=tmp_path)
    assert done.stdout.strip() == os.environ["HOME"]


def test_run_passes_stdin(tmp_path):
    assert LocalExecutor().run(["cat"], cwd=tmp_path, stdin="hello").stdout == "hello"


def test_run_timeout_raises_with_minutes(tmp_path):
    with pytest.raises(ExecutorTimeout, match="sleep timed out after 0.005 min"):
        LocalExecutor().run(["sleep", "5"], cwd=tmp_path, timeout=0.3)


def test_run_timeout_kills_forked_grandchildren(tmp_path):
    pidfile = tmp_path / "pid"
    started = time.monotonic()
    with pytest.raises(ExecutorTimeout):
        LocalExecutor().run(
            ["sh", "-c", f"sleep 30 & echo $! > {pidfile}; wait"], cwd=tmp_path, timeout=0.5
        )
    # The grandchild holds the output pipe; if it survived, run() would have waited for it.
    assert time.monotonic() - started < 5
    grandchild = int(pidfile.read_text())
    time.sleep(0.1)
    with pytest.raises(ProcessLookupError):
        os.kill(grandchild, 0)


def test_run_uses_the_default_timeout(tmp_path):
    with pytest.raises(ExecutorTimeout):
        LocalExecutor(default_timeout_s=0.3).run(["sleep", "5"], cwd=tmp_path)


def test_agent_home_is_host_home():
    assert LocalExecutor().agent_home == Path.home()


def test_spawn_streams_stdout_and_writes_stderr_file(tmp_path):
    stderr = tmp_path / "call.stderr"
    with LocalExecutor().spawn(
        ["sh", "-c", "echo one; echo two; echo warn >&2"], cwd=tmp_path, stderr_path=stderr
    ) as proc:
        lines = list(proc.stdout)
    assert proc.returncode == 0
    assert lines == ["one\n", "two\n"]
    assert stderr.read_text() == "warn\n"


def test_spawn_has_own_process_group_and_empty_stdin(tmp_path):
    with LocalExecutor().spawn(
        ["sh", "-c", "cat; ps -o pgid= -p $$"], cwd=tmp_path, stderr_path=tmp_path / "e"
    ) as proc:
        out = proc.stdout.read()
    assert proc.returncode == 0
    assert int(out.strip()) == proc.pid


def wait_for_file(path, timeout=10.0):
    deadline = time.monotonic() + timeout
    while not (path.exists() and path.read_text().strip()):
        assert time.monotonic() < deadline, f"{path} never written"
        time.sleep(0.05)
    return int(path.read_text())


def gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def test_ctrl_c_kills_the_command_group(tmp_path):
    pidfile = tmp_path / "pid"
    command = f"sleep 30 & echo $! > {pidfile}; wait"
    script = (
        "from pathlib import Path\n"
        "from floop.executor import LocalExecutor\n"
        f"LocalExecutor().run(['sh', '-c', {command!r}], cwd=Path('.'))\n"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", script], cwd=tmp_path, stderr=subprocess.DEVNULL
    )
    grandchild = wait_for_file(pidfile)
    child.send_signal(signal.SIGINT)
    child.wait(timeout=10)
    time.sleep(0.2)
    assert gone(grandchild)


def test_timeout_with_an_escaped_process_holding_the_pipe(tmp_path):
    pidfile = tmp_path / "pid"
    escape = f"{sys.executable} -c 'import os, time; os.setsid(); time.sleep(30)'"
    started = time.monotonic()
    try:
        with pytest.raises(ExecutorTimeout, match="timed out"):
            LocalExecutor().run(
                ["sh", "-c", f"{escape} & echo $! > {pidfile}"], cwd=tmp_path, timeout=0.5
            )
        assert time.monotonic() - started < 15
    finally:
        os.kill(wait_for_file(pidfile), signal.SIGKILL)


def test_cwd_outside_the_workspace_refused(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    ex = LocalExecutor(workspace=workspace)
    assert ex.run(["true"], cwd=workspace).returncode == 0
    with pytest.raises(ExecutorError, match="outside the workspace"):
        ex.run(["true"], cwd=tmp_path)
    with pytest.raises(ExecutorError, match="outside the workspace"):
        ex.spawn(["true"], cwd=tmp_path, stderr_path=tmp_path / "err")


def test_spawn_feeds_stdin_from_a_file(tmp_path):
    (tmp_path / "in.txt").write_text("from the file\n")
    with LocalExecutor().spawn(
        ["cat"], cwd=tmp_path, stderr_path=tmp_path / "err", stdin_path=tmp_path / "in.txt"
    ) as proc:
        assert proc.stdout.read() == "from the file\n"


def test_kill_stops_the_spawned_group(tmp_path):
    ex = LocalExecutor()
    pid_file = tmp_path / "child.pid"
    with ex.spawn(
        ["sh", "-c", f"sleep 300 & echo $! > {pid_file}; wait"],
        cwd=tmp_path,
        stderr_path=tmp_path / "err",
    ) as proc:
        deadline = time.time() + 5
        while not pid_file.exists() or not pid_file.read_text().strip():
            assert time.time() < deadline
            time.sleep(0.05)
        child = int(pid_file.read_text())
        assert ex.kill_ref(proc) is None
        ex.kill(proc)
    proc.wait()
    deadline = time.time() + 5
    while _alive(child):
        assert time.time() < deadline, "the forked sleep survived kill()"
        time.sleep(0.05)


def test_stage_uses_the_folder_in_place(tmp_path):
    assert LocalExecutor().stage(tmp_path, "001-call") == tmp_path


def test_project_env_reaches_run_and_spawn_and_the_call_env_overrides_it(tmp_path):
    ex = LocalExecutor(env={"PROJ_P": "project", "PROJ_Q": "project"})
    done = ex.run(["sh", "-c", 'echo "$PROJ_P $PROJ_Q"'], cwd=tmp_path, env={"PROJ_Q": "call"})
    assert done.stdout == "project call\n"
    with ex.spawn(
        ["sh", "-c", 'echo "$PROJ_P $PROJ_Q"'],
        cwd=tmp_path,
        stderr_path=tmp_path / "err",
        env={"PROJ_Q": "call"},
    ) as proc:
        assert proc.stdout.read() == "project call\n"


def _alive(pid: int) -> bool:
    ps = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return ps.returncode == 0 and not ps.stdout.strip().startswith("Z")


@pytest.fixture
def logged(tmp_path):
    """A LocalExecutor with a CommandLog for run `r1`, and where its rows and logs end up."""
    home = tmp_path / "ff-home"
    run_dir = home / "runs" / "r1"
    run_dir.mkdir(parents=True)
    config = Config(home=home, flow_paths=[], opener=None)
    work = tmp_path / "work"
    work.mkdir()
    executor = LocalExecutor(commands=CommandLog(config, "r1", run_dir))
    return executor, work, run_dir, home / "factory.db"


def rows_of(db_path):
    return db.list_commands(db.open_db(db_path), "r1")


def test_output_reaches_the_log_while_the_command_runs(logged):
    executor, work, run_dir, db_path = logged
    result = {}
    runner = threading.Thread(
        target=lambda: result.update(
            done=executor.run(["sh", "-c", "echo one; sleep 2; echo two >&2"], cwd=work)
        )
    )
    runner.start()
    log = run_dir / "commands" / "001--.log"
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and not (log.exists() and "one" in log.read_text()):
        time.sleep(0.05)
    assert log.read_text() == "one\n"
    assert rows_of(db_path)[0].status == "running"
    runner.join()
    assert log.read_text() == "one\ntwo\n"
    (row,) = rows_of(db_path)
    assert (row.status, row.exit_code, row.log) == ("done", 0, "commands/001--.log")
    assert row.argv == ["sh", "-c", "echo one; sleep 2; echo two >&2"]
    assert (row.node, row.task_id, row.cwd) == ("-", None, str(work))
    assert (result["done"].stdout, result["done"].stderr) == ("one\n", "two\n")


def test_a_nonzero_exit_is_done_with_its_code(logged):
    executor, work, _, db_path = logged
    assert executor.run(["sh", "-c", "exit 3"], cwd=work).returncode == 3
    (row,) = rows_of(db_path)
    assert (row.status, row.exit_code) == ("done", 3)


def test_a_timed_out_command_is_recorded_and_its_grandchild_dies(logged):
    executor, work, run_dir, db_path = logged
    pidfile = work / "pid"
    with pytest.raises(ExecutorTimeout):
        executor.run(
            ["sh", "-c", f"echo before; sleep 30 & echo $! > {pidfile}; wait"],
            cwd=work,
            timeout=0.7,
        )
    (row,) = rows_of(db_path)
    assert (row.status, row.exit_code) == ("timed out", None)
    assert row.ended_at is not None
    assert (run_dir / row.log).read_text() == "before\n"
    time.sleep(0.1)
    with pytest.raises(ProcessLookupError):
        os.kill(int(pidfile.read_text()), 0)


def test_a_command_that_cannot_start_is_recorded_as_interrupted(logged):
    executor, work, _, db_path = logged
    with pytest.raises(FileNotFoundError):
        executor.run(["no-such-command-ff"], cwd=work)
    assert [r.status for r in rows_of(db_path)] == ["interrupted"]


def test_commands_are_numbered_from_one(logged):
    executor, work, run_dir, db_path = logged
    executor.run(["true"], cwd=work)
    executor.run(["true"], cwd=work)
    assert [r.seq for r in rows_of(db_path)] == [1, 2]
    assert sorted(p.name for p in (run_dir / "commands").iterdir()) == ["001--.log", "002--.log"]


def test_stdin_is_passed_and_logged_output_is_complete(logged):
    executor, work, run_dir, db_path = logged
    done = executor.run(["cat"], cwd=work, stdin="a\nb")
    assert done.stdout == "a\nb"
    assert (run_dir / rows_of(db_path)[0].log).read_text() == "a\nb"


def test_without_a_command_log_nothing_is_written(tmp_path):
    LocalExecutor().run(["echo", "x"], cwd=tmp_path)
    assert list(tmp_path.iterdir()) == []
