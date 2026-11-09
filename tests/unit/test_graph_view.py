# ABOUTME: Unit tests for the graph views of a flow: the plain edge list, Mermaid text, the
# ABOUTME: self-contained HTML page (no external references) and the platform opener choice.
import re
import sys
from pathlib import Path

import pytest

from flow_factory.config import Config
from flow_factory.context import FlowContext
from flow_factory.discovery import load_flow
from flow_factory.graph_view import edge_list, html_page, mermaid_text, opener_command

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def toy_graph():
    spec = load_flow("toy", REPO / "flows" / "toy")
    return spec.build(FlowContext(None, None, None)).compile().get_graph()


def test_edge_list_shows_loops(toy_graph):
    lines = edge_list(toy_graph).splitlines()
    assert lines == [
        "__start__ -> start",
        "start -> step",
        "step -> human_check | step",
        "human_check -> __end__ | step",
    ]


def test_mermaid_text(toy_graph):
    text = mermaid_text(toy_graph)
    assert "graph TD;" in text
    assert "human_check -.-> step;" in text


def test_html_page_is_self_contained(toy_graph):
    page = html_page(mermaid_text(toy_graph), "toy")
    assert "human_check -.-&gt; step;" in page or "human_check -.-> step;" in page
    assert "mermaid.initialize" in page
    assert len(page) > 1_000_000  # the library is inlined
    assert not re.search(r"<script[^>]*\bsrc=", page)
    assert "<link" not in page


def config_with(opener):
    return Config(home=Path("/tmp"), flow_paths=[], opener=opener)


def test_opener_from_config():
    assert opener_command(config_with("firefox")) == "firefox"


def test_opener_default_for_platform():
    result = opener_command(config_with(None))
    if sys.platform == "darwin":
        assert result == "open"
    else:
        assert result in ("xdg-open", "wslview")
