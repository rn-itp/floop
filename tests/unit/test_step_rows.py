# ABOUTME: Unit tests for the `show` steps table: gate rows merged with their re-run, one duration
# ABOUTME: format for every row, and column alignment. Pure functions, no database.
import pytest

from flow_factory.db import StepRow
from flow_factory.step_rows import format_duration, format_step_rows, merge_gates

pytestmark = pytest.mark.unit


def step(seq, node, start, end, status):
    return StepRow("r", seq, node, start, end, status)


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
