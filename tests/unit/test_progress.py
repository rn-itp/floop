# ABOUTME: Unit tests for progress: a run's progress track, one mark per node in display order,
# ABOUTME: with stale nodes of an earlier pass shown as not reached, and its text.
import pytest

from floop.db import StepRow
from floop.progress import track_marks, track_order, track_text
from floop.run_graph import GraphEdge

pytestmark = pytest.mark.unit


def edge(source, target, conditional=False):
    return GraphEdge(source, target, conditional)


def step(seq, node, status="done", task_id=None, ended=True):
    return StepRow("r", seq, node, float(seq), float(seq) + 0.5 if ended else None, status, task_id)


# implement -> test -> review; review goes back to implement or on to merge.
NODES = ["__start__", "implement", "test", "review", "merge", "__end__"]
EDGES = [
    edge("__start__", "implement"),
    edge("implement", "test"),
    edge("test", "review"),
    edge("review", "implement", conditional=True),
    edge("review", "merge", conditional=True),
    edge("merge", "__end__"),
]
ORDER = ["implement", "test", "review", "merge"]


def marks(steps, status):
    return track_marks(track_order(NODES, EDGES), EDGES, steps, status)


def test_order_is_the_run_screen_graph_order():
    nodes = ["__start__", "merge", "review", "test", "implement", "__end__"]
    assert track_order(nodes, EDGES) == ORDER


def test_linear_done_run_is_all_done():
    steps = [step(1, "implement"), step(2, "test"), step(3, "review"), step(4, "merge")]
    assert marks(steps, "done") == ["✓", "✓", "✓", "✓"]


def test_waiting_at_a_gate():
    steps = [step(1, "implement"), step(2, "test"), step(3, "review", "waiting")]
    assert marks(steps, "waiting") == ["✓", "✓", "●", "·"]


def test_running_mid_flow():
    steps = [step(1, "implement"), step(2, "test", "running", ended=False)]
    assert marks(steps, "running") == ["✓", "▶", "·", "·"]


def test_loop_back_leaves_the_later_nodes_not_reached():
    steps = [
        step(1, "implement"),
        step(2, "test"),
        step(3, "review"),
        step(4, "implement", "running", ended=False),
    ]
    assert marks(steps, "running") == ["▶", "·", "·", "·"]


def test_loop_back_second_pass_marks_what_it_reached():
    steps = [
        step(1, "implement"),
        step(2, "test"),
        step(3, "review"),
        step(4, "implement"),
        step(5, "test", "running", ended=False),
    ]
    assert marks(steps, "running") == ["✓", "▶", "·", "·"]


def test_failed_node():
    steps = [step(1, "implement"), step(2, "test", "failed")]
    assert marks(steps, "failed") == ["✓", "✗", "·", "·"]


def test_dead_run_marks_its_open_step_failed():
    steps = [step(1, "implement"), step(2, "test", "running", ended=False)]
    assert marks(steps, "dead") == ["✓", "✗", "·", "·"]


def test_asleep_run_marks_its_last_step_asleep():
    steps = [step(1, "implement"), step(2, "test", "killed")]
    assert marks(steps, "asleep") == ["✓", "z", "·", "·"]


def test_no_steps_gives_the_first_node_the_status_mark():
    assert marks([], "running") == ["▶", "·", "·", "·"]


def test_no_steps_and_no_nodes_gives_no_marks():
    assert track_marks([], [], [], "running") == []


def test_failed_run_whose_last_step_is_done_marks_that_node_failed():
    steps = [step(1, "implement"), step(2, "test")]
    assert marks(steps, "failed") == ["✓", "✗", "·", "·"]


def test_open_step_of_a_done_run_is_never_done():
    steps = [step(1, "implement", "running", ended=False)]
    assert marks(steps, "done")[0] != "✓"


def test_parallel_siblings_that_interleave_do_not_go_stale():
    nodes = ["__start__", "plan", "left", "right", "join", "__end__"]
    edges = [
        edge("__start__", "plan"),
        edge("plan", "left"),
        edge("plan", "right"),
        edge("left", "join"),
        edge("right", "join"),
        edge("join", "__end__"),
    ]
    steps = [
        step(1, "plan"),
        step(2, "left", task_id="l1"),
        step(3, "right", task_id="r1"),
        step(4, "left", "failed", task_id="l1"),
        step(5, "left", task_id="l1"),
        step(6, "right", "running", task_id="r1", ended=False),
    ]
    order = track_order(nodes, edges)
    assert order == ["plan", "left", "right", "join"]
    assert track_marks(order, edges, steps, "running") == ["✓", "✓", "▶", "·"]


def test_text_of_no_marks_is_empty():
    assert track_text([]) == ""


def test_text_of_six_marks_has_connectors():
    assert track_text(["✓", "✓", "▶", "·", "·", "·"]) == "✓─✓─▶─·─·─·"


def test_text_of_seven_marks_has_no_connectors():
    assert track_text(["✓", "✓", "✓", "✓", "✓", "✓", "▶"]) == "✓✓✓✓✓✓▶"
