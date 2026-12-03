# ABOUTME: Integration tests for run_graph on the real flows: the graph list of toy, toy_branches
# ABOUTME: and implement_review makes sense, and the Mermaid highlight names a node LangGraph drew.
import re

import pytest

from floop import graph_view
from floop.context import FlowContext
from floop.discovery import load_flow
from floop.run_graph import flow_graph, highlight, layout

from ..conftest import DEV, EXAMPLES, TEST_FLOWS

pytestmark = pytest.mark.integration

FLOWS = ["toy", "toy_branches", "implement_review", "floop_dev"]
FOLDERS = {
    "toy": EXAMPLES,
    "toy_branches": TEST_FLOWS,
    "implement_review": EXAMPLES,
    "floop_dev": DEV,
}


def lines_of(name):
    nodes, edges = flow_graph(load_flow(name, FOLDERS[name] / name))
    return nodes, layout(nodes, edges)


@pytest.mark.parametrize("name", FLOWS)
def test_every_node_appears_once(name):
    nodes, lines = lines_of(name)
    drawn = [line.node for line in lines if line.kind == "node"]
    assert sorted(drawn) == sorted(n for n in nodes if n not in ("__start__", "__end__"))
    assert all(line.node is None for line in lines if line.kind == "loop")
    assert len({len(line.prefix) for line in lines}) == 1


def test_toy_loops_on_step():
    _, lines = lines_of("toy")
    assert [(line.prefix, line.text) for line in lines] == [
        ("  ", "start"),
        ("┌▶", "step"),
        ("├─", "↺ step → step"),
        ("│ ", "human_check"),
        ("└─", "↺ human_check → step"),
    ]


def test_implement_review_loop_spans_implement_to_the_looping_nodes():
    _, lines = lines_of("implement_review")
    texts = [line.text for line in lines]
    assert texts[:2] == ["setup", "implement"]
    assert lines[1].prefix == "┌▶  "
    assert texts.index("verify") < texts.index("update_ledger") < texts.index("compact")
    assert texts.index("human_check") < texts.index("finish")
    for source in ("update_ledger", "human_check"):
        loop = lines[texts.index(source) + 1]
        assert (loop.kind, loop.text) == ("loop", f"↺ {source} → implement")
    between = lines[2 : texts.index("↺ human_check → implement")]
    assert all(line.prefix[:2] in ("│ ", "├─") for line in between)
    assert lines[texts.index("finish")].prefix == "    "
    assert lines[texts.index("verify")].prefix == "│ ? "  # a conditional target


def test_toy_branches_parallel_nodes_are_siblings():
    _, lines = lines_of("toy_branches")
    prefixes = {line.text: line.prefix for line in lines}
    assert [line.text for line in lines] == ["start", "left", "right", "join", "copy", "done"]
    assert (prefixes["left"], prefixes["right"]) == ("┌ ", "└ ")
    assert prefixes["join"] == "  "


@pytest.mark.parametrize(("name", "node"), [("toy", "human_check"), ("implement_review", "review")])
def test_highlight_names_a_node_in_langgraph_mermaid(name, node):
    spec = load_flow(name, FOLDERS[name] / name)
    drawn = spec.build(FlowContext(None, None, None)).compile().get_graph()
    mermaid = graph_view.mermaid_text(drawn)
    text = highlight(mermaid, node)
    assert text.startswith(mermaid)
    class_line = re.search(r"^\tclass (\S+) current;$", text, re.MULTILINE)
    assert class_line is not None
    assert re.search(rf"^\t{class_line.group(1)}\(", mermaid, re.MULTILINE)
