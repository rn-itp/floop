# ABOUTME: E2E tests (Haiku) for an agent call interrupted mid-way: by kill -9, Ctrl-C or `floop
# ABOUTME: sleep`. `resume`/`wake` kill any leftover agent and continue the same session to the end.
import os
import shutil
import signal
import subprocess
import sys
import time

import pytest

from floop import db

from ..conftest import REPO

pytestmark = [pytest.mark.e2e, pytest.mark.slow]

PROMPT = (
    "Run the shell command `sleep 15` with the Bash tool and wait for it. "
    "Then put the word $word in the word field.\n"
)


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.fixture
def sleepy_flow(ff_home, tmp_path):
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
    return ff_home


def start_and_wait_for_sleep(ff_home, workdir):
    env = {**os.environ, "FLOOP_HOME": str(ff_home)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "floop.cli", "run", "toy-agent", "--cwd", str(workdir)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    run_id = proc.stdout.readline().split()[1]
    conn = db.open_db(ff_home / "factory.db")
    deadline = time.monotonic() + 90
    while True:
        calls = db.list_calls(conn, run_id)
        if calls and (calls[-1].last_event or "").startswith("Bash: sleep"):
            return proc, run_id, conn, calls[-1].pid
        assert time.monotonic() < deadline, "agent never started sleeping"
        time.sleep(0.3)


def check_continued(ff, ff_home, conn, run_id):
    first, second = db.list_calls(conn, run_id)
    assert first.status == "interrupted"
    assert (second.status, second.resumed) == ("done", True)
    assert second.session_id == first.session_id
    prompt = ff_home / "runs" / run_id / "calls" / "002-ask-r1.prompt.md"
    assert "You were interrupted" in prompt.read_text()
    assert " done " in ff("status").stdout


def test_kill_9_then_resume_continues_the_session(ff, sleepy_flow, workdir):
    proc, run_id, conn, agent_pid = start_and_wait_for_sleep(sleepy_flow, workdir)
    proc.kill()
    proc.communicate()
    assert alive(agent_pid), "the agent outlives its killed run (that is the point)"
    ff("resume", run_id, timeout=180)
    assert not alive(agent_pid)
    check_continued(ff, sleepy_flow, conn, run_id)


def test_ctrl_c_kills_the_agent_and_resume_continues(ff, sleepy_flow, workdir):
    proc, run_id, conn, agent_pid = start_and_wait_for_sleep(sleepy_flow, workdir)
    proc.send_signal(signal.SIGINT)
    _, err = proc.communicate(timeout=30)
    assert proc.returncode == 1 and f"floop resume {run_id}" in err
    time.sleep(0.3)
    assert not alive(agent_pid)
    assert db.list_calls(conn, run_id)[-1].status == "interrupted"
    ff("resume", run_id, timeout=180)
    check_continued(ff, sleepy_flow, conn, run_id)


def test_sleep_compacts_the_stopped_session_and_wake_continues_it(ff, sleepy_flow, workdir):
    config = sleepy_flow / "config.toml"
    config.write_text("compact_before_gate_above_tokens = 1\n" + config.read_text())
    proc, run_id, conn, agent_pid = start_and_wait_for_sleep(sleepy_flow, workdir)
    assert ff("sleep", timeout=180).stdout.splitlines()[1] == f"{run_id}  asleep"
    stdout, _ = proc.communicate(timeout=30)
    assert proc.returncode == 0 and f"wake it with: floop wake {run_id}" in stdout
    assert not alive(agent_pid)
    stopped, compaction = db.list_calls(conn, run_id)
    assert stopped.status == "interrupted"
    assert (compaction.kind, compaction.status) == ("compact", "done")
    assert compaction.session_id == stopped.session_id
    assert ff("wake").stdout.splitlines()[-1] == "all runs awake"
    deadline = time.monotonic() + 180
    while db.get_run(conn, run_id).status != "done":
        assert time.monotonic() < deadline, "the woken run never finished"
        time.sleep(0.5)
    *_, continued = db.list_calls(conn, run_id)
    assert (continued.status, continued.resumed) == ("done", True)
    assert continued.session_id == stopped.session_id
    prompt = sleepy_flow / "runs" / run_id / "calls" / "003-ask-r1.prompt.md"
    assert "You were interrupted" in prompt.read_text()
