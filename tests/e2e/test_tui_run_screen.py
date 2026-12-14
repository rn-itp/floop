# ABOUTME: E2E tests for `floop tui`'s run screen, driven by Textual's headless pilot on a real
# ABOUTME: FLOOP_HOME with toy runs: the graph, a node's tabs and rounds, live logs, actions.
import asyncio
import shutil
import sys

import pytest
from rich.color import Color
from textual.content import Content

from floop import db
from floop.flow_hash import flow_hash
from floop.tui import styles

from ..conftest import EXAMPLES, wait_for
from .cli_support import row_pid, run_id_of
from .tui_support import (
    SIZE,
    drive,
    make_app,
    notifications,
    rename_table,
    stored_status,
    wait_until,
)

pytestmark = pytest.mark.e2e


def open_run(app, run_id):
    """Put the overview cursor on `run_id` (All runs tab) and press enter."""

    async def go(pilot):
        await pilot.press("right")
        table = app.screen.query_one("#runs")
        table.move_cursor(row=table.get_row_index(run_id))
        await pilot.press("enter")
        await wait_until(pilot, lambda: app.screen.id == "run")

    return go


def graph_nodes(app) -> list[str]:
    graph = app.screen.query_one("#graph")
    return [o.id for o in graph.options if o.id and not o.disabled]


def dim_nodes(app) -> list[str]:
    graph = app.screen.query_one("#graph")
    return [
        o.id
        for o in graph.options
        if o.id and not o.disabled and getattr(o.prompt, "style", "") == "dim"
    ]


def selected_node(app) -> str:
    graph = app.screen.query_one("#graph")
    return graph.get_option_at_index(graph.highlighted).id


def text_of(app, selector) -> str:
    return str(app.screen.query_one(selector).content)


def panel_title(app) -> str:
    """The details pane's title as shown, markup stripped."""
    return Content.from_markup(app.screen.query_one("#panel").border_title).plain


def panel_text(app) -> str:
    log = app.screen.query_one("#content")
    return "\n".join(log.lines)


@pytest.fixture
def waiting(ff):
    return run_id_of(ff("run", "toy", "--rounds", "2", "--alias", "gate-me"))


def test_enter_opens_the_run_screen_and_esc_goes_back(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        header = text_of(app, "#header")
        assert "gate-me" in header and "toy" in header and "waiting" in header
        await pilot.press("escape")
        assert app.screen.id != "run"
        assert app.screen.query_one("#runs")

    drive(app, steps)


def test_the_graph_and_timeline_cursors_are_purple(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        for pane in ("#graph", "#timeline"):  # the graph has the focus, the timeline not
            cursor = app.screen.query_one(pane).get_component_rich_style(
                "option-list--option-highlighted"
            )
            assert cursor.bgcolor == Color.parse(styles.SELECTED_ROW)

    drive(app, steps)


def test_the_header_shows_the_runs_track_at_its_right_end(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        track = app.screen.query_one("#header-track")
        assert track.content.plain == "✓─✓─●"
        right = app.screen.query_one("#header-keys")
        assert track.region.right <= right.region.x
        assert right.region.right <= app.size.width

    drive(app, steps)


def test_the_track_of_a_flow_that_cannot_load_follows_new_steps(ff_home, waiting):
    conn = db.open_db(ff_home / "factory.db")
    conn.execute("UPDATE runs SET flow_dir = ? WHERE id = ?", (str(ff_home / "gone"), waiting))
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        track = app.screen.query_one("#header-track")
        before = len(track.content.plain)
        db.step_started(conn, waiting, "extra")
        await wait_until(pilot, lambda: len(track.content.plain) > before)

    try:
        drive(app, steps)
    finally:
        conn.close()


SECOND_BUILD_FAILS = """

_build = build
_builds = 0


def build(ctx):
    global _builds
    _builds += 1
    if _builds > 1:
        raise RuntimeError("second build")
    return _build(ctx)
"""


def test_the_track_follows_new_steps_when_the_flow_graph_fails_after_the_drawing(
    ff_home, waiting, tmp_path
):
    # The run screen builds the flow twice: once to draw it, once for its graph.
    flow_dir = tmp_path / "toy_second_build_fails"
    shutil.copytree(EXAMPLES / "toy", flow_dir)
    with (flow_dir / "flow.py").open("a") as source:
        source.write(SECOND_BUILD_FAILS)
    conn = db.open_db(ff_home / "factory.db")
    conn.execute("UPDATE runs SET flow_dir = ? WHERE id = ?", (str(flow_dir), waiting))
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        track = app.screen.query_one("#header-track")
        before = len(track.content.plain)
        db.step_started(conn, waiting, "extra")
        await wait_until(pilot, lambda: len(track.content.plain) > before)

    try:
        drive(app, steps)
    finally:
        conn.close()


def test_the_header_text_and_the_track_fit_at_104_columns(ff, ff_home):
    alias = "a-long-alias-for-this-toy-run"
    run_id = run_id_of(ff("run", "toy", "--rounds", "2", "--alias", alias))
    app = make_app(ff_home)

    async def main():
        async with app.run_test(size=(104, SIZE[1])) as pilot:
            await pilot.pause()
            await open_run(app, run_id)(pilot)
            header = app.screen.query_one("#header")
            track = app.screen.query_one("#header-track")
            assert alias in text_of(app, "#header")
            assert header.region.width >= len(text_of(app, "#header")) + 2
            assert track.content.plain == "✓─✓─●"
            assert track.region.width > 0 and track.region.right <= 104

    asyncio.run(main())


def test_the_graph_lists_the_flows_nodes_and_starts_on_the_gate(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        assert graph_nodes(app) == ["__run__", "start", "step", "human_check"]
        assert selected_node(app) == "human_check"
        assert dim_nodes(app) == []
        assert text_of(app, "#tabs").split()[0] == "[gate]"
        await wait_until(pilot, lambda: "Toy flow at round 2." in panel_text(app))

    drive(app, steps)


def test_state_and_files_tabs_show_what_a_round_wrote(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        await pilot.press("up")
        assert selected_node(app) == "step"
        assert panel_title(app).startswith("step - Round 2 of 2")
        await pilot.press("right")  # to the details
        await pilot.press("right")  # commands → state
        await wait_until(pilot, lambda: "round" in panel_text(app))
        assert "2" in panel_text(app)
        await pilot.press("right")  # files
        await wait_until(pilot, lambda: "artifacts/count-r2.txt" in panel_text(app))
        await pilot.press("[")
        assert panel_title(app).startswith("step - Round 1 of 2")
        await wait_until(pilot, lambda: "artifacts/count-r1.txt" in panel_text(app))

    drive(app, steps)


def test_the_panel_title_names_the_round_when_there_are_several(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        assert panel_title(app) == "human_check"  # one round
        await pilot.press("up")  # step ran twice
        assert panel_title(app) == "step - Round 2 of 2  [ ] round"
        await pilot.press("[")
        assert panel_title(app) == "step - Round 1 of 2  [ ] round"
        await pilot.press("up", "up")  # past start (one round) to ◆ run
        assert panel_title(app) == "run"

    drive(app, steps)


def test_the_commands_tab_lists_a_nodes_commands(ff, ff_home, workdir):
    run_id = run_id_of(
        ff(
            "run",
            "toy-branches",
            "--command",
            "echo hello-from-left",
            "--workspace",
            str(workdir),
            "--items",
            "1",
        )
    )
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, run_id)(pilot)
        graph = app.screen.query_one("#graph")
        graph.highlighted = next(i for i, o in enumerate(graph.options) if o.id == "left")
        await pilot.pause()
        assert text_of(app, "#tabs").split()[0] == "[commands]"
        await wait_until(pilot, lambda: "echo hello-from-left" in panel_text(app))
        await pilot.press("enter")  # to the details
        await pilot.press("enter")  # expand the command's output
        await wait_until(pilot, lambda: "hello-from-left" in panel_text(app).split("$")[-1])

    drive(app, steps)


def test_a_failed_run_starts_on_the_failed_node_and_shows_the_error(ff, ff_home):
    run_id = run_id_of(ff("run", "toy", "--fail-at", "1", check=False))
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, run_id)(pilot)
        assert selected_node(app) == "step"
        await wait_until(pilot, lambda: "toy failure" in panel_text(app))
        assert dim_nodes(app) == ["human_check"]

    drive(app, steps)


def test_the_run_log_follows_a_detached_run(ff, ff_home):
    run_id = run_id_of(
        ff("run", "toy", "--rounds", "4", "--sleep", "1", "--alias", "slow", "--detach")
    )
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, run_id)(pilot)
        graph = app.screen.query_one("#graph")
        graph.highlighted = 0
        await pilot.pause()
        assert text_of(app, "#tabs").split()[0] == "[log]"
        await wait_until(pilot, lambda: "--- " in panel_text(app))
        await wait_until(pilot, lambda: "gate: Toy flow at round 4." in panel_text(app), timeout=30)

    drive(app, steps)


def test_answer_from_the_run_screen(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        await pilot.press("a")
        await wait_until(pilot, lambda: app.screen.id == "answer")
        await pilot.press("enter")
        await wait_until(pilot, lambda: stored_status(ff_home, waiting) == "done")

    drive(app, steps)


def test_delete_from_the_run_screen_goes_back_to_the_overview(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        await pilot.press("d")
        await wait_until(pilot, lambda: app.screen.id == "confirm")
        await pilot.press("enter")
        await wait_until(pilot, lambda: app.screen.id != "run" and app.screen.id != "confirm")
        await wait_until(pilot, lambda: stored_status(ff_home, waiting) is None)

    drive(app, steps)


def test_z_on_the_run_screen_puts_that_run_to_sleep_and_Z_does_nothing(ff, ff_home, background):
    run_id = run_id_of(
        ff("run", "toy", "--alias", "busy", "--sleep", "8", "--rounds", "3", "--detach")
    )
    background.append(row_pid(ff_home, run_id))
    wait_for(lambda: stored_status(ff_home, run_id) == "running")
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, run_id)(pilot)
        await wait_until(pilot, lambda: "z sleep" in keys_text(app, "#run-keys"))
        await pilot.press("Z")
        await pilot.pause()
        assert app.screen.id == "run"
        await pilot.press("z")
        await wait_until(pilot, lambda: app.screen.id == "confirm")
        await pilot.press("enter")
        await wait_until(pilot, lambda: app.screen.id == "sleep")
        await wait_until(
            pilot, lambda: "busy is asleep: r wakes it" in text_of(app, "#sleep-end"), timeout=30
        )
        await pilot.press("escape")
        await wait_until(pilot, lambda: app.screen.id == "run")
        await wait_until(pilot, lambda: "r wake" in keys_text(app, "#run-keys"))
        assert "z sleep" not in keys_text(app, "#run-keys")

    drive(app, steps)


def test_g_writes_the_graph_page_with_the_node_highlighted(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        await pilot.press("g")
        page = ff_home / "graphs" / f"{waiting}.html"
        await wait_until(pilot, page.exists)
        assert "class human_check current" in page.read_text()
        assert (page.parent / "mermaid.min.js").is_file()

    drive(app, steps)


def test_w_opens_the_next_waiting_runs_screen(ff, ff_home, waiting):
    other = run_id_of(ff("run", "toy", "--rounds", "1", "--alias", "other"))
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        await pilot.press("w")
        await wait_until(pilot, lambda: "other" in text_of(app, "#header"))
        await pilot.press("escape")
        assert app.screen.query_one("#runs")
        assert other

    drive(app, steps)


def keys_text(app, selector) -> str:
    return str(app.screen.query_one(selector).content)


def test_the_run_keys_show_only_what_applies(ff, ff_home, waiting):
    done = run_id_of(ff("run", "toy", "--rounds", "1", "--alias", "finished"))
    ff("respond", done, "--set", "decision=approve")
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        keys = keys_text(app, "#run-keys")
        assert "a answer" in keys and "r resume" not in keys and "d delete" in keys
        assert "z sleep" not in keys
        assert "→ details" in keys
        assert "[ ] round" not in keys  # human_check ran once
        assert "enter" not in keys  # the gate tab has no commands to expand
        await pilot.press("up")  # step ran twice
        assert "[ ] round" in keys_text(app, "#run-keys")
        await pilot.press("escape")
        await open_run(app, done)(pilot)
        keys = keys_text(app, "#run-keys")
        assert "a answer" not in keys and "r resume" not in keys

    drive(app, steps)


def test_enter_is_offered_where_there_are_commands(ff, ff_home, workdir):
    run_id = run_id_of(
        ff("run", "toy-branches", "--command", "echo hi", "--workspace", str(workdir))
    )
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, run_id)(pilot)
        graph = app.screen.query_one("#graph")
        graph.highlighted = next(i for i, o in enumerate(graph.options) if o.id == "left")
        await pilot.pause()
        assert "enter" not in keys_text(app, "#run-keys")  # the graph: enter goes to the details
        await pilot.press("right")
        assert "enter expand" in keys_text(app, "#run-keys")
        await pilot.press("right")  # state: nothing to expand
        assert "enter" not in keys_text(app, "#run-keys")

    drive(app, steps)


def highlight_node(app, node) -> None:
    graph = app.screen.query_one("#graph")
    graph.highlighted = next(i for i, o in enumerate(graph.options) if o.id == node)


def test_the_state_tab_follows_the_execution_while_it_runs(ff, ff_home):
    run_id = run_id_of(ff("run", "toy", "--rounds", "1", "--sleep", "4", "--detach"))
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, run_id)(pilot)
        await wait_until(pilot, lambda: any(s.node == "step" for s in app.screen.steps))
        highlight_node(app, "step")
        await pilot.pause()
        assert panel_title(app) == "step" and text_of(app, "#title").startswith("●")
        await pilot.press("right")  # to the details
        await pilot.press("right")  # commands → state
        assert "[state]" in text_of(app, "#tabs")
        await wait_until(pilot, lambda: "nothing written yet" in panel_text(app))
        await wait_until(
            pilot, lambda: "count-r1.txt" in panel_text(app), explain=lambda: panel_text(app)
        )

    drive(app, steps)


def test_the_gate_tab_shows_the_message_of_the_gate_that_waits_now(ff, ff_home):
    run_id = run_id_of(ff("run", "toy", "--rounds", "1", "--alias", "again"))
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, run_id)(pilot)
        await wait_until(pilot, lambda: "Toy flow at round 1." in panel_text(app))
        ff("respond", run_id, "--set", "decision=reject")
        await wait_until(
            pilot,
            lambda: "Toy flow at round 2." in panel_text(app),
            explain=lambda: panel_text(app),
        )

    drive(app, steps)


def test_g_with_a_missing_opener_says_so(ff_home, waiting):
    config = ff_home / "config.toml"
    config.write_text(config.read_text().replace('opener = "true"', 'opener = "/no/such/opener"'))
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        await pilot.press("g")
        await wait_until(
            pilot, lambda: any("/no/such/opener failed" in n for n in notifications(app))
        )
        assert app.screen.id == "run"

    drive(app, steps)


def test_a_database_error_on_the_run_screen_shows_a_notice(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        rename_table(ff_home, "commands", "commands_away")
        try:
            await wait_until(pilot, lambda: any("stale" in n for n in notifications(app)))
            assert app.screen.id == "run"
        finally:
            rename_table(ff_home, "commands_away", "commands")

    drive(app, steps)


def timeline_texts(app) -> list[str]:
    return [str(o.prompt) for o in app.screen.query_one("#timeline").options]


def test_t_flips_the_left_pane_to_the_timeline_with_the_next_line(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        assert app.screen.query_one("#graph").display
        assert not app.screen.query_one("#timeline").display
        await pilot.press("t")
        assert app.screen.query_one("#timeline").display
        assert not app.screen.query_one("#graph").display
        texts = timeline_texts(app)
        assert [t.split()[0] for t in texts[:2]] == ["start", "step"]
        assert texts[-1].strip().startswith("next: ")
        assert "t graph" in keys_text(app, "#run-keys")
        await pilot.press("t")
        assert app.screen.query_one("#graph").display

    drive(app, steps)


def test_t_on_a_node_without_a_timeline_line_goes_to_the_last_execution(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        highlight_node(app, "__run__")
        await pilot.pause()
        await pilot.press("t")
        widget = app.screen.query_one("#timeline")
        executions = [o.id for o in widget.options if o.id]
        assert widget.get_option_at_index(widget.highlighted).id == executions[-1]

    drive(app, steps)


def test_a_timeline_line_selects_its_node_and_round(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        await pilot.press("t")
        widget = app.screen.query_one("#timeline")
        first_step = next(i for i, o in enumerate(widget.options) if o.id == "step#1")
        widget.highlighted = first_step
        await pilot.pause()
        assert app.screen.node == "step"
        assert panel_title(app).startswith("step - Round 1 of 2")
        later = next(i for i, o in enumerate(widget.options) if o.id == "step#2")
        widget.highlighted = later
        await pilot.pause()
        assert panel_title(app).startswith("step - Round 2 of 2")
        await pilot.press("t")
        assert selected_node(app) == "step"

    drive(app, steps)


def script(path, body: str):
    """A real command: a Python script that writes what it got to files next to it."""
    path.write_text(f"#!{sys.executable}\nimport os, sys\n{body}")
    path.chmod(0o755)
    return path


def use_opener(ff_home, opener) -> None:
    config = ff_home / "config.toml"
    config.write_text(config.read_text().replace('opener = "true"', f'opener = "{opener}"'))


def opener_script(tmp_path, ff_home):
    out = tmp_path / "opened.txt"
    opener = script(tmp_path / "opener.py", f"open({str(out)!r}, 'a').write(sys.argv[1] + '\\n')\n")
    use_opener(ff_home, opener)
    return out


def goto_tab(app, name):
    async def go(pilot):
        for _ in range(8):
            if f"[{name}]" in text_of(app, "#tabs"):
                return
            await pilot.press("right")
        raise AssertionError(f"no {name} tab: {text_of(app, '#tabs')}")

    return go


def test_o_on_the_run_files_opens_an_html_artifact_with_the_opener(ff_home, waiting, tmp_path):
    out = opener_script(tmp_path, ff_home)
    run_dir = ff_home / "runs" / waiting
    page = run_dir / "artifacts" / "page-r2.html"
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        await pilot.press("up", "up")  # human_check, step... then the run entry
        await pilot.press("up")
        assert selected_node(app) == "__run__"
        await pilot.press("right")  # to the details
        await pilot.press("right")  # files
        await wait_until(pilot, lambda: "page-r2.html" in panel_text(app))
        assert "o open" in keys_text(app, "#run-keys")
        await pilot.press("o")
        picker = app.screen
        assert picker.id == "picker"
        names = [str(o.prompt) for o in picker.query_one("#picker-files").options]
        assert any("artifacts/count-r1.txt" in n for n in names)
        index = next(i for i, n in enumerate(names) if "page-r2.html" in n)
        picker.query_one("#picker-files").highlighted = index
        await pilot.press("enter")
        await wait_until(pilot, out.exists)
        assert out.read_text().strip() == str(page)
        assert app.screen.id == "run"

    drive(app, steps)


def test_the_keys_line_offers_o_only_where_there_are_files(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        await wait_until(pilot, lambda: "Toy flow at round 2." in panel_text(app))
        assert "o open" in keys_text(app, "#run-keys")  # the gate tab, with artifacts
        await pilot.press("up")  # step
        await pilot.press("right")  # to the details
        await pilot.press("right")  # state
        assert "[state]" in text_of(app, "#tabs")
        assert "o open" not in keys_text(app, "#run-keys")
        await pilot.press("o")
        assert app.screen.id == "run"
        await pilot.press("right")  # files
        await wait_until(pilot, lambda: "artifacts/count-r2.txt" in panel_text(app))
        assert "o open" in keys_text(app, "#run-keys")

    drive(app, steps)


def test_esc_closes_the_file_picker(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        await wait_until(pilot, lambda: "Toy flow at round 2." in panel_text(app))
        await pilot.press("o")
        assert app.screen.id == "picker"
        await pilot.press("escape")
        assert app.screen.id == "run"

    drive(app, steps)


def test_the_gate_form_ctrl_o_opens_the_page_first(ff_home, waiting, tmp_path):
    out = opener_script(tmp_path, ff_home)
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        await pilot.press("a")
        await wait_until(pilot, lambda: app.screen.id == "answer")
        assert "Open file: ctrl+o" in str(app.screen.query_one(".hint").content)
        await pilot.press("ctrl+o")
        assert app.screen.id == "picker"
        await pilot.press("enter")
        await wait_until(pilot, out.exists)
        assert out.read_text().strip().endswith("artifacts/page-r2.html")
        assert app.screen.id == "answer"

    drive(app, steps)


def test_a_file_that_is_gone_is_a_notification(ff_home, waiting, tmp_path):
    opener_out = opener_script(tmp_path, ff_home)
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        await wait_until(pilot, lambda: "Toy flow at round 2." in panel_text(app))
        await pilot.press("o")
        (ff_home / "runs" / waiting / "artifacts" / "page-r2.html").unlink()
        await pilot.press("enter")
        await wait_until(
            pilot, lambda: any("page-r2.html does not exist" in n for n in notifications(app))
        )
        assert not opener_out.exists()

    drive(app, steps)


def test_a_failing_opener_shows_its_stderr(ff_home, waiting, tmp_path):
    opener = script(
        tmp_path / "bad-opener.py", "sys.stderr.write('no display here\\n')\nsys.exit(3)\n"
    )
    use_opener(ff_home, opener)
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        await wait_until(pilot, lambda: "Toy flow at round 2." in panel_text(app))
        await pilot.press("o", "enter")
        await wait_until(pilot, lambda: any("no display here" in n for n in notifications(app)))

    drive(app, steps)


def focused_id(app) -> str | None:
    return app.screen.focused.id if app.screen.focused else None


def test_the_graph_has_the_focus_and_right_or_enter_moves_it_to_the_details(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        assert focused_id(app) == "graph"
        assert "→ details" in keys_text(app, "#run-keys")
        assert "←/→ tab" not in keys_text(app, "#run-keys")
        await pilot.press("left")  # nothing left of the graph
        assert focused_id(app) == "graph" and "[gate]" in text_of(app, "#tabs")
        await pilot.press("right")
        assert focused_id(app) == "content"
        assert "[gate]" in text_of(app, "#tabs")  # the focus moved, the tab did not
        keys = keys_text(app, "#run-keys")
        assert "←/→ tab" in keys and "esc graph" in keys and "↑/↓ node" not in keys
        await pilot.press("up", "up")  # scrolls the details, not the graph
        assert selected_node(app) == "human_check"
        await pilot.press("escape")
        assert focused_id(app) == "graph" and app.screen.id == "run"
        await pilot.press("enter")
        assert focused_id(app) == "content"
        await pilot.press("escape", "escape")
        assert app.screen.id != "run"

    drive(app, steps)


def test_left_and_right_in_the_details_switch_tabs_and_left_from_the_first_leaves(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        await pilot.press("up")  # step: commands, state, files
        await pilot.press("right")
        assert "[commands]" in text_of(app, "#tabs")
        await pilot.press("right", "right")
        assert "[files]" in text_of(app, "#tabs")
        await pilot.press("right")  # the last tab: no wrap
        assert "[files]" in text_of(app, "#tabs") and focused_id(app) == "content"
        await pilot.press("left", "left")
        assert "[commands]" in text_of(app, "#tabs") and focused_id(app) == "content"
        await pilot.press("left")  # from the first tab back to the graph
        assert focused_id(app) == "graph" and "[commands]" in text_of(app, "#tabs")
        await pilot.press("down")
        assert selected_node(app) == "human_check"

    drive(app, steps)


def test_t_keeps_the_focus_on_the_details(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        await pilot.press("right", "t")
        assert focused_id(app) == "content"
        assert "esc timeline" in keys_text(app, "#run-keys")
        await pilot.press("escape")
        assert focused_id(app) == "timeline"

    drive(app, steps)


def test_a_url_in_the_state_tab_is_a_coloured_underlined_link_and_a_click_opens_it(
    ff, ff_home, waiting, tmp_path
):
    out = opener_script(tmp_path, ff_home)
    url = "https://github.com/o/r/pull/7"
    ff("respond", waiting, "--set", "decision=approve", "--set", f"note={url}")
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        graph = app.screen.query_one("#graph")
        graph.highlighted = graph_nodes(app).index("human_check")
        await pilot.press("right")  # to the details
        await goto_tab(app, "state")(pilot)
        await wait_until(pilot, lambda: url in panel_text(app))
        log = app.screen.query_one("#content")
        y = next(i for i, line in enumerate(log.lines) if url in line)
        linked = log.render_line(y)
        segs = [s for s in linked if s.style and s.style.link == url]
        assert "".join(s.text for s in segs) == url
        assert all(s.style.underline for s in segs)
        assert all(s.style.color == Color.parse(styles.LINK) for s in segs)
        other = next(i for i, line in enumerate(log.lines) if url not in line)
        assert all(s.style is None or not s.style.link for s in log.render_line(other))
        x = linked.text.index(url) + 2
        await pilot.click("#content", offset=(x, y))
        await wait_until(pilot, out.exists)
        assert out.read_text().strip() == url

    drive(app, steps)


@pytest.fixture
def changed_flow(ff, ff_home, tmp_path):
    """A waiting run of a flow whose file changed after the run started."""
    flows = tmp_path / "my-flows"
    shutil.copytree(EXAMPLES / "toy", flows / "toy")
    (ff_home / "config.toml").write_text(f'flow_paths = ["{flows.as_posix()}"]\n')
    run_id = run_id_of(ff("run", "toy", "--rounds", "2", "--alias", "gate-me"))
    with (flows / "toy" / "flow.py").open("a") as f:
        f.write("# changed\n")
    return run_id


def test_answer_with_a_changed_flow_asks_then_reruns_with_the_accept_option(ff_home, changed_flow):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, changed_flow)(pilot)
        await pilot.press("a")
        await wait_until(pilot, lambda: app.screen.id == "answer")
        await pilot.press("enter")
        await wait_until(pilot, lambda: app.screen.id == "confirm")
        assert "Flow toy changed" in str(app.screen.query_one("#message").content)
        await pilot.press("enter")
        await wait_until(pilot, lambda: stored_status(ff_home, changed_flow) == "done")

    drive(app, steps)


def test_cancelling_the_flow_change_popup_leaves_the_run_waiting(ff_home, changed_flow):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, changed_flow)(pilot)
        await pilot.press("a")
        await wait_until(pilot, lambda: app.screen.id == "answer")
        await pilot.press("enter")
        await wait_until(pilot, lambda: app.screen.id == "confirm")
        await pilot.press("escape")
        await pilot.pause(1)
        assert stored_status(ff_home, changed_flow) == "waiting"

    drive(app, steps)


def test_resume_with_a_changed_flow_asks_then_reruns_with_the_accept_option(ff, ff_home, tmp_path):
    flows = tmp_path / "my-flows"
    shutil.copytree(EXAMPLES / "toy", flows / "toy")
    (ff_home / "config.toml").write_text(f'flow_paths = ["{flows.as_posix()}"]\n')
    run_id = run_id_of(ff("run", "toy", "--fail-at", "1", check=False))
    with (flows / "toy" / "flow.py").open("a") as f:
        f.write("# changed\n")
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, run_id)(pilot)
        await pilot.press("r")
        await wait_until(pilot, lambda: app.screen.id == "confirm")
        await pilot.press("enter")
        await wait_until(
            pilot,
            lambda: (
                app.screen.id == "confirm"
                and "Flow toy" in str(app.screen.query_one("#message").content)
            ),
        )
        await pilot.press("enter")
        await wait_until(pilot, lambda: stored_hash(ff_home, run_id) == flow_hash(flows / "toy"))
        await wait_until(pilot, lambda: any(n.endswith(": ok") for n in notifications(app)))
        assert not any("changed" in n and "error" in n for n in notifications(app))

    drive(app, steps)


def stored_hash(ff_home, run_id) -> str:
    conn = db.open_db(ff_home / "factory.db")
    try:
        return db.get_run(conn, run_id).flow_hash
    finally:
        conn.close()
