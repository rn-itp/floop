# ABOUTME: Unit tests for node_state's pure parts: the task id in a checkpoint namespace, which
# ABOUTME: channels count as state keys, and a node's rounds from its step rows.
import pytest

from floop.db import StepRow
from floop.node_state import node_rounds, state_writes, task_id_from_namespace

pytestmark = pytest.mark.unit


def step(seq, node, task_id, status="done"):
    return StepRow("r", seq, node, float(seq), float(seq) + 0.5, status, task_id)


@pytest.mark.parametrize(
    ("namespace", "task_id"),
    [
        ("step:abc-123", "abc-123"),
        ("outer:aaa|inner:bbb", "bbb"),
        ("outer:aaa|inner", None),
        ("plain", None),
        ("", None),
        (None, None),
    ],
)
def test_task_id_from_namespace(namespace, task_id):
    assert task_id_from_namespace(namespace) == task_id


def test_only_state_keys_are_kept():
    writes = state_writes(
        [
            ("t1", "round", 1),
            ("t1", "branch:to:step", None),
            ("t1", "join:left+right:join", None),
            ("t1", "__no_writes__", []),
            ("t1", "__error__", "boom"),
            ("t1", "__interrupt__", ["x"]),
            ("t1", "__pregel_tasks", ["y"]),
            ("t2", "branch:to:step", None),
        ]
    )
    assert writes == {"t1": {"round": 1}}


def test_a_key_written_twice_keeps_the_last_value_in_write_order():
    writes = state_writes([("t", "a", 1), ("t", "b", 2), ("t", "a", 3)])
    assert writes == {"t": {"a": 3, "b": 2}}
    assert list(writes["t"]) == ["a", "b"]


def test_rerun_and_gate_rows_share_one_round():
    steps = [
        step(1, "draft", "t1", "killed"),
        step(2, "draft", "t1"),
        step(3, "gate", "t2", "waiting"),
        step(4, "gate", "t2"),
    ]
    assert node_rounds(steps) == {"draft": ["t1"], "gate": ["t2"]}


def test_interleaved_nodes_have_their_own_rounds_in_order():
    steps = [
        step(1, "draft", "t1"),
        step(2, "review", "t2"),
        step(3, "draft", "t3"),
        step(4, "review", "t4"),
    ]
    assert node_rounds(steps) == {"draft": ["t1", "t3"], "review": ["t2", "t4"]}


def test_steps_without_a_task_id_have_no_rounds():
    assert node_rounds([step(1, "draft", None)]) == {}
