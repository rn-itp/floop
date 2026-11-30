# ABOUTME: E2E tests for `floop graph`: the edge list plus Mermaid text, and --open writing
# ABOUTME: a local HTML page (with mermaid.js next to it) and handing it to the opener (`true`).
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e


def test_graph_prints_edges_and_mermaid(ff):
    out = ff("graph", "toy").stdout
    assert "step -> human_check | step" in out
    assert "graph TD;" in out


def test_graph_open_writes_page(ff, ff_home):
    out = ff("graph", "toy", "--open").stdout
    page = Path(out.strip().splitlines()[-1])
    assert page == ff_home / "graphs" / "toy.html"
    assert page.is_file()
    assert "mermaid.initialize" in page.read_text()
    assert (page.parent / "mermaid.min.js").is_file()


def test_graph_unknown_flow(ff):
    result = ff("graph", "nope", check=False)
    assert result.returncode == 1
    assert "unknown flow" in result.stderr
