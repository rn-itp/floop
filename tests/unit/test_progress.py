# ABOUTME: Unit tests for progress: a run's progress track, one mark per node in display order,
# ABOUTME: with stale nodes of an earlier pass shown as not reached, and its text.
import pytest

from floop.db import StepRow
from floop.progress import track_cells, track_marks, track_order, track_text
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


# plan fans out to left and right, which join.
FAN_NODES = ["__start__", "plan", "left", "right", "join", "__end__"]
FAN_EDGES = [
    edge("__start__", "plan"),
    edge("plan", "left"),
    edge("plan", "right"),
    edge("left", "join"),
    edge("right", "join"),
    edge("join", "__end__"),
]


def marks(steps, status):
    return track_marks(NODES, EDGES, steps, status)


def test_order_is_the_run_screen_graph_order():
    nodes = ["__start__", "merge", "review", "test", "implement", "__end__"]
    assert track_order(nodes, EDGES) == ORDER


def test_marks_come_in_the_track_order_whatever_the_node_order():
    nodes = ["__start__", "merge", "review", "test", "implement", "__end__"]
    steps = [step(1, "implement"), step(2, "test", "running", ended=False)]
    assert track_marks(nodes, EDGES, steps, "running") == ["✓", "▶", "·", "·"]


def test_done_run_is_one_done_mark():
    steps = [step(1, "implement"), step(2, "test"), step(3, "review"), step(4, "merge")]
    assert marks(steps, "done") == ["✓"]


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


def test_loop_back_third_round_at_the_head_leaves_the_body_not_reached():
    steps = [
        step(1, "implement"),
        step(2, "test"),
        step(3, "review"),
        step(4, "implement"),
        step(5, "test"),
        step(6, "review"),
        step(7, "implement", "running", ended=False),
    ]
    assert marks(steps, "running") == ["▶", "·", "·", "·"]


# head loops over body and leaves to exit (as a flow that loops over a list of items).
LOOP_NODES = ["__start__", "head", "body", "exit", "__end__"]
LOOP_EDGES = [
    edge("__start__", "head"),
    edge("head", "body", conditional=True),
    edge("head", "exit", conditional=True),
    edge("body", "head"),
    edge("exit", "__end__"),
]


def test_loop_body_keeps_done_once_the_run_left_the_loop():
    steps = [
        step(1, "head"),
        step(2, "body"),
        step(3, "head"),
        step(4, "exit", "running", ended=False),
    ]
    assert track_marks(LOOP_NODES, LOOP_EDGES, steps, "running") == ["✓", "✓", "▶"]


# head loops over two branches: a, then b.
BRANCH_NODES = ["__start__", "head", "a", "b", "__end__"]
BRANCH_EDGES = [
    edge("__start__", "head"),
    edge("head", "a", conditional=True),
    edge("head", "b", conditional=True),
    edge("head", "__end__", conditional=True),
    edge("a", "head"),
    edge("b", "head"),
]


def test_done_run_hides_the_branch_it_did_not_take():
    steps = [step(1, "head"), step(2, "a"), step(3, "head")]
    assert track_marks(BRANCH_NODES, BRANCH_EDGES, steps, "done") == ["✓"]


def test_loop_over_branches_keeps_a_done_branch_once_another_started():
    steps = [step(1, "head"), step(2, "a"), step(3, "head"), step(4, "b", "running", ended=False)]
    assert track_marks(BRANCH_NODES, BRANCH_EDGES, steps, "running") == ["✓", "✓", "▶"]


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


@pytest.mark.parametrize("status, mark", [("running", "▶"), ("waiting", "●"), ("failed", "✗")])
def test_no_steps_and_no_nodes_gives_just_the_status_mark(status, mark):
    assert track_marks([], [], [], status) == [mark]


def test_no_steps_and_no_nodes_of_a_done_run_gives_one_done_mark():
    assert track_marks([], [], [], "done") == ["✓"]


def test_failed_run_whose_last_step_is_done_marks_that_node_failed():
    steps = [step(1, "implement"), step(2, "test")]
    assert marks(steps, "failed") == ["✓", "✗", "·", "·"]


def test_status_mark_falls_back_to_the_last_step_of_a_node_on_the_track():
    # The last step is of a node the flow no longer has.
    steps = [step(1, "implement"), step(2, "test"), step(3, "gone", "running", ended=False)]
    assert marks(steps, "failed") == ["✓", "✗", "·", "·"]


def test_asleep_run_marks_every_killed_node_asleep():
    steps = [
        step(1, "plan"),
        step(2, "left", "killed", task_id="l1"),
        step(3, "right", "killed", task_id="r1"),
    ]
    assert track_marks(FAN_NODES, FAN_EDGES, steps, "asleep") == ["✓", "z", "z", "·"]


@pytest.mark.parametrize("first, second", [("left", "right"), ("right", "left")])
def test_parallel_siblings_that_interleave_do_not_go_stale(first, second):
    # The sibling that started first retries as a new execution after the other one started.
    steps = [
        step(1, "plan"),
        step(2, first, "failed", task_id="a1"),
        step(3, second, task_id="b1"),
        step(4, first, task_id="a2"),
        step(5, "join", "running", ended=False),
    ]
    assert track_order(FAN_NODES, FAN_EDGES) == ["plan", "left", "right", "join"]
    assert track_marks(FAN_NODES, FAN_EDGES, steps, "running") == ["✓", "✓", "✓", "▶"]


def test_text_of_no_marks_is_empty():
    assert track_text([], "running") == ""


def test_text_of_six_marks_has_connectors():
    assert track_text(["✓", "✓", "▶", "·", "·", "·"], "running") == "✓─✓─▶─·─·─·"


def test_text_of_seven_marks_has_no_connectors():
    assert track_text(["✓", "✓", "✓", "✓", "✓", "✓", "▶"], "running") == "✓✓✓✓✓✓▶"


def test_twelve_marks_are_twelve_cells():
    marks = ["✓"] * 5 + ["▶"] + ["·"] * 6
    assert track_cells(marks, "running") == marks


def test_more_than_twelve_marks_go_in_twelve_buckets_earlier_ones_bigger():
    # 34 marks: ten buckets of 3, then two of 2; each bucket's last mark tells it apart.
    marks = (["·", "·", "✓"] * 10)[:30] + ["✓", "✓", "✓", "✓"]
    cells = track_cells(marks, "done")
    assert len(cells) == 12
    assert cells == ["·"] * 10 + ["✓", "✓"]
    assert track_cells(["✓"] * 33 + ["·"], "done") == ["✓"] * 11 + ["·"]
    assert track_cells(["✓"] * 30 + ["·"] + ["✓"] * 3, "done") == ["✓"] * 10 + ["·", "✓"]


def test_the_status_mark_is_always_a_cell():
    marks = ["✓"] * 19 + ["✗", "▶"] + ["·"] * 13
    assert track_cells(marks, "running")[6] == "▶"  # the 7th bucket holds ✓ ✗ ▶


def test_the_failed_status_mark_wins_its_bucket():
    assert track_cells(["✓"] * 20 + ["✗"] + ["·"] * 13, "failed")[6] == "✗"


def test_failed_wins_over_not_reached_and_done():
    marks = ["✓"] * 33 + ["·"]
    marks[3] = "✗"
    marks[4] = "·"
    cells = track_cells(marks, "running")
    assert cells[1] == "✗"
    assert cells[0] == "✓"


def test_not_reached_wins_over_done():
    marks = ["✓"] * 34
    marks[0] = "·"
    assert track_cells(marks, "done")[0] == "·"


def test_text_of_a_long_track_is_its_cells_side_by_side():
    assert track_text(["✓"] * 33 + ["▶"], "running") == "✓" * 11 + "▶"
