# ABOUTME: Integration tests for writing a graph page on disk: the page next to one copy of the
# ABOUTME: vendored mermaid.js, written once and replaced only when it differs.
from importlib import resources

import pytest

from floop.graph_view import MERMAID_JS, write_page

pytestmark = pytest.mark.integration

MERMAID = "graph TD;\n\ta --> b;\n"


def vendored() -> bytes:
    return resources.files("floop").joinpath("vendor/mermaid.min.js").read_bytes()


def test_the_page_and_the_library_are_written_next_to_each_other(tmp_path):
    page = tmp_path / "graphs" / "toy.html"
    write_page(page, MERMAID, "toy")
    assert f'src="{MERMAID_JS}"' in page.read_text()
    assert (tmp_path / "graphs" / MERMAID_JS).read_bytes() == vendored()


def test_the_library_is_written_once(tmp_path):
    write_page(tmp_path / "toy.html", MERMAID, "toy")
    library = tmp_path / MERMAID_JS
    before = library.stat().st_mtime_ns
    write_page(tmp_path / "other.html", MERMAID, "other")
    assert library.stat().st_mtime_ns == before
    assert (tmp_path / "other.html").is_file()


def test_a_library_that_differs_is_replaced(tmp_path):
    (tmp_path / MERMAID_JS).write_text("old version")
    write_page(tmp_path / "toy.html", MERMAID, "toy")
    assert (tmp_path / MERMAID_JS).read_bytes() == vendored()
