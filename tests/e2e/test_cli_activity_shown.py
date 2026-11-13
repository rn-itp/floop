# ABOUTME: E2E tests (no LLM) for which runs `status` shows agent activity for: a dead run's
# ABOUTME: unfinished call yes; a waiting or done run, or a finished call, never.
import time
from pathlib import Path

import pytest

from flow_factory import db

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


def rows(ff) -> dict[str, str]:
    lines = ff("status").stdout.splitlines()[1:]
    return {line.split()[0]: line for line in lines if line and not line.startswith("──")}


def test_activity_only_for_unfinished_calls_of_running_or_dead_runs(ff, ff_home):
    conn = db.open_db(ff_home / "factory.db")
    add_run(conn, "dead-1", "running")  # no pid: shows as dead
    add_call(conn, "dead-1", "implement", "Bash: mvn test", finished=False)
    add_call(conn, "dead-1", "other", "finished", finished=True)
    add_run(conn, "waiting-1", "waiting")
    add_call(conn, "waiting-1", "ask", "Bash: stale", finished=False)
    add_run(conn, "failed-1", "failed")
    add_call(conn, "failed-1", "ask", "Bash: stale", finished=False)
    add_run(conn, "done-1", "done")
    add_call(conn, "done-1", "ask", "finished", finished=True)

    shown = rows(ff)
    assert " dead " in shown["dead-1"] and "implement r1, " in shown["dead-1"]
    assert "Bash: mvn test" in shown["dead-1"]
    assert "Bash: stale" not in shown["waiting-1"]
    assert "ago:" not in shown["done-1"]
    assert "activity" in ff("show", "dead-1").stdout
    assert "Bash: stale" not in shown["failed-1"]
    assert "activity" not in ff("show", "failed-1").stdout


def test_show_marks_compactions(ff, ff_home):
    conn = db.open_db(ff_home / "factory.db")
    add_run(conn, "r-1", "failed")
    db.call_started(conn, "r-1", "pause", 1, "implementer", "s", resumed=True, kind="compact")
    assert "implementer [compact]" in ff("show", "r-1").stdout
