# ABOUTME: Unit tests for the displayed run status: a "running" run whose process is gone or
# ABOUTME: whose heartbeat is stale is shown as "dead"; other statuses never change.
import os
import subprocess

import pytest

from flow_factory.run_status import display_status, pid_alive

pytestmark = pytest.mark.unit


def test_running_alive_fresh_is_running():
    assert display_status("running", pid_alive=True, heartbeat_age_s=1.0) == "running"


def test_running_with_dead_pid_is_dead():
    assert display_status("running", pid_alive=False, heartbeat_age_s=1.0) == "dead"


def test_running_with_stale_heartbeat_is_dead():
    assert display_status("running", pid_alive=True, heartbeat_age_s=31.0) == "dead"


def test_running_without_heartbeat_is_dead():
    assert display_status("running", pid_alive=True, heartbeat_age_s=None) == "dead"


@pytest.mark.parametrize("status", ["waiting", "done", "failed"])
def test_other_statuses_unchanged(status):
    assert display_status(status, pid_alive=False, heartbeat_age_s=None) == status


def test_pid_alive_for_self():
    assert pid_alive(os.getpid())


def test_pid_alive_false_for_finished_process():
    proc = subprocess.Popen(["true"])
    proc.wait()
    assert not pid_alive(proc.pid)
