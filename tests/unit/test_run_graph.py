# ABOUTME: Unit tests for run_graph: the run screen's graph list (order, loop brackets, sibling
# ABOUTME: prefixes), round marks, gate detection, the cursor's start node and Mermaid highlight.
import pytest

from floop.db import StepRow
from floop.run_graph import (
    GraphEdge,
    GraphLine,
    highlight,
    is_gate,
    layout,
    reached,
    round_marks,
    start_node,
)

pytestmark = pytest.mark.unit


def edge(source, target, conditional=False, label=None):
    return GraphEdge(source, target, conditional, label)


def step(seq, node, status="done", task_id=None, ended=True):
    return StepRow("r", seq, node, float(seq), float(seq) + 0.5 if ended else None, status, task_id)


def rows(lines):
    return [(line.prefix, line.text) for line in lines]


def test_straight_line_has_no_prefixes_and_skips_start_and_end():
    nodes = ["__start__", "a", "b", "__end__"]
    edges = [edge("__start__", "a"), edge("a", "b"), edge("b", "__end__")]
    assert layout(nodes, edges) == [
        GraphLine("node", "a", "a", ""),
        GraphLine("node", "b", "b", ""),
    ]


def test_order_follows_edges_not_node_list():
    nodes = ["__start__", "c", "b", "a", "__end__"]
    edges = [edge("__start__", "a"), edge("a", "b"), edge("b", "c"), edge("c", "__end__")]
    assert [line.text for line in layout(nodes, edges)] == ["a", "b", "c"]


def test_unreached_nodes_come_last_in_node_order():
    nodes = ["__start__", "x", "a", "y", "__end__"]
    edges = [edge("__start__", "a"), edge("a", "__end__")]
    assert [line.text for line in layout(nodes, edges)] == ["a", "x", "y"]


def test_node_after_a_join_comes_after_both_branches():
    # a -> b -> c -> d and a -> d: d waits for c even though a reaches it first.
    nodes = ["__start__", "a", "b", "c", "d", "__end__"]
    edges = [
        edge("__start__", "a"),
        edge("a", "d", conditional=True),
        edge("a", "b", conditional=True),
        edge("b", "c"),
        edge("c", "d"),
    ]
    assert [line.text for line in layout(nodes, edges)] == ["a", "b", "c", "d"]


def test_loop_brackets_target_to_source_and_adds_loop_line():
    nodes = ["__start__", "a", "b", "c", "d", "__end__"]
    edges = [
        edge("__start__", "a"),
        edge("a", "b"),
        edge("b", "c"),
        edge("c", "b", conditional=True),
        edge("c", "d", conditional=True),
    ]
    assert rows(layout(nodes, edges)) == [
        ("  ", "a"),
        ("┌▶", "b"),
        ("│ ", "c"),
        ("└─", "↺ c → b"),
        ("  ", "d"),
    ]


def test_loop_line_uses_edge_label():
    nodes = ["__start__", "a", "b"]
    edges = [edge("__start__", "a"), edge("a", "b"), edge("b", "a", True, "again")]
    lines = layout(nodes, edges)
    assert lines[-1] == GraphLine("loop", None, "↺ again", "└─")


def test_self_loop():
    nodes = ["__start__", "a", "b"]
    edges = [edge("__start__", "a"), edge("a", "a", True), edge("a", "b", True)]
    assert rows(layout(nodes, edges)) == [("┌▶", "a"), ("└─", "↺ a → a"), ("  ", "b")]


def test_inner_loop_line_keeps_the_outer_bar():
    nodes = ["__start__", "a", "b", "c"]
    edges = [
        edge("__start__", "a"),
        edge("a", "b"),
        edge("b", "b", True),
        edge("b", "c", True),
        edge("c", "a", True),
    ]
    assert rows(layout(nodes, edges)) == [
        ("┌▶", "a"),
        ("┌▶", "b"),
        ("├─", "↺ b → b"),
        ("│ ", "c"),
        ("└─", "↺ c → a"),
    ]


def test_overlapping_loops_share_the_bar():
    nodes = ["__start__", "a", "b", "c", "d"]
    edges = [
        edge("__start__", "a"),
        edge("a", "b"),
        edge("b", "c"),
        edge("c", "d", True),
        edge("c", "a", True),
        edge("d", "b", True),
    ]
    assert rows(layout(nodes, edges)) == [
        ("┌▶", "a"),
        ("┌▶", "b"),
        ("│ ", "c"),
        ("├─", "↺ c → a"),
        ("│ ", "d"),
        ("└─", "↺ d → b"),
    ]


def test_unconditional_fan_out_draws_siblings():
    nodes = ["__start__", "s", "x", "y", "z", "j"]
    edges = [
        edge("__start__", "s"),
        edge("s", "x"),
        edge("s", "y"),
        edge("s", "z"),
        edge("x", "j"),
        edge("y", "j"),
        edge("z", "j"),
    ]
    assert rows(layout(nodes, edges)) == [
        ("  ", "s"),
        ("┌ ", "x"),
        ("├ ", "y"),
        ("└ ", "z"),
        ("  ", "j"),
    ]


def test_conditional_fan_out_is_not_siblings():
    nodes = ["__start__", "s", "x", "y"]
    edges = [edge("__start__", "s"), edge("s", "x", True), edge("s", "y", True)]
    assert rows(layout(nodes, edges)) == [("", "s"), ("", "x"), ("", "y")]


def test_loop_bar_comes_before_sibling_prefix():
    nodes = ["__start__", "s", "x", "y", "j"]
    edges = [
        edge("__start__", "s"),
        edge("s", "x"),
        edge("s", "y"),
        edge("x", "j"),
        edge("y", "j"),
        edge("j", "s", True),
    ]
    assert rows(layout(nodes, edges)) == [
        ("┌▶  ", "s"),
        ("│ ┌ ", "x"),
        ("│ └ ", "y"),
        ("│   ", "j"),
        ("└─  ", "↺ j → s"),
    ]


def test_edges_to_unknown_nodes_do_not_crash():
    nodes = ["__start__", "a"]
    edges = [edge("__start__", "a"), edge("a", "ghost"), edge("ghost", "a")]
    assert [line.text for line in layout(nodes, edges)][0] == "a"


def test_round_marks_one_per_task_id_with_last_status():
    steps = [
        step(1, "gate", "waiting", "t1"),
        step(2, "other", "done", "o1"),
        step(3, "gate", "done", "t1"),
        step(4, "gate", "failed", "t2"),
        step(5, "gate", "killed", "t3"),
        step(6, "gate", "running", "t4", ended=False),
    ]
    assert round_marks("gate", steps) == ["✓", "✗", "✗", "●"]


def test_round_marks_waiting_is_open():
    assert round_marks("gate", [step(1, "gate", "waiting", "t1")]) == ["●"]


def test_round_marks_rows_without_task_id_count_one_each():
    steps = [step(1, "a", "done"), step(2, "a", "failed"), step(3, "b", "done")]
    assert round_marks("a", steps) == ["✓", "✗"]


def test_round_marks_open_row_is_running():
    assert round_marks("a", [step(1, "a", "running", "t", ended=False)]) == ["●"]
    assert round_marks("a", []) == []


def test_is_gate():
    steps = [step(1, "a", "done", "x"), step(2, "g", "waiting", "y"), step(3, "g", "done", "y")]
    assert is_gate("g", steps)
    assert not is_gate("a", steps)


def test_start_node_running_is_last_open_step():
    steps = [step(1, "a", "running", "x", ended=False), step(2, "b", "done", "y")]
    assert start_node(steps, "running") == "a"


def test_start_node_waiting_is_last_waiting_row():
    steps = [step(1, "g", "waiting", "x"), step(2, "g", "done", "x"), step(3, "h", "waiting")]
    assert start_node(steps, "waiting") == "h"


@pytest.mark.parametrize("status", ["failed", "dead"])
def test_start_node_failed_or_dead_is_last_failed_or_killed(status):
    steps = [step(1, "a", "failed"), step(2, "b", "killed"), step(3, "c", "done")]
    assert start_node(steps, status) == "b"


def test_start_node_otherwise_last_step_and_none_without_steps():
    assert start_node([step(1, "a"), step(2, "b")], "done") == "b"
    assert start_node([step(1, "a")], "running") == "a"
    assert start_node([], "running") is None


def test_highlight_adds_class_for_node():
    mermaid = "graph TD;\n\ta(a)\n\tclassDef default fill:#f2f0ff\n"
    assert highlight(mermaid, "a") == (
        mermaid
        + "\tclassDef current fill:#f5c542,stroke:#333,stroke-width:2px;\n"
        + "\tclass a current;\n"
    )


def test_highlight_escapes_like_langgraph():
    assert highlight("graph TD;", "my node").endswith("\tclass my\\20node current;\n")


def test_reached_needs_a_step_row_of_any_status():
    assert not reached("a", [])
    assert not reached("a", [step(1, "b")])
    for status in ("done", "running", "waiting", "failed", "killed"):
        assert reached("a", [step(1, "a", status, "t", ended=status != "running")])
