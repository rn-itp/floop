# ABOUTME: E2E tests for sleep and wake in `floop tui` (headless pilot, real FLOOP_HOME, toy runs):
# ABOUTME: Z and W with their progress screen, the keys shown, and r on an asleep run.
import shutil

import pytest

from floop.logo import logo_rows
from floop.tui.sleep_screen import SleepScreen

from ..conftest import EXAMPLES, only_flows, wait_for
from .cli_support import row_pid, run_id_of
from .tui_support import drive, make_app, rename_table, stored_status, wait_until

pytestmark = pytest.mark.e2e


def text_of(app, selector) -> str:
    return str(app.screen.query_one(selector).content)


@pytest.fixture
def running(ff, ff_home, background):
    """A detached toy run, busy in its steps for a while."""
    run_id = run_id_of(
        ff("run", "toy", "--alias", "busy", "--sleep", "8", "--rounds", "3", "--detach")
    )
    background.append(row_pid(ff_home, run_id))
    return run_id


def test_z_puts_the_running_runs_to_sleep_and_w_wakes_them(ff_home, running, background):
    app = make_app(ff_home)

    async def steps(pilot):
        assert "Z sleep all" in text_of(app, "#keys")
        assert "W wake all" not in text_of(app, "#keys")
        await pilot.press("Z")
        await wait_until(pilot, lambda: app.screen.id == "confirm")
        assert "Put 1 running run to sleep?" in text_of(app, "#message")
        await pilot.press("enter")
        await wait_until(pilot, lambda: app.screen.id == "sleep")
        assert "busy" in text_of(app, "#sleep-runs")
        await wait_until(
            pilot,
            lambda: "All runs asleep: safe to close the lid" in text_of(app, "#sleep-end"),
            timeout=30,
        )
        bar = app.screen.query_one("#sleep-progress")
        assert (bar.progress, bar.total) == (1, 1)
        # Settled: the logo's eyes are shut.
        assert app.screen.query_one("#sleep-logo").rows() == logo_rows("full", "shut", "shut")
        assert "asleep" in text_of(app, "#sleep-runs")
        assert stored_status(ff_home, running) == "asleep"
        await pilot.press("escape")
        await wait_until(pilot, lambda: "W wake all" in text_of(app, "#keys"))
        assert "z 1 asleep" in text_of(app, "#counts")
        await pilot.press("W")
        await wait_until(pilot, lambda: app.screen.id == "confirm")
        assert "Wake 1 asleep run?" in text_of(app, "#message")
        await pilot.press("enter")
        await wait_until(pilot, lambda: app.screen.id == "sleep")
        await wait_until(pilot, lambda: "All runs awake" in text_of(app, "#sleep-end"))
        # Settled: the eyes are open again (centre).
        assert app.screen.query_one("#sleep-logo").rows() == logo_rows("full", "centre", "centre")
        assert stored_status(ff_home, running) != "asleep"
        background.append(row_pid(ff_home, running))

    drive(app, steps)
    wait_for(lambda: stored_status(ff_home, running) == "waiting", 60)


def test_z_puts_only_the_selected_run_to_sleep(ff, ff_home, running, background):
    other = run_id_of(
        ff("run", "toy", "--alias", "other", "--sleep", "8", "--rounds", "3", "--detach")
    )
    background.append(row_pid(ff_home, other))
    wait_for(lambda: stored_status(ff_home, running) == "running")
    wait_for(lambda: stored_status(ff_home, other) == "running")
    app = make_app(ff_home)

    async def steps(pilot):
        table = app.screen.query_one("#runs")
        await pilot.press("right")
        table.move_cursor(row=table.get_row_index(running))
        await wait_until(pilot, lambda: "z sleep" in text_of(app, "#keys"))
        await pilot.press("z")
        await wait_until(pilot, lambda: app.screen.id == "confirm")
        assert "Put busy" in text_of(app, "#message")
        await pilot.press("enter")
        await wait_until(pilot, lambda: app.screen.id == "sleep")
        assert "busy" in text_of(app, "#sleep-runs")
        assert "other" not in text_of(app, "#sleep-runs")
        await wait_until(
            pilot, lambda: "busy is asleep: r wakes it" in text_of(app, "#sleep-end"), timeout=30
        )
        assert stored_status(ff_home, running) == "asleep"
        assert stored_status(ff_home, other) == "running"
        await pilot.press("escape")
        await wait_until(pilot, lambda: "r wake" in text_of(app, "#keys"))
        assert "z sleep" not in text_of(app, "#keys")
        await pilot.press("z")
        await pilot.pause()
        assert app.screen.id != "confirm"
        assert any("busy is asleep, not running" in n.message for n in app._notifications)

    drive(app, steps)


def test_r_wakes_an_asleep_run(ff, ff_home, running, background):
    wait_for(lambda: stored_status(ff_home, running) == "running")
    ff("sleep")
    app = make_app(ff_home)

    async def steps(pilot):
        assert "r wake" in text_of(app, "#keys") and "r resume" not in text_of(app, "#keys")
        await pilot.press("r")
        await wait_until(pilot, lambda: app.screen.id == "confirm")
        assert "Wake busy" in text_of(app, "#message")
        await pilot.press("enter")
        await wait_until(pilot, lambda: stored_status(ff_home, running) != "asleep")
        background.append(row_pid(ff_home, running))

    drive(app, steps)


def test_z_with_nothing_running_says_so(ff, ff_home):
    run_id_of(ff("run", "toy", "--rounds", "1", "--alias", "gated"))
    app = make_app(ff_home)

    async def steps(pilot):
        assert "Z sleep all" not in text_of(app, "#keys")
        await pilot.press("Z")
        await pilot.pause()
        assert app.screen.id != "confirm"
        assert any("no running runs" in n.message for n in app._notifications)

    drive(app, steps)


def test_a_database_error_on_the_sleep_screen_shows_a_notice(ff, ff_home):
    gated = run_id_of(ff("run", "toy", "--rounds", "1", "--alias", "gated"))
    app = make_app(ff_home)

    async def steps(pilot):
        app.push_screen(SleepScreen("sleep", [gated]))
        await wait_until(pilot, lambda: app.screen.id == "sleep")
        rename_table(ff_home, "runs", "runs_away")
        try:
            await wait_until(pilot, lambda: any("stale" in n.message for n in app._notifications))
            assert app.screen.id == "sleep"
        finally:
            rename_table(ff_home, "runs_away", "runs")

    drive(app, steps)


def test_r_on_an_asleep_run_with_a_changed_flow_asks_then_wakes_it(
    ff, ff_home, tmp_path, background
):
    flows = tmp_path / "my-flows"
    shutil.copytree(EXAMPLES / "toy", flows / "toy")
    (ff_home / "config.toml").write_text("")
    only_flows(ff_home, flows)
    run_id = run_id_of(
        ff("run", "toy", "--alias", "busy", "--sleep", "8", "--rounds", "3", "--detach")
    )
    background.append(row_pid(ff_home, run_id))
    wait_for(lambda: stored_status(ff_home, run_id) == "running")
    ff("sleep")
    with (flows / "toy" / "flow.py").open("a") as f:
        f.write("# changed\n")
    app = make_app(ff_home)

    async def steps(pilot):
        await pilot.press("r")
        await wait_until(pilot, lambda: app.screen.id == "confirm")
        assert "Wake busy" in text_of(app, "#message")
        await pilot.press("enter")
        await wait_until(
            pilot,
            lambda: (
                "Flow toy changed" in text_of(app, "#message")
                if app.screen.id == "confirm"
                else False
            ),
        )
        await pilot.press("enter")
        await wait_until(pilot, lambda: stored_status(ff_home, run_id) != "asleep")
        background.append(row_pid(ff_home, run_id))

    drive(app, steps)
