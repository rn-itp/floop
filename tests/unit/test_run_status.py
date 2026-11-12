# ABOUTME: Unit tests for the displayed run status: a "running" run whose process is gone or
# ABOUTME: whose heartbeat is stale is shown as "dead"; other statuses never change.
import os
import subprocess

import pytest

from flow_factory.run_status import activity_text, display_status, parse_etime, pid_alive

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


@pytest.mark.parametrize(
    ("age", "text"),
    [(12.4, "12s"), (75, "1m"), (3 * 3600 + 5, "3h")],
)
def test_activity_text(age, text):
    assert activity_text("implement", 2, 1000.0, "Bash: mvn test", 1000.0 + age) == (
        f"implement r2, {text} ago: Bash: mvn test"
    )


def test_activity_text_without_round_or_events():
    assert activity_text("ask", None, None, None, 5.0) == "ask, no activity yet"


@pytest.mark.parametrize(
    ("etime", "seconds"),
    [("00:05", 5), ("12:34", 754), ("01:02:03", 3723), ("2-01:02:03", 2 * 86400 + 3723)],
)
def test_parse_etime(etime, seconds):
    assert parse_etime(etime) == seconds
