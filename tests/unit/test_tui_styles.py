# ABOUTME: Unit tests for the TUI's palette: the floop theme takes its colours from the logo, and
# ABOUTME: every run status has a style.
import pytest

from floop import logo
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
