# ABOUTME: Unit tests for the TUI's palette: the floop theme takes its colours from the logo, and
# ABOUTME: every run status has a style.
import pytest

from floop import logo, progress
from floop.overview import STATUS_ORDER
from floop.tui import styles

pytestmark = pytest.mark.unit


def test_theme_takes_primary_and_secondary_from_the_logo():
    assert styles.THEME.name == "floop"
    assert styles.THEME.dark
    assert styles.THEME.primary == logo.COLOURS["dark"]["line"]
    assert styles.THEME.secondary == logo.COLOURS["dark"]["pupil"]
    assert styles.THEME.accent == logo.COLOURS["dark"]["pupil"]


def test_every_status_has_a_style():
    for status in (*STATUS_ORDER, "dead"):
        assert styles.STATUS_STYLES[status]


def test_waiting_is_the_pupil_colour_and_running_the_line_colour():
    assert styles.STATUS_STYLES["waiting"] == f"bold {logo.COLOURS['dark']['pupil']}"
    assert styles.STATUS_STYLES["running"] == logo.COLOURS["dark"]["line"]


def spans(text):
    """(text, style) of each span of a styled Text."""
    return [(text.plain[s.start : s.end], str(s.style)) for s in text.spans]


def test_a_track_joins_its_marks_bright_after_done_and_dim_otherwise():
    text = styles.styled_track(["✓", "✓", "▶", "·"], "running")
    assert spans(text) == [
        ("✓", styles.DONE),
        ("─", styles.LINE),
        ("✓", styles.DONE),
        ("─", styles.LINE),
        ("▶", styles.STATUS_STYLES["running"]),
        ("─", styles.LINE_DIM),
        ("·", styles.LINE_DIM),
    ]


def test_the_status_mark_takes_the_run_status_style():
    text = styles.styled_track(["✓", "✗"], "dead")
    assert spans(text)[-1] == ("✗", styles.STATUS_STYLES["dead"])
    text = styles.styled_track(["●", "·"], "waiting")
    assert spans(text)[0] == ("●", styles.STATUS_STYLES["waiting"])


def test_a_failed_step_in_a_running_run_is_in_the_failed_colour():
    text = styles.styled_track(["✗", "▶"], "running")
    assert spans(text)[0] == ("✗", styles.FAILED)


def test_a_long_track_has_no_connectors():
    text = styles.styled_track(["✓"] * 6 + ["z"], "asleep")
    assert text.plain == "✓✓✓✓✓✓z"
    assert spans(text)[-1] == ("z", styles.STATUS_STYLES["asleep"])


def test_a_track_over_twelve_marks_styles_its_cells():
    text = styles.styled_track(["✓"] * 20 + ["▶"] + ["·"] * 13, "running")
    assert text.plain == "✓" * 6 + "▶" + "·" * 5
    assert spans(text)[6] == ("▶", styles.STATUS_STYLES["running"])
    assert spans(text)[7] == ("·", styles.LINE_DIM)


@pytest.mark.parametrize(
    "marks", [["✓", "✓", "▶", "·"], ["✓"] * 6 + ["▶"], ["✓"] * 20 + ["✗", "▶"] + ["·"] * 12]
)
def test_a_styled_track_reads_as_the_plain_track(marks):
    assert styles.styled_track(marks, "running").plain == progress.track_text(marks, "running")
