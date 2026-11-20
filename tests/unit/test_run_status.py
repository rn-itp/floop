# ABOUTME: Unit tests for the displayed run status: a "running" run whose process is gone or
# ABOUTME: whose heartbeat is stale is shown as "dead"; other statuses never change.
import os
import subprocess

import pytest

from floop.db import RunRow
from floop.run_status import (
    StatusRow,
    activity_text,
    display_status,
    format_status_table,
    parse_etime,
    pid_alive,
    run_display_status,
)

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


def _row(run_id, status, updated_at, node="", alias=None):
    return StatusRow(run_id, "toy", status, updated_at, f"T{int(updated_at)}", node, alias)


def test_status_table_without_rows_is_only_the_header():
    out = format_status_table([])
    assert out.startswith("ALIAS RUN") and "\n" not in out


def test_status_table_groups_in_order_and_omits_empty():
    rows = [
        _row("d", "done", 1),
        _row("r", "running", 2),
        _row("w", "waiting", 3),
        _row("f", "failed", 4),
    ]
    out = format_status_table(rows)
    marks = [out.index(f"── {g} (1)") for g in ("waiting", "running", "failed / dead", "done")]
    assert marks == sorted(marks)
    assert "(1)" in format_status_table([_row("w", "waiting", 1)])
    assert "running" not in format_status_table([_row("w", "waiting", 1)])


def test_status_table_newest_first_and_failed_dead_share_group():
    rows = [_row("old", "failed", 1), _row("new", "dead", 5), _row("mid", "failed", 3)]
    out = format_status_table(rows)
    assert "── failed / dead (3)" in out
    assert out.index("new ") < out.index("mid ") < out.index("old ")


def test_status_table_separator_width_and_blank_line():
    out = format_status_table([_row("w", "waiting", 1), _row("d", "done", 2)])
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("──"):
            assert len(line) == len(lines[0])
            assert lines[i - 1] == ""
    assert lines[1] == ""


def test_status_table_widens_run_column_for_long_ids():
    long_id = "x" * 60
    out = format_status_table([_row(long_id, "done", 1), _row("short", "done", 2)])
    lines = out.splitlines()
    assert lines[0].index("FLOW") == 67
    assert lines[-1].index("toy") == 67
    assert len(lines[2]) == len(lines[0])


def test_status_table_shows_unknown_statuses_last_under_other():
    rows = [_row("p", "paused", 2), _row("d", "done", 1)]
    out = format_status_table(rows)
    assert "── other (1)" in out
    assert out.index("── done (1)") < out.index("── other (1)") < out.index("p ")


def test_status_table_has_an_alias_column_before_run():
    out = format_status_table([_row("run-1", "done", 1, alias="ff-11")])
    header, _, _, line = out.splitlines()
    assert header.index("ALIAS") == 0 and header.index("ALIAS") < header.index("RUN")
    assert line.startswith("ff-11 run-1 ")
    assert line.index("run-1") == header.index("RUN")


def test_status_table_shows_a_dash_without_an_alias():
    out = format_status_table(
        [_row("old-run", "done", 1), _row("new-run", "done", 2, alias="mine")]
    )
    lines = out.splitlines()
    assert lines[-1].startswith("-     old-run ")
    assert lines[-2].startswith("mine  new-run ")


def test_status_table_widens_alias_column_for_long_aliases():
    alias = "a" * 40
    out = format_status_table([_row("r", "done", 1, alias=alias), _row("s", "done", 2)])
    lines = out.splitlines()
    assert lines[0].index("RUN") == 41
    assert lines[-1].index("r ") == 41


def _run(status: str, pid: int | None, heartbeat_at: float | None) -> RunRow:
    return RunRow("r", "toy", "/f", "h", "{}", status, pid, heartbeat_at, 0.0, 0.0, None)


def test_run_display_status_checks_the_pid_and_the_heartbeat():
    now = 1000.0
    assert run_display_status(_run("running", os.getpid(), now - 1), now) == "running"
    assert run_display_status(_run("running", os.getpid(), now - 60), now) == "dead"
    assert run_display_status(_run("running", None, now - 1), now) == "dead"
    assert run_display_status(_run("waiting", None, None), now) == "waiting"


def test_status_table_has_an_asleep_group_before_done():
    out = format_status_table([_row("d", "done", 1), _row("z", "asleep", 2)])
    assert out.index("── asleep (1)") < out.index("── done (1)")
    assert "── other" not in out


def test_status_table_header_ends_in_node():
    assert format_status_table([]).endswith("UPDATED              NODE")


def test_status_table_row_shows_its_node_after_updated():
    out = format_status_table([_row("r", "running", 1, node="implement 1m12")])
    assert out.splitlines()[-1].endswith("T1                   implement 1m12")


def test_status_table_row_without_a_node_has_no_trailing_spaces():
    out = format_status_table([_row("r", "done", 1)])
    assert out.splitlines()[-1] == out.splitlines()[-1].rstrip()
    assert out.splitlines()[-1].endswith("T1")
