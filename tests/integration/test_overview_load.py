# ABOUTME: Integration tests for overview.load_rows on a real factory.db: each run's row from its
# ABOUTME: own steps and calls, grouped steps and calls, and the track from the real flow's graph.
import shutil
import time
from pathlib import Path

import pytest

from floop import db
from floop.overview import load_rows
from floop.tui.flow_graphs import FlowGraphs

from ..conftest import REPO

pytestmark = pytest.mark.integration


def make_run(
    run_id: str, created_at: float, alias: str | None = None, flow_dir: Path = Path("/flows/toy")
) -> db.RunRow:
    return db.RunRow(
        id=run_id,
        flow="toy",
        flow_dir=flow_dir,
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


def test_the_track_follows_the_real_flow_graph_or_the_steps_when_the_flow_is_gone(tmp_path):
    conn = db.open_db(tmp_path / "factory.db")
    db.create_run(conn, make_run("real", 1.0, flow_dir=REPO / "flows" / "toy"))
    db.create_run(conn, make_run("gone", 2.0, flow_dir=tmp_path / "gone"))
    for run_id in ("real", "gone"):
        seq = db.step_started(conn, run_id, "start", task_id=f"{run_id}-1")
        db.step_ended(conn, run_id, seq, "done")
        db.step_started(conn, run_id, "step", task_id=f"{run_id}-2")

    graphs = FlowGraphs()
    rows, _, _ = load_rows(conn, time.time(), lambda run: "running", graphs)

    marks = {r.run_id: r.marks for r in rows}
    assert marks == {"real": ("✓", "▶", "·"), "gone": ("✓", "▶")}


def test_a_flow_graph_is_loaded_once_and_a_failure_is_remembered(tmp_path):
    graphs = FlowGraphs()
    real = make_run("real", 1.0, flow_dir=REPO / "flows" / "toy")
    gone = make_run("gone", 1.0, flow_dir=tmp_path / "gone")

    first = graphs(real)
    assert first is not None and "human_check" in first[0]
    assert graphs(make_run("other", 2.0, flow_dir=REPO / "flows" / "toy")) is first
    assert graphs(gone) is None
    shutil.copytree(REPO / "flows" / "toy", tmp_path / "gone")
    assert graphs(gone) is None  # not loaded again
    assert graphs.loaded == {
        ("toy", REPO / "flows" / "toy"): first,
        ("toy", tmp_path / "gone"): None,
    }
