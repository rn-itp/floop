# ABOUTME: Integration tests for the local executor: real subprocesses for run (captured output,
# ABOUTME: cwd, env, exit codes, timeout) and spawn (streamed stdout, stderr file, process group).
import os
import time
from pathlib import Path

import pytest

from flow_factory.executor import ExecutorTimeout, LocalExecutor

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
