# ABOUTME: Unit tests for the `show` steps table: gate rows merged with their re-run, one duration
# ABOUTME: format for every row, and column alignment. Pure functions, no database.
import pytest

from floop.db import StepRow
from floop.step_rows import executions, format_duration, format_step_rows, merge_gates

pytestmark = pytest.mark.unit


def step(seq, node, start, end, status, task_id=None):
    return StepRow("r", seq, node, start, end, status, task_id)


def test_answered_gate_merges_with_its_rerun():
    rows = merge_gates(
        [
            step(1, "render", 0, 1, "done"),
            step(2, "human_check", 1, 1.1, "waiting"),
            step(3, "human_check", 373.1, 373.2, "done"),
            step(4, "finish", 373.2, 378, "done"),
        ],
        now=1000,
    )
    assert [(r.seq, r.node, r.duration, r.status) for r in rows] == [
        (1, "render", "1.0s", "done"),
        (2, "human_check", "6m12s", "human: answered"),
        (4, "finish", "4.8s", "done"),
    ]


def test_pending_gate_shows_time_so_far():
    rows = merge_gates([step(5, "human_check", 10, 10.5, "waiting")], now=10.5 + 3 * 60 + 5)
    assert [(r.seq, r.duration, r.status) for r in rows] == [(5, "3m05s", "human: waiting")]


def test_gate_answered_twice_gives_two_rows():
    rows = merge_gates(
        [
            step(1, "g", 0, 0, "waiting"),
            step(2, "g", 60, 61, "done"),
            step(3, "x", 61, 62, "done"),
            step(4, "g", 62, 62, "waiting"),
            step(5, "g", 182, 183, "done"),
        ],
        now=500,
    )
    assert [(r.seq, r.duration, r.status) for r in rows] == [
        (1, "1m00s", "human: answered"),
        (3, "1.0s", "done"),
        (4, "2m00s", "human: answered"),
    ]


@pytest.mark.parametrize("status", ["failed", "killed"])
def test_rerun_that_did_not_finish_keeps_its_status(status):
    rows = merge_gates(
        [step(1, "g", 0, 0, "waiting"), step(2, "g", 45, 46, status)],
        now=100,
    )
    assert [(r.seq, r.duration, r.status) for r in rows] == [(1, "45.0s", f"human: {status}")]


def test_non_gate_rows_are_unchanged():
    rows = merge_gates([step(1, "a", 0, 129, "done"), step(2, "a", 129, None, "running")], now=200)
    assert [(r.seq, r.duration, r.status) for r in rows] == [
        (1, "2m09s", "done"),
        (2, "", "running"),
    ]


@pytest.mark.parametrize(
    "seconds, text",
    [
        (0, "0.0s"),
        (6.62, "6.6s"),
        (45, "45.0s"),
        (59.96, "1m00s"),  # never "60.0s"
        (150, "2m30s"),
        (372, "6m12s"),
        (3840, "1h04m"),
        (2 * 86400 + 3 * 3600, "2d03h"),
    ],
)
def test_one_duration_format_for_every_row(seconds, text):
    assert format_duration(seconds) == text


def test_columns_line_up_on_every_row():
    rows = merge_gates(
        [
            step(1, "render", 0, 1, "done"),
            step(2, "human_check", 1, 1, "waiting"),
            step(3, "human_check", 4000, 4001, "done"),
            step(14, "implement", 4001, 4130, "done"),
            step(15, "human_check", 4130, 4130, "waiting"),
        ],
        now=4400,
    )
    assert format_step_rows(rows) == [
        "    1  render                   1.0s  done",
        "    2  human_check             1h06m  human: answered",
        "   14  implement               2m09s  done",
        "   15  human_check             4m30s  human: waiting",
    ]


def test_lines_end_with_the_keys_the_execution_wrote():
    rows = merge_gates(
        [
            step(1, "start", 0, 1, "done", "t1"),
            step(2, "step", 1, 2, "done", "t2"),
            step(3, "human_check", 2, 2, "waiting", "t3"),
            step(4, "human_check", 50, 51, "done", "t3"),
            step(5, "noop", 51, 52, "done", "t5"),
            step(6, "old", 52, 53, "done"),
        ],
        now=100,
    )
    writes = {
        "t1": {"round": 0, "artifacts": []},
        "t2": {"round": 1},
        "t3": {"decision": "approve", "note": ""},
    }
    assert format_step_rows(rows, writes) == [
        "    1  start                    1.0s  done  wrote: round, artifacts",
        "    2  step                     1.0s  done  wrote: round",
        "    3  human_check             48.0s  human: answered  wrote: decision, note",
        "    5  noop                     1.0s  done",
        "    6  old                      1.0s  done",
    ]


def test_executions_group_rows_by_task_id_in_order():
    steps = [
        step(1, "a", 0, 1, "waiting", "t1"),
        step(2, "b", 1, 2, "done", "t2"),
        step(3, "a", 2, 3, "done", "t1"),
        step(4, "a", 3, 4, "failed", "t3"),
    ]
    found = executions("a", steps)
    assert list(found) == ["t1", "t3"]
    assert [s.seq for s in found["t1"]] == [1, 3]


def test_executions_give_a_row_without_a_task_id_its_own_seq_id():
    steps = [
        step(3, "a", 2, 3, "done"),
        step(1, "a", 0, 1, "done", "t1"),
        step(2, "b", 1, 2, "done"),
    ]
    assert list(executions("a", steps)) == ["t1", "seq:3"]


def test_executions_of_an_unknown_node_are_empty():
    assert executions("x", [step(1, "a", 0, 1, "done", "t1")]) == {}
