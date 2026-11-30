# ABOUTME: Integration tests for killing a leftover agent process group after a crash: real
# ABOUTME: processes; only a live process whose command names claude is killed, with its children.
import os
import signal
import subprocess
import time

import pytest

from floop.agents.runner import kill_leftover_agent

pytestmark = pytest.mark.integration


def gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def start_group(tmp_path, script_name: str):
    """A process group like an agent's: a leader running a script plus a forked child."""
    pidfile = tmp_path / f"{script_name}.child"
    script = tmp_path / script_name
    script.write_text(f"#!/bin/sh\nsleep 30 &\necho $! > {pidfile}\nwait\n")
    script.chmod(0o755)
    leader = subprocess.Popen([str(script)], start_new_session=True)
    while not (pidfile.exists() and pidfile.read_text().strip()):
        time.sleep(0.05)
    return leader, int(pidfile.read_text())


def test_kills_a_leftover_claude_group(tmp_path):
    started_at = time.time() - 1
    leader, child = start_group(tmp_path, "claude-agent.sh")
    assert kill_leftover_agent(leader.pid, started_at)
    leader.wait(timeout=5)
    time.sleep(0.2)
    assert gone(child)


def test_leaves_other_processes_alone(tmp_path):
    started_at = time.time() - 1
    leader, child = start_group(tmp_path, "something-else.sh")
    try:
        assert not kill_leftover_agent(leader.pid, started_at)
        assert leader.poll() is None and not gone(child)
    finally:
        os.killpg(leader.pid, signal.SIGKILL)
        leader.wait()


def test_a_claude_started_long_after_the_call_is_left_alone(tmp_path):
    started_at = time.time() - 120
    leader, child = start_group(tmp_path, "claude-later.sh")
    try:
        assert not kill_leftover_agent(leader.pid, started_at)
        assert leader.poll() is None and not gone(child)
    finally:
        os.killpg(leader.pid, signal.SIGKILL)
        leader.wait()


def test_dead_pid_is_ignored(tmp_path):
    done = subprocess.run(["true"])
    assert done.returncode == 0
    assert not kill_leftover_agent(999_999, time.time())


def test_claude_process_older_than_the_call_is_left_alone(tmp_path):
    # The pid was reused: this process started before the call it is supposed to be.
    leader, child = start_group(tmp_path, "claude-agent.sh")
    try:
        assert not kill_leftover_agent(leader.pid, time.time() + 60)
        assert leader.poll() is None and not gone(child)
    finally:
        os.killpg(leader.pid, signal.SIGKILL)
        leader.wait()


def test_survivors_are_killed_when_claude_itself_is_gone(tmp_path):
    started_at = time.time() - 1
    leader, child = start_group(tmp_path, "claude-agent.sh")
    os.kill(leader.pid, signal.SIGKILL)
    leader.wait()
    assert not gone(child)
    assert kill_leftover_agent(leader.pid, started_at)
    time.sleep(0.2)
    assert gone(child)
