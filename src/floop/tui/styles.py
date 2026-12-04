# ABOUTME: Styles the TUI's screens share: the logo palette, the Textual theme built from it, the
# ABOUTME: colour of each run status (overview rows, the sleep / wake screen) and a styled track.
from collections.abc import Sequence

from rich.text import Text
from textual.theme import Theme

from floop.logo import COLOURS
from floop.progress import CONNECTOR, MAX_CONNECTED, NOT_REACHED, status_mark, track_cells

LINE = COLOURS["dark"]["line"]
PUPIL = COLOURS["dark"]["pupil"]
BACKGROUND = "#0a0f1c"
PANEL = "#111a2c"
SURFACE = "#0d1322"
TEXT = "#d8e1ee"
DIM_TEXT = "#6b7a90"
LINE_DIM = "#1d4f55"
FOCUS_BORDER = "#2a8f8a"
SELECTED_ROW = "#241c3d"
FAILED = "#ff7a85"
DONE = "#5fd49a"
ASLEEP = "#7d8fbf"
LINK = "#6cb6ff"

THEME = Theme(
    name="floop",
    primary=LINE,
    secondary=PUPIL,
    accent=PUPIL,
    background=BACKGROUND,
    surface=SURFACE,
    panel=PANEL,
    foreground=TEXT,
    error=FAILED,
    success=DONE,
    dark=True,
    variables={
        "text-muted": DIM_TEXT,
        "line-dim": LINE_DIM,
        "focus-border": FOCUS_BORDER,
        "selected-row": SELECTED_ROW,
    },
)

STATUS_STYLES = {
    "waiting": f"bold {PUPIL}",
    "running": LINE,
    "failed": FAILED,
    "dead": f"dim {FAILED}",
    "done": DONE,
    "asleep": ASLEEP,
}

MARK_STYLES = {
    "✓": DONE,
    NOT_REACHED: LINE_DIM,
    "✗": FAILED,
    "●": STATUS_STYLES["waiting"],
    "▶": STATUS_STYLES["running"],
    "z": STATUS_STYLES["asleep"],
}
"""A track mark's style when it is not the run status's mark."""


def styled_track(marks: Sequence[str], status: str) -> Text:
    """The track (`progress.track_text`) coloured: the run status's mark in its status style,
    the other marks as `MARK_STYLES` says; a connector after `✓` in the line colour, the others
    dim."""
    own_mark = status_mark(status)
    cells = track_cells(list(marks), status)
    text = Text()
    for i, mark in enumerate(cells):
        if i and len(cells) <= MAX_CONNECTED:
            text.append(CONNECTOR, style=LINE if cells[i - 1] == "✓" else LINE_DIM)
        style = STATUS_STYLES[status] if mark == own_mark else MARK_STYLES.get(mark, "")
        text.append(mark, style=style)
    return text
