# ABOUTME: Unit tests for the HTML explainers in docs/explainers: finding `floop` commands in
# ABOUTME: HTML; every page has ABOUTME lines, loads nothing remote and links to real pages.
import re

import pytest

from floop import logo
from floop.context import FlowContext
from floop.discovery import load_flow

from ..conftest import DEV
from ..explainers import (
    EXAMPLE_FLOWS,
    EXPLAINERS,
    html_command_lines,
    local_links,
    remote_loads,
    shown_code,
)

pytestmark = pytest.mark.unit


def test_finds_a_command_in_a_code_element_and_stops_at_its_end():
    html = "<p>Then <code>floop respond &lt;run&gt; --set x=1</code>, and later --force.</p>"
    assert html_command_lines(html) == ["floop respond <run> --set x=1"]


def test_finds_commands_across_pre_lines_and_continuations():
    html = (
        '<pre><span class="g">$</span> floop run toy \\\n'
        '    --rounds 3 <span class="pin">1</span> \\\n    --sleep 0\n'
        "floop status   # all runs</pre>"
    )
    assert html_command_lines(html) == [
        "floop run toy --rounds 3 --sleep 0",
        "floop status",
    ]


def test_finds_commands_in_script_strings():
    html = (
        "<script>const A = ['floop respond <run> --set decision=reject \\\\\\n"
        '  --set note="x"\', "floop abort\\nfloop delete <run> --yes"];</script>'
    )
    assert html_command_lines(html) == [
        'floop respond <run> --set decision=reject --set note="x"',
        "floop delete <run> --yes",
    ]


def test_finds_commands_in_markup_inside_script_strings():
    html = '<script>const T = "then <code>floop respond &lt;run&gt; --set a=b</code>.";</script>'
    assert html_command_lines(html) == ["floop respond <run> --set a=b"]


def test_finds_the_tui_sleep_and_wake_commands():
    html = "<pre>floop tui\nfloop sleep &lt;run&gt;   # one run\nfloop wake</pre>"
    assert html_command_lines(html) == ["floop tui", "floop sleep <run>", "floop wake"]


def test_ignores_words_that_are_not_commands():
    html = '<nav><a href="index.html">floop explainers</a></nav><p>floop --help</p>'
    assert html_command_lines(html) == []


def test_remote_loads_are_found():
    html = (
        '<script src="https://cdn.example/x.js"></script><link href="//fonts.example/a.css">'
        "<style>@import url(http://x/y.css);</style><img src='x.png'>"
    )
    assert len(remote_loads(html)) == 3
    assert remote_loads('<a href="index.html">x</a><img src="data:image/png;base64,AA">') == []


def test_local_links_drop_fragments_and_skip_remote_and_anchors():
    html = (
        '<a href="example-flows.html#step=3">a</a><a href="#gate">b</a><a href="https://x.y">c</a>'
    )
    assert local_links(html) == ["example-flows.html"]


def test_there_are_six_pages():
    assert sorted(p.name for p in EXPLAINERS) == [
        "architecture.html",
        "example-flows.html",
        "index.html",
        "new-flow.html",
        "setup.html",
        "usage.html",
    ]


@pytest.mark.parametrize("page", EXPLAINERS, ids=lambda p: p.name)
def test_page_starts_with_two_aboutme_lines(page):
    head = page.read_text().splitlines()[:4]
    assert sum(1 for line in head if "ABOUTME: " in line) == 2


@pytest.mark.parametrize("page", EXPLAINERS, ids=lambda p: p.name)
def test_page_loads_nothing_from_the_network(page):
    assert remote_loads(page.read_text()) == []


@pytest.mark.parametrize("page", EXPLAINERS, ids=lambda p: p.name)
def test_page_links_only_to_pages_that_exist(page):
    for link in local_links(page.read_text()):
        assert (page.parent / link).is_file(), f"{page.name} links to missing {link}"


def test_shown_code_finds_whole_files_and_pieces():
    html = (
        '<pre class="code" data-file="a/flow.py">x = 1 &lt; 2</pre>'
        '<pre class="code" data-tab="t" data-from="a/routes.py">def f():</pre><pre>skip</pre>'
    )
    assert shown_code(html) == [
        ("file", "a/flow.py", "x = 1 < 2"),
        ("from", "a/routes.py", "def f():"),
    ]


NEW_FLOW = next(p for p in EXPLAINERS if p.name == "new-flow.html")
SHOWN = shown_code(NEW_FLOW.read_text())


def test_the_new_flow_page_shows_the_example_flows():
    assert {path for _, path, _ in SHOWN} >= {
        "hello/flow.py",
        "release_notes/flow.py",
        "release_notes/routes.py",
        "tests/test_release_notes.py",
    }


@pytest.mark.parametrize(("kind", "path", "text"), SHOWN, ids=[f"{k}:{p}" for k, p, _ in SHOWN])
def test_code_on_the_new_flow_page_matches_the_example(kind, path, text):
    source = (EXAMPLE_FLOWS / path).read_text()
    if kind == "file":
        assert text == source.rstrip("\n"), f"{path} on the page differs from the file"
    else:
        assert text in source, f"a piece of {path} on the page is not in the file"


def test_the_index_links_every_other_page():
    index = next(p for p in EXPLAINERS if p.name == "index.html")
    linked = set(local_links(index.read_text()))
    assert {p.name for p in EXPLAINERS} - {"index.html"} <= linked


def test_every_page_has_a_dark_scheme():
    for page in EXPLAINERS:
        assert re.search(r"prefers-color-scheme:\s*dark", page.read_text()), page.name


def test_the_usage_mockup_draws_a_connector_after_done_in_the_line_colour():
    page = next(p for p in EXPLAINERS if p.name == "usage.html").read_text()
    classes = set(re.findall(r'<span class="ok">✓</span><span class="(\w+)">─', page))
    assert classes
    for name in classes:
        colour = re.search(rf"\.term \.{name} \{{ color: (#[0-9a-f]{{6}}); \}}", page)
        assert colour and colour[1] == logo.COLOURS["dark"]["line"], name


READING_ORDER = [
    "index.html",
    "architecture.html",
    "setup.html",
    "usage.html",
    "example-flows.html",
    "new-flow.html",
]


def test_the_index_cards_follow_the_reading_order():
    index = next(p for p in EXPLAINERS if p.name == "index.html")
    assert local_links(index.read_text()) == READING_ORDER[1:]


def test_footers_link_to_the_previous_and_next_page_in_the_reading_order():
    for i, name in enumerate(READING_ORDER[1:], start=1):
        page = next(p for p in EXPLAINERS if p.name == name)
        footer = page.read_text().split("<footer>")[1]
        links = local_links(footer)
        assert READING_ORDER[i - 1] in links or i == 1, name
        if i + 1 < len(READING_ORDER):
            assert READING_ORDER[i + 1] in links, name


EXAMPLE_PAGE = next(p for p in EXPLAINERS if p.name == "example-flows.html").read_text()


def test_the_example_flows_tabs_go_from_simple_to_complex():
    tabs = re.findall(r'<button id="tab-([\w-]+)" role="tab"', EXAMPLE_PAGE)
    assert tabs == ["simple", "floop-dev", "complex"]


def test_the_floop_dev_graph_shows_every_node_of_the_flow():
    graph = load_flow("floop-dev", DEV / "floop_dev").build(FlowContext(None, None, None))
    part = EXAMPLE_PAGE.split('id="floop-dev"')[1].split('<div class="part"')[0]
    assert set(re.findall(r'data-node="(\w+)"', part)) == set(graph.nodes)
