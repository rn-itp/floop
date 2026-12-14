# ABOUTME: Unit tests for the overview screen's data and rules: building a row from a run's steps
# ABOUTME: and calls, the needs-attention list, filtering, sorting, counts, summary and formats.
import time
from pathlib import Path

import pytest

from floop.db import CallRow, RunRow, StepRow
from floop.overview import (
    STATUS_ORDER,
    OverviewRow,
    Summary,
    ago,
    build_row,
    cost_text,
    created_text,
    filter_rows,
    needs_attention,
    node_text,
    resume_key,
    short_duration,
    sleep_key,
    sort_rows,
    status_text,
    summarise,
    title_counts,
    title_parts,
    title_text,
)
from floop.run_graph import GraphEdge

pytestmark = pytest.mark.unit

NOW = 10_000.0


def run(run_id="r1", alias=None, created_at=1000.0, updated_at=2000.0, flow="toy") -> RunRow:
    return RunRow(
        id=run_id,
        flow=flow,
        flow_dir=Path("/flows/toy"),
        flow_hash="h",
        args_json="{}",
        status="running",
        pid=None,
        heartbeat_at=None,
        created_at=created_at,
        updated_at=updated_at,
        error=None,
        alias=alias,
    )


def step(seq, node, started, ended, status="done", task_id=None, run_id="r1") -> StepRow:
    return StepRow(run_id, seq, node, started, ended, status, task_id)


def call(seq, started, ended, cost=None, run_id="r1") -> CallRow:
    return CallRow(
        run_id=run_id,
        seq=seq,
        node="n",
        round=None,
        role="r",
        session_id="s",
        resumed=False,
        pid=None,
        started_at=started,
        ended_at=ended,
        status="done",
        exit_code=0,
        cost_usd=cost,
        num_turns=None,
        permission_denials=None,
        error=None,
        last_event_at=None,
        last_event=None,
        kind="call",
        context_tokens=None,
    )


def row(
    run_id="r1",
    alias=None,
    flow="toy",
    status="done",
    node="",
    created_at=1000.0,
    updated_at=2000.0,
    rounds=None,
    time_s=0.0,
    cost=None,
) -> OverviewRow:
    return OverviewRow(
        run_id, alias, flow, status, node, created_at, updated_at, rounds, time_s, cost
    )


# build_row


def test_build_row_without_steps_or_calls():
    r = build_row(run(alias="fix-it"), "waiting", [], [], NOW)
    assert r == OverviewRow(
        "r1", "fix-it", "toy", "waiting", "", 1000.0, 2000.0, None, 0.0, None, ("●",)
    )


def test_node_text_without_steps_is_empty():
    assert node_text([], "waiting", NOW) == ""


def test_node_text_of_a_done_last_step_is_its_node():
    assert node_text([step(1, "start", 0.0, 10.0)], "running", NOW) == "start"


def test_node_text_of_a_running_run_with_an_open_step_has_the_time():
    steps = [step(1, "implement", NOW - 72, None, "running")]
    assert node_text(steps, "running", NOW) == "implement 1m12"


@pytest.mark.parametrize("status", ["dead", "failed"])
def test_node_text_of_a_stopped_run_with_an_open_step_has_no_time(status):
    assert node_text([step(1, "implement", NOW - 72, None, "running")], status, NOW) == "implement"


def test_node_is_last_step_node():
    steps = [step(1, "start", 0.0, 10.0), step(2, "review", 10.0, 20.0)]
    assert build_row(run(), "done", steps, [], NOW).node == "review"


def test_running_open_step_shows_time_since_it_started():
    steps = [step(1, "start", 0.0, 10.0), step(2, "implement", NOW - 72, None, "running")]
    assert build_row(run(), "running", steps, [], NOW).node == "implement 1m12"


def test_open_step_of_a_dead_run_shows_no_duration():
    steps = [step(1, "implement", NOW - 72, None, "running")]
    assert build_row(run(), "dead", steps, [], NOW).node == "implement"


def test_rounds_counts_distinct_task_ids_of_the_busiest_node():
    steps = [
        step(1, "start", 0, 1, task_id="a"),
        step(2, "implement", 1, 2, task_id="b"),
        step(3, "review", 2, 3, task_id="c"),
        step(4, "implement", 3, 4, "failed", task_id="d"),
        step(5, "implement", 4, 5, task_id="d"),  # rerun of the failed attempt
        step(6, "review", 5, 6, task_id="e"),
    ]
    assert build_row(run(), "done", steps, [], NOW).rounds == 2


def test_rounds_counts_rows_without_task_id_one_each():
    steps = [step(1, "implement", 0, 1), step(2, "implement", 1, 2), step(3, "implement", 2, 3)]
    assert build_row(run(), "done", steps, [], NOW).rounds == 3


def test_time_skips_waiting_rows_and_counts_open_step_while_running():
    steps = [
        step(1, "start", 0.0, 10.0),
        step(2, "approve", 10.0, 11.0, "waiting"),
        step(3, "approve", 500.0, 502.0),
        step(4, "implement", NOW - 30, None, "running"),
    ]
    assert build_row(run(), "running", steps, [], NOW).time_s == pytest.approx(42.0)


def test_time_counts_open_step_zero_when_not_running():
    steps = [step(1, "start", 0.0, 10.0), step(2, "implement", NOW - 30, None, "running")]
    assert build_row(run(), "dead", steps, [], NOW).time_s == pytest.approx(10.0)


def test_cost_sums_known_costs():
    calls = [call(1, 0, 1, 0.5), call(2, 1, 2, None), call(3, 2, 3, 1.25)]
    assert build_row(run(), "done", [], calls, NOW).cost == pytest.approx(1.75)


def test_cost_is_none_when_no_call_has_one():
    assert build_row(run(), "done", [], [call(1, 0, 1, None)], NOW).cost is None


def test_track_marks_come_from_the_given_graph():
    graph = (
        ["__start__", "start", "implement", "review", "__end__"],
        [
            GraphEdge("__start__", "start", False),
            GraphEdge("start", "implement", False),
            GraphEdge("implement", "review", False),
            GraphEdge("review", "__end__", False),
        ],
    )
    steps = [step(1, "start", 0.0, 1.0), step(2, "implement", NOW - 5, None, "running")]
    assert build_row(run(), "running", steps, [], NOW, graph).marks == ("✓", "▶", "·")


def test_track_marks_without_a_graph_are_the_nodes_the_run_went_through():
    steps = [step(1, "start", 0.0, 1.0), step(2, "implement", 1.0, 2.0, "failed")]
    assert build_row(run(), "failed", steps, [], NOW).marks == ("✓", "✗")


# needs_attention, filter_rows, sort_rows, title_counts


def test_needs_attention_orders_by_status_then_oldest_update():
    rows = [
        row("done1", status="done"),
        row("dead1", status="dead", updated_at=1.0),
        row("run2", status="running", updated_at=20.0),
        row("run1", status="running", updated_at=10.0),
        row("sleep", status="asleep", updated_at=0.0),
        row("wait", status="waiting", updated_at=99.0),
        row("fail", status="failed", updated_at=50.0),
        row("odd", status="weird"),
    ]
    assert [r.run_id for r in needs_attention(rows)] == [
        "wait",
        "run1",
        "run2",
        "fail",
        "dead1",
        "sleep",
    ]


def test_filter_by_flow_and_exact_status():
    rows = [
        row("a", flow="toy", status="failed"),
        row("b", flow="toy", status="dead"),
        row("c", flow="ir", status="failed"),
    ]
    assert [r.run_id for r in filter_rows(rows, "toy", None, None, "", NOW)] == ["a", "b"]
    assert [r.run_id for r in filter_rows(rows, None, "failed", None, "", NOW)] == ["a", "c"]
    assert [r.run_id for r in filter_rows(rows, None, None, None, "", NOW)] == ["a", "b", "c"]


def test_filter_by_age_of_last_update():
    rows = [row("old", updated_at=NOW - 7200), row("new", updated_at=NOW - 60)]
    assert [r.run_id for r in filter_rows(rows, None, None, 3600, "", NOW)] == ["new"]


def test_search_is_case_insensitive_over_alias_id_flow_and_node():
    rows = [
        row("run-1", alias="Fix-Login"),
        row("run-2", flow="implement-review"),
        row("run-3", node="Approve 1m02"),
        row("abc-4"),
    ]
    found = lambda q: [r.run_id for r in filter_rows(rows, None, None, None, q, NOW)]  # noqa: E731
    assert found("login") == ["run-1"]
    assert found("REVIEW") == ["run-2"]
    assert found("approve") == ["run-3"]
    assert found("ABC") == ["abc-4"]
    assert found("") == ["run-1", "run-2", "run-3", "abc-4"]


def test_sort_by_each_key():
    a = row("a", alias="zed", flow="toy", status="done", created_at=3, updated_at=1, cost=2.0)
    b = row("b", alias=None, flow="ir", status="waiting", created_at=1, updated_at=3, time_s=9)
    c = row("c", alias="mid", flow="mm", status="failed", created_at=2, updated_at=2, cost=1.0)
    rows = [a, b, c]
    ids = lambda key, desc=False: [r.run_id for r in sort_rows(rows, key, desc)]  # noqa: E731
    assert ids("updated") == ["a", "c", "b"]
    assert ids("updated", True) == ["b", "c", "a"]
    assert ids("created") == ["b", "c", "a"]
    assert ids("alias") == ["b", "c", "a"]  # b has no alias: its id "b" sorts before "mid"
    assert ids("flow") == ["b", "c", "a"]
    assert ids("status") == ["b", "c", "a"]  # waiting, failed, done
    assert ids("cost") == ["b", "c", "a"]  # no cost sorts first
    assert ids("time") == ["a", "c", "b"]


def test_title_counts_puts_dead_with_failed():
    rows = [
        row(status="waiting"),
        row(status="waiting"),
        row(status="running"),
        row(status="failed"),
        row(status="dead"),
        row(status="asleep"),
        row(status="done"),
    ]
    assert title_counts(rows) == {"waiting": 2, "running": 1, "failed": 2, "asleep": 1}


def test_title_text_is_one_line_with_the_status_marks():
    rows = [row(status="waiting"), row(status="dead"), row(status="failed")]
    assert title_text(rows) == "● 1 waiting   ▶ 0 running   ✗ 2 failed"


def test_title_text_adds_asleep_only_when_there_is_one():
    assert (
        title_text([row(status="asleep")]) == "● 0 waiting   ▶ 0 running   ✗ 0 failed   z 1 asleep"
    )


def test_title_parts_name_the_status_of_each_part():
    parts = title_parts([row(status="running")])
    assert parts == [
        ("waiting", "● 0 waiting"),
        ("running", "▶ 1 running"),
        ("failed", "✗ 0 failed"),
    ]


def test_status_order_is_needs_attention_then_done():
    assert STATUS_ORDER == ("waiting", "running", "failed", "dead", "asleep", "done")


# summarise


def test_summarise_runs_created_since():
    rows = [
        row("old", status="done", created_at=10.0, rounds=9),
        row("a", alias="first", status="done", created_at=100.0, rounds=2, cost=1.5),
        row("b", status="failed", created_at=200.0, rounds=3, cost=0.25),
        row("c", status="dead", created_at=300.0, rounds=1),
        row("d", status="waiting", created_at=400.0, rounds=None),
    ]
    steps_by_run = {
        "old": [step(1, "slow", 0, 5000, run_id="old")],
        "a": [
            step(1, "implement", 0, 10, run_id="a"),
            step(2, "approve", 10, 11, "waiting", run_id="a"),
            step(3, "approve", 50, 51, run_id="a"),
            step(4, "implement", 60, 90, run_id="a"),
        ],
        "b": [step(1, "review", 0, 15, run_id="b"), step(2, "review", 15, None, run_id="b")],
        "d": [step(1, "approve", 0, 1, "waiting", run_id="d")],
    }
    calls_by_run = {
        "old": [call(1, 0, 1000, run_id="old")],
        "a": [call(1, 0, 10, run_id="a"), call(2, 60, 90, run_id="a")],
        "c": [call(1, NOW - 5, None, run_id="c")],
    }
    s = summarise(rows, steps_by_run, calls_by_run, since=100.0, now=NOW)
    assert s == Summary(
        runs=4,
        done=1,
        failed=2,
        waiting=1,
        agent_time_s=pytest.approx(45.0),
        cost=pytest.approx(1.75),
        gates_answered=1,
        slowest_node=("implement", pytest.approx(20.0)),
        most_rounds=("b", 3),
    )


def test_summarise_with_no_runs():
    assert summarise([], {}, {}, since=0.0, now=NOW) == Summary(
        runs=0,
        done=0,
        failed=0,
        waiting=0,
        agent_time_s=0.0,
        cost=None,
        gates_answered=0,
        slowest_node=None,
        most_rounds=None,
    )


def test_most_rounds_names_the_alias_when_there_is_one():
    rows = [row("a", alias="nice", rounds=4), row("b", rounds=1)]
    assert summarise(rows, {}, {}, since=0.0, now=NOW).most_rounds == ("nice", 4)


# formatting


@pytest.mark.parametrize(
    "seconds, text",
    [(0, "0m00"), (48, "0m48"), (543, "9m03"), (6720, "1h52"), (183_600, "2d03")],
)
def test_short_duration(seconds, text):
    assert short_duration(seconds) == text


@pytest.mark.parametrize(
    "seconds, text",
    [(0, "now"), (59, "now"), (60, "1m ago"), (720, "12m ago"), (7200, "2h ago"),
     (3 * 86400, "3d ago")],
)  # fmt: skip
def test_ago(seconds, text):
    assert ago(seconds) == text


def test_created_text_is_local_month_day_hour_minute():
    ts = time.mktime((2026, 11, 17, 13, 9, 30, 0, 0, -1))
    assert created_text(ts) == "11-17 13:09"


def test_cost_text():
    assert cost_text(1.844) == "1.84"
    assert cost_text(None) == "-"


@pytest.mark.parametrize(
    "status, text",
    [
        ("waiting", "● waiting"),
        ("running", "▶ running"),
        ("failed", "✗ failed"),
        ("dead", "✗ dead"),
        ("done", "✓ done"),
        ("asleep", "z asleep"),
        ("cancelled", "cancelled"),
    ],
)
def test_status_text(status, text):
    assert status_text(status) == text


def test_z_sleeps_only_a_running_run():
    assert sleep_key("running") == "z sleep"
    others = ("waiting", "asleep", "done", "failed", "dead")
    assert [sleep_key(s) for s in others] == [None] * len(others)


def test_r_resumes_a_failed_or_dead_run_and_wakes_an_asleep_one():
    assert resume_key("failed") == resume_key("dead") == "r resume"
    assert resume_key("asleep") == "r wake"
    assert [resume_key(s) for s in ("waiting", "running", "done")] == [None, None, None]
