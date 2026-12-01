# ABOUTME: Unit tests for the floop logo: rows, eye states, animation frames, Rich styling and the
# ABOUTME: SVG output, plus a check that the committed docs/logo files match the functions.
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from floop import logo

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
SVG = "{http://www.w3.org/2000/svg}"
EYES = ("right", "centre", "left", "shut")


def test_full_static_rows_are_exact():
    assert logo.logo_rows("full") == [
        " ╭╴╷              ",
        "╶┼╴│ ╭───╮╭───╮╭─╮",
        " │ │ │  ●╰╯  ●││ │",
        " ╵ ╰╴╰───╯╰───╯├─╯",
        "               ╵  ",
    ]


def test_mini_rows_with_a_wink():
    assert logo.logo_rows("mini", "centre", "shut") == [
        "╭╴╷ ╭──╮╭──╮╭─╮",
        "┼╴│ │ ●╰╯─ │├─╯",
        "╵ ╰╴╰──╯╰──╯╵  ",
    ]


@pytest.mark.parametrize("size,height", [("full", 5), ("mini", 3)])
@pytest.mark.parametrize("left", EYES)
@pytest.mark.parametrize("right", EYES)
def test_every_row_has_the_same_width(size, height, left, right):
    rows = logo.logo_rows(size, left, right)
    assert len(rows) == height
    assert len({len(r) for r in rows}) == 1


@pytest.mark.parametrize(
    "state,inside", [("right", "  ●"), ("centre", " ● "), ("left", "●  "), ("shut", " ─ ")]
)
def test_full_eye_states(state, inside):
    assert inside + "╰╯" in logo.logo_rows("full", state, "right")[2]


@pytest.mark.parametrize(
    "state,inside", [("right", " ●"), ("centre", " ●"), ("left", "● "), ("shut", "─ ")]
)
def test_mini_eye_states(state, inside):
    assert logo.logo_rows("mini", state, "right")[1].startswith("┼╴│ │" + inside + "╰╯")


def test_frames():
    assert logo.FRAMES[0] == ("right", "right", 2200)
    assert logo.FRAMES[4] == ("centre", "shut", 450)
    assert logo.FRAMES[-1] == ("shut", "shut", 140)
    assert len(logo.FRAMES) == 8


@pytest.mark.parametrize("size", ["full", "mini"])
@pytest.mark.parametrize("left", EYES)
@pytest.mark.parametrize("right", EYES)
@pytest.mark.parametrize("theme", ["dark", "light"])
def test_only_pupils_carry_the_pupil_colour(size, left, right, theme):
    text = logo.logo_text(size, left, right, theme)
    colours = logo.COLOURS[theme]
    rows = logo.logo_rows(size, left, right)
    assert text.plain == "\n".join(rows)
    expected = {(r, c) for r, row in enumerate(rows) for c, ch in enumerate(row) if ch == "●"}
    eye_row = {"full": 2, "mini": 1}[size]
    starts = {"full": (6, 11), "mini": (5, 9)}[size]
    for state, start in zip((left, right), starts, strict=True):
        if state == "shut":
            dash = start + (1 if size == "full" else 0)
            expected.add((eye_row, dash))
    width = len(rows[0]) + 1
    coloured = set()
    for span in text.spans:
        if str(span.style) == colours["pupil"]:
            for i in range(span.start, span.end):
                coloured.add((i // width, i % width))
    assert coloured == expected
    assert str(text.style) == colours["line"]


def test_shut_eye_dash_is_a_pupil_cell_and_other_dashes_are_not():
    cells = logo.pupil_cells("full", "shut", "right")
    assert cells == {(2, 7), (2, 13)}
    assert logo.pupil_cells("mini", "shut", "shut") == {(1, 5), (1, 9)}


def test_svg_is_valid_with_two_pupils():
    root = ET.fromstring(logo.logo_svg())
    assert len(root.findall(f"{SVG}circle")) == 2
    assert root.find(f"{SVG}title").text == "floop"
    assert root.get("viewBox") == "0 0 228 132"
    assert (root.get("width"), root.get("height")) == ("456", "264")
    path = root.find(f"{SVG}path")
    assert path.get("class") == "line"
    assert path.get("stroke-width") == "3.2"
    assert path.get("stroke-linecap") == "round"
    assert {c.get("class") for c in root.findall(f"{SVG}circle")} == {"pupil"}
    assert {c.get("r") for c in root.findall(f"{SVG}circle")} == {"5.5"}


def test_svg_follows_the_colour_scheme():
    """Light colours by default, dark colours when the viewer prefers dark: one file that works
    in a plain <img> (IntelliJ's Markdown preview cannot show <picture>)."""
    style = ET.fromstring(logo.logo_svg()).find(f"{SVG}style").text
    light, dark = style.split("@media (prefers-color-scheme: dark)")
    assert f".line {{ stroke: {logo.COLOURS['light']['line']}; }}" in light
    assert f".pupil {{ fill: {logo.COLOURS['light']['pupil']}; }}" in light
    assert f".line {{ stroke: {logo.COLOURS['dark']['line']}; }}" in dark
    assert f".pupil {{ fill: {logo.COLOURS['dark']['pupil']}; }}" in dark


def test_svg_pupil_position_is_the_cell_centre():
    root = ET.fromstring(logo.logo_svg())
    centres = {(c.get("cx"), c.get("cy")) for c in root.findall(f"{SVG}circle")}
    # Row 2, columns 8 and 13 (the `●` of both right eyes).
    assert centres == {("108", "66"), ("168", "66")}


def test_icon_svg():
    root = ET.fromstring(logo.icon_svg())
    assert root.get("width") == "64"
    assert len(root.findall(f"{SVG}circle")) == 2
    assert root.find(f"{SVG}rect").get("rx") == "14"


@pytest.mark.parametrize("name", ["floop.svg", "floop-icon.svg"])
def test_committed_files_match_the_functions(name):
    committed = (REPO / "docs" / "logo" / name).read_text(encoding="utf-8")
    assert committed == logo.logo_files()[name]
