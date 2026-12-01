# ABOUTME: Styles the TUI's screens share: the logo palette, the Textual theme built from it, and
# ABOUTME: the colour of each run status (overview rows, the sleep / wake screen).
from textual.theme import Theme

from floop.logo import COLOURS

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
