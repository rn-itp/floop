# ABOUTME: Integration test for overview.load_rows on a real factory.db: every run becomes a row
# ABOUTME: built from its own steps and calls, and the steps and calls come back grouped by run.
import time
from pathlib import Path

import pytest

from floop import db
from floop.overview import load_rows

pytestmark = pytest.mark.integration


def make_run(run_id: str, created_at: float, alias: str | None = None) -> db.RunRow:
    return db.RunRow(
        id=run_id,
        flow="toy",
        flow_dir=Path("/flows/toy"),
        flow_hash="abc",
        args_json="{}",
        status="running",
        pid=None,
        heartbeat_at=None,
        created_at=created_at,
        updated_at=created_at,
        error=None,
        alias=alias,
    )


def test_load_rows_builds_each_run_from_its_own_steps_and_calls(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("old", 1.0, alias="first"))
    db.create_run(conn, make_run("new", 2.0))
    db.create_run(conn, make_run("empty", 0.5))

    for task in ("t1", "t2"):
        seq = db.step_started(conn, "old", "implement", task_id=task)
        db.step_ended(conn, "old", seq, "done")
    for cost in (0.5, 0.25):
        seq = db.call_started(conn, "old", "implement", None, "worker", "s", False)
        db.call_ended(conn, "old", seq, "done", 0, None, cost, 1, None, None)
    db.step_started(conn, "new", "review", task_id="t3")
    db.call_started(conn, "new", "review", None, "reviewer", "s", False)

    statuses = {"old": "done", "new": "running", "empty": "waiting"}
    now = time.time()
    rows, steps_by_run, calls_by_run = load_rows(conn, now, lambda run: statuses[run.id])

    assert [r.run_id for r in rows] == ["new", "old", "empty"]
    new, old, empty = rows
    assert (old.alias, old.status, old.node, old.rounds, old.cost) == (
        "first",
        "done",
        "implement",
        2,
        pytest.approx(0.75),
    )
    assert new.status == "running"
    assert new.node.startswith("review 0m")
    assert (new.rounds, new.cost) == (1, None)
    assert (empty.node, empty.rounds, empty.time_s, empty.cost) == ("", None, 0.0, None)
    assert [s.seq for s in steps_by_run["old"]] == [1, 2]
    assert [c.seq for c in calls_by_run["old"]] == [1, 2]
    assert [s.node for s in steps_by_run["new"]] == ["review"]
    assert "empty" not in steps_by_run and "empty" not in calls_by_run
