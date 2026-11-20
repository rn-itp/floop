# ABOUTME: E2E test of the node in `status` and the agent activity in `show`: a Haiku agent runs
# ABOUTME: `sleep 8`; `show` prints its activity while it runs and after the run is killed (dead).
import os
import shutil
import signal
import subprocess
import sys
import time

import pytest

from floop import db

from ..conftest import REPO

pytestmark = pytest.mark.e2e

PROMPT = (
    "Run the shell command `sleep 8` with the Bash tool and wait for it. "
    "Then put the word $word in the word field.\n"
)


def wait_for(check, timeout=90.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.5)
    raise AssertionError("condition not met in time")


def row_of(ff, run_id: str) -> str:
    lines = ff("status").stdout.splitlines()
    return next(line for line in lines if line.split()[1:2] == [run_id])


def row_with(ff, run_id: str, text: str) -> str | None:
    row = row_of(ff, run_id)
    return row if text in row else None


def show_with(ff, run_id: str, text: str) -> str | None:
    out = ff("show", run_id).stdout
    return out if text in out else None


def test_status_and_show_report_the_running_agent(ff, ff_home, tmp_path, workdir):
    flows = tmp_path / "my-flows"
    shutil.copytree(REPO / "flows" / "toy_agent", flows / "toy_agent")
    folder = flows / "toy_agent"
    (folder / "prompts" / "echo.md").write_text(PROMPT)
    profile = folder / "agents" / "echo.toml"
    profile.write_text(profile.read_text() + '\n[tools]\nallow = ["Bash(sleep:*)"]\n')
    config = (ff_home / "config.toml").read_text()
    (ff_home / "config.toml").write_text(
        config.replace((REPO / "flows").as_posix(), flows.as_posix())
    )

    env = {**os.environ, "FLOOP_HOME": str(ff_home)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "floop.cli", "run", "toy-agent", "--cwd", str(workdir)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    conn = db.open_db(ff_home / "factory.db")
    agent_pid = None
    try:
        run_id = proc.stdout.readline().split()[1]
        shown = wait_for(lambda: show_with(ff, run_id, "Bash: sleep 8"))
        assert "ask r1, " in shown
        running = row_of(ff, run_id)
        assert " running " in running
        assert "ask" in running and "Bash: sleep 8" not in running

        agent_pid = db.list_calls(conn, run_id)[-1].pid
        os.kill(proc.pid, signal.SIGKILL)
        proc.wait()
        dead = wait_for(lambda: row_with(ff, run_id, " dead "))
        assert "Bash: sleep 8" not in dead
        assert "Bash: sleep 8" in ff("show", run_id).stdout
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdout.close()
        if agent_pid is not None:
            try:
                os.killpg(agent_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
