# ABOUTME: E2E tests (no LLM) for `status` showing each run's last node (never the agent activity),
# ABOUTME: and `show` printing the activity only for a running or dead run's unfinished call.
import time
from pathlib import Path

import pytest

from floop import db

pytestmark = pytest.mark.e2e


def add_run(conn, run_id: str, status: str) -> None:
    now = time.time()
    db.create_run(
        conn,
        db.RunRow(run_id, "toy", Path("/f"), "h", "{}", status, None, None, now, now, None),
    )


def add_call(conn, run_id: str, node: str, label: str, finished: bool) -> None:
    seq = db.call_started(conn, run_id, node, 1, "role", "s", resumed=False)
    db.call_activity(conn, run_id, seq, time.time(), label)
    if finished:
        db.call_ended(conn, run_id, seq, "done", 0, None, 0.0, 1, [], None)


def add_step(conn, run_id: str, node: str, finished: bool) -> None:
    seq = db.step_started(conn, run_id, node)
    if finished:
        db.step_ended(conn, run_id, seq, "done")


def rows(ff) -> dict[str, str]:
    lines = ff("status").stdout.splitlines()[1:]
    return {line.split()[1]: line for line in lines if line and not line.startswith("──")}


def test_status_shows_the_last_node_and_show_the_activity_of_dead_runs(ff, ff_home):
    conn = db.open_db(ff_home / "factory.db")
    add_run(conn, "dead-1", "running")  # no pid: shows as dead
    add_step(conn, "dead-1", "implement", finished=False)
    add_call(conn, "dead-1", "implement", "Bash: mvn test", finished=False)
    add_run(conn, "waiting-1", "waiting")
    add_step(conn, "waiting-1", "human_check", finished=True)
    add_call(conn, "waiting-1", "ask", "Bash: stale", finished=False)
    add_run(conn, "failed-1", "failed")
    add_step(conn, "failed-1", "verify", finished=True)
    add_call(conn, "failed-1", "ask", "Bash: stale", finished=False)
    add_run(conn, "done-1", "done")
    add_step(conn, "done-1", "finish", finished=True)
    add_call(conn, "done-1", "ask", "finished", finished=True)

    shown = rows(ff)
    assert shown["dead-1"].endswith(" dead " + shown["dead-1"].split(" dead ")[1])
    assert shown["dead-1"].rstrip().endswith("implement")
    assert shown["waiting-1"].rstrip().endswith("human_check")
    assert shown["failed-1"].rstrip().endswith("verify")
    assert shown["done-1"].rstrip().endswith("finish")
    for line in shown.values():
        assert "Bash:" not in line and "ago:" not in line
    assert "activity" in ff("show", "dead-1").stdout
    assert "Bash: mvn test" in ff("show", "dead-1").stdout
    for run_id in ("failed-1", "done-1"):
        assert "activity" not in ff("show", run_id).stdout


def test_show_marks_compactions(ff, ff_home):
    conn = db.open_db(ff_home / "factory.db")
    add_run(conn, "r-1", "failed")
    db.call_started(conn, "r-1", "pause", 1, "implementer", "s", resumed=True, kind="compact")
    assert "implementer [compact]" in ff("show", "r-1").stdout


def test_show_of_a_waiting_run_prints_no_activity(ff):
    run_id = ff("run", "toy").stdout.split()[1]
    assert "activity" not in ff("show", run_id).stdout
