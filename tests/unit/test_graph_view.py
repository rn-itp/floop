# ABOUTME: Unit tests for the graph views of a flow: the plain edge list, Mermaid text, the
# ABOUTME: local HTML page (no network references) and the platform opener choice.
import re
import sys
from pathlib import Path

import pytest

from floop.config import Config
from floop.context import FlowContext
from floop.discovery import load_flow
from floop.graph_view import MERMAID_JS, edge_list, html_page, mermaid_text, opener_command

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


def test_html_page_loads_the_library_from_its_own_folder(toy_graph):
    page = html_page(mermaid_text(toy_graph), "toy")
    assert "human_check -.-&gt; step;" in page or "human_check -.-> step;" in page
    assert "mermaid.initialize" in page
    assert f'<script src="{MERMAID_JS}"></script>' in page
    assert len(page) < 10_000  # the library is not inlined
    assert "<link" not in page


def test_the_html_page_loads_nothing_from_the_network(toy_graph):
    page = html_page(mermaid_text(toy_graph), "toy")
    tags = re.findall(r"<(?:script|link|img|iframe)\b[^>]*>", page, re.IGNORECASE)
    sources = [
        m.group(1)
        for tag in tags
        if (m := re.search(r"\b(?:src|href)\s*=\s*[\"']?([^\"'\s>]+)", tag, re.IGNORECASE))
    ]
    assert not [s for s in sources if re.match(r"(https?:)?//", s, re.IGNORECASE)]
    styles = "".join(re.findall(r"<style\b[^>]*>(.*?)</style>", page, re.IGNORECASE | re.DOTALL))
    assert not re.search(r"@import|url\(\s*[\"']?(https?:)?//", styles, re.IGNORECASE)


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
