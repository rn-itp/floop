# ABOUTME: Integration tests for the logo in the TUI (title bar, empty overview, sleep screen) and
# ABOUTME: in `floop --help`, driven with Textual's headless pilot and Typer's CliRunner.
import asyncio
import time
from pathlib import Path

import pytest
from typer.testing import CliRunner

from floop import db, logo
from floop.cli import app as cli_app
from floop.config import load_config
from floop.db import RunRow
from floop.tui.app import FloopApp
from floop.tui.logo_view import LogoView
from floop.tui.sleep_screen import SleepScreen

pytestmark = pytest.mark.integration

SIZE = (130, 32)


def drive(app, steps):
    async def main():
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            await steps(pilot)

    asyncio.run(main())


def add_run(ff_home, status="running"):
    conn = db.open_db(ff_home / "factory.db")
    try:
        now = time.time()
        db.create_run(
            conn,
            RunRow(
                id="r1",
                flow="toy",
                flow_dir=Path("/flows/toy"),
                flow_hash="abc",
                args_json="{}",
                status=status,
                pid=None,
                heartbeat_at=None,
                created_at=now,
                updated_at=now,
                error=None,
                alias="one",
            ),
        )
    finally:
        conn.close()


def test_title_bar_shows_the_mini_logo(ff_home):
    app = FloopApp(load_config(ff_home))

    async def steps(pilot):
        view = app.query_one("#logo", LogoView)
        assert view.logo_size == "mini"
        assert view.region.height == 3
        assert view.rows() == logo.logo_rows("mini", "right", "right")

    drive(app, steps)


def test_empty_overview_shows_the_full_logo_and_hint(ff_home):
    app = FloopApp(load_config(ff_home))

    async def steps(pilot):
        assert app.query_one("#empty").has_class("shown")
        assert app.query_one("#empty-logo", LogoView).rows() == logo.logo_rows("full")
        assert "no runs yet · floop run <flow>" in str(app.query_one("#empty-hint").render())

    drive(app, steps)


def test_overview_with_a_run_has_no_logo_overlay(ff_home):
    add_run(ff_home)
    app = FloopApp(load_config(ff_home))

    async def steps(pilot):
        assert not app.query_one("#empty").has_class("shown")

    drive(app, steps)


def test_a_filter_hiding_runs_does_not_show_the_logo(ff_home):
    add_run(ff_home, status="done")  # not in Needs attention
    app = FloopApp(load_config(ff_home))

    async def steps(pilot):
        assert app.query_one("#runs").row_count == 0
        assert not app.query_one("#empty").has_class("shown")

    drive(app, steps)


def test_sleep_screen_logo_has_shut_eyes_once_the_runs_are_asleep(ff_home):
    add_run(ff_home, status="asleep")  # already settled for a sleep: `floop sleep` finds nothing
    app = FloopApp(load_config(ff_home))

    async def steps(pilot):
        app.push_screen(SleepScreen("sleep", ["r1"]))
        await pilot.pause()
        view = app.screen.query_one("#sleep-logo", LogoView)
        assert view.rows() == logo.logo_rows("full", "shut", "shut")

    drive(app, steps)


def test_sleep_screen_eye_rule():
    assert SleepScreen("sleep", []).eyes(settled=False) == ("centre", "centre")
    assert SleepScreen("sleep", []).eyes(settled=True) == ("shut", "shut")
    assert SleepScreen("wake", []).eyes(settled=False) == ("shut", "shut")
    assert SleepScreen("wake", []).eyes(settled=True) == ("centre", "centre")


def test_title_logo_animates_and_stops_its_timer_on_unmount(ff_home):
    app = FloopApp(load_config(ff_home))

    async def steps(pilot):
        view = app.query_one("#logo", LogoView)
        first = view.frame
        assert view.timer is not None
        # Frame 0 lasts 2200 ms, then the logo moves on to the next.
        await pilot.pause(2.4)
        assert view.frame != first
        assert view.eyes == ("centre", "centre")
        await view.remove()
        assert view.timer is None

    drive(app, steps)


def test_help_starts_with_the_logo():
    result = CliRunner().invoke(cli_app, ["--help"], env={"NO_COLOR": "1"})
    assert result.exit_code == 0
    assert result.output.splitlines()[:5] == logo.logo_rows("full")
    assert "Usage" in result.output


def test_subcommand_help_has_no_logo(ff_home):
    result = CliRunner().invoke(
        cli_app, ["run", "--help"], env={"NO_COLOR": "1", "FLOOP_HOME": str(ff_home)}
    )
    assert result.exit_code == 0
    assert "╭╴╷" not in result.output
