# ABOUTME: The floop logo: lowercase `floop` in box-drawing characters whose joined `oo` are goggles
# ABOUTME: with eyes. Rows, eye states, animation frames, Rich text and the SVG files, as pure data.
from pathlib import Path
from typing import Literal

from rich.text import Text

Size = Literal["full", "mini"]
Theme = Literal["dark", "light"]
Eye = Literal["right", "centre", "left", "shut"]

TEMPLATES: dict[str, tuple[str, ...]] = {
    "full": (
        " ╭╴╷              ",
        "╶┼╴│ ╭───╮╭───╮╭─╮",
        " │ │ │{L}╰╯{R}││ │",
        " ╵ ╰╴╰───╯╰───╯├─╯",
        "               ╵  ",
    ),
    "mini": (
        "╭╴╷ ╭──╮╭──╮╭─╮",
        "┼╴│ │{L}╰╯{R}│├─╯",
        "╵ ╰╴╰──╯╰──╯╵  ",
    ),
}
EYE_ROW = {"full": 2, "mini": 1}
EYES: dict[str, dict[str, str]] = {
    "full": {"right": "  ●", "centre": " ● ", "left": "●  ", "shut": " ─ "},
    "mini": {"right": " ●", "centre": " ●", "left": "● ", "shut": "─ "},
}
STATIC_EYES: tuple[Eye, Eye] = ("right", "right")
FRAMES: tuple[tuple[Eye, Eye, int], ...] = (
    ("right", "right", 2200),
    ("centre", "centre", 500),
    ("left", "left", 900),
    ("centre", "centre", 400),
    ("centre", "shut", 450),
    ("centre", "centre", 600),
    ("right", "right", 2000),
    ("shut", "shut", 140),
)
COLOURS = {
    "dark": {"line": "#2ee6d6", "pupil": "#c39bff"},
    "light": {"line": "#0e8f86", "pupil": "#7a4cf0"},
}

CELL_W, CELL_H, STROKE, PAD, PUPIL_R = 12, 24, 3.2, 6, 5.5
ICON_BACKGROUND = "#0a0f1c"


def logo_rows(size: Size = "full", left: Eye = "right", right: Eye = "right") -> list[str]:
    """The logo's rows with the eyes in the given states; all rows have the same width."""
    inside = EYES[size]
    return [
        row.replace("{L}", inside[left]).replace("{R}", inside[right]) for row in TEMPLATES[size]
    ]


def pupil_cells(size: Size, left: Eye, right: Eye) -> set[tuple[int, int]]:
    """(row, column) of every cell drawn in the pupil colour: `●`, and the `─` of a shut eye."""
    rows = logo_rows(size, left, right)
    return {
        (r, c)
        for r, row in enumerate(rows)
        for c, ch in enumerate(row)
        if _is_pupil(r, c, ch, size)
    }


def _is_pupil(row: int, col: int, ch: str, size: Size) -> bool:
    if ch == "●":
        return True
    if ch != "─" or row != EYE_ROW[size]:
        return False
    start = TEMPLATES[size][row].index("{L}")
    width = len(EYES[size]["shut"])
    right_start = TEMPLATES[size][row].index("{R}") - 3 + width  # `{R}` is 3 chars in the template
    return start <= col < start + width or right_start <= col < right_start + width


def logo_text(
    size: Size = "full", left: Eye = "right", right: Eye = "right", theme: Theme = "dark"
) -> Text:
    """The logo as Rich text: lines in the line colour, pupils in the pupil colour."""
    colours = COLOURS[theme]
    rows = logo_rows(size, left, right)
    text = Text("\n".join(rows), style=colours["line"], no_wrap=True, overflow="crop")
    pupils = pupil_cells(size, left, right)
    width = len(rows[0]) + 1
    for r, c in pupils:
        text.stylize(colours["pupil"], r * width + c, r * width + c + 1)
    return text


# SVG

_ARMS = {
    "─": "lr",
    "│": "ud",
    "┼": "lrud",
    "├": "udr",
    "╴": "l",
    "╶": "r",
    "╵": "u",
    "╷": "d",
}
_CORNERS = {"╭": ("r", "d"), "╮": ("l", "d"), "╰": ("u", "r"), "╯": ("u", "l")}


def _num(value: float) -> str:
    return f"{value:g}"


def _edge(side: str, cx: float, cy: float) -> tuple[float, float]:
    dx, dy = {"l": (-1, 0), "r": (1, 0), "u": (0, -1), "d": (0, 1)}[side]
    return cx + dx * CELL_W / 2, cy + dy * CELL_H / 2


def logo_svg() -> str:
    """The full static logo as SVG text, drawn from the same rows as the terminal logo. One file
    for both themes: light colours by default, dark ones when the viewer prefers dark (a plain
    <img> works everywhere; IntelliJ's Markdown preview cannot show <picture>)."""
    light, dark = COLOURS["light"], COLOURS["dark"]
    rows = logo_rows("full", *STATIC_EYES)
    cols = len(rows[0])
    width = cols * CELL_W + 2 * PAD
    height = len(rows) * CELL_H + 2 * PAD
    segments: list[str] = []
    circles: list[str] = []
    for r, row in enumerate(rows):
        for c, ch in enumerate(row):
            cx = PAD + c * CELL_W + CELL_W / 2
            cy = PAD + r * CELL_H + CELL_H / 2
            if ch in _ARMS:
                for side in _ARMS[ch]:
                    ex, ey = _edge(side, cx, cy)
                    segments.append(f"M{_num(cx)},{_num(cy)} L{_num(ex)},{_num(ey)}")
            elif ch in _CORNERS:
                (ax, ay), (bx, by) = (_edge(s, cx, cy) for s in _CORNERS[ch])
                segments.append(
                    f"M{_num(ax)},{_num(ay)} Q{_num(cx)},{_num(cy)} {_num(bx)},{_num(by)}"
                )
            elif ch == "●":
                circles.append(
                    f'<circle cx="{_num(cx)}" cy="{_num(cy)}" r="{_num(PUPIL_R)}" class="pupil"/>'
                )
    path = " ".join(segments)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{_num(width * 2)}" '
        f'height="{_num(height * 2)}" viewBox="0 0 {_num(width)} {_num(height)}">\n'
        f"<title>floop</title>\n"
        f"<style>\n"
        f".line {{ stroke: {light['line']}; }}\n"
        f".pupil {{ fill: {light['pupil']}; }}\n"
        f"@media (prefers-color-scheme: dark) {{\n"
        f"  .line {{ stroke: {dark['line']}; }}\n"
        f"  .pupil {{ fill: {dark['pupil']}; }}\n"
        f"}}\n"
        f"</style>\n"
        f'<path d="{path}" fill="none" class="line" '
        f'stroke-width="{_num(STROKE)}" stroke-linecap="round"/>\n'
        + "\n".join(circles)
        + "\n</svg>\n"
    )


def icon_svg() -> str:
    """The goggles alone, 64 × 64 on a dark rounded square (the web UI's favicon)."""
    line, pupil = COLOURS["dark"]["line"], COLOURS["dark"]["pupil"]
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">\n'
        "<title>floop</title>\n"
        f'<rect width="64" height="64" rx="14" fill="{ICON_BACKGROUND}"/>\n'
        '<path d="M30,38 V25 a5,5 0 0 0 -5,-5 H11 a5,5 0 0 0 -5,5 V39 a5,5 0 0 0 5,5 H25 '
        "a5,5 0 0 0 5,-5 M30,38 H34 "
        "M34,38 V25 a5,5 0 0 1 5,-5 H53 a5,5 0 0 1 5,5 V39 a5,5 0 0 1 -5,5 H39 "
        f'a5,5 0 0 1 -5,-5" fill="none" stroke="{line}" stroke-width="4"/>\n'
        f'<circle cx="23" cy="32" r="4.5" fill="{pupil}"/>'
        f'<circle cx="51" cy="32" r="4.5" fill="{pupil}"/>\n'
        "</svg>\n"
    )


def logo_files() -> dict[str, str]:
    """File name → content of everything `just logo` writes into docs/logo/."""
    return {
        "floop.svg": logo_svg(),
        "floop-icon.svg": icon_svg(),
    }


def write_logo_files(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, content in logo_files().items():
        (folder / name).write_text(content, encoding="utf-8")


if __name__ == "__main__":
    write_logo_files(Path(__file__).resolve().parents[2] / "docs" / "logo")
