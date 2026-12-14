# ABOUTME: E2E tests for `floop tui`'s overview, driven by Textual's headless pilot on a real
# ABOUTME: FLOOP_HOME with toy runs: tabs, counts, search, next waiting, answer, resume, delete.

import pytest
from rich.color import Color

from floop import db
from floop.overview import title_text
from floop.tui import styles
from floop.tui.app import FloopApp

from .cli_support import run_id_of
from .tui_support import (
    drive,
    make_app,
    notifications,
    rename_table,
    stored_status,
    wait_until,
)

pytestmark = pytest.mark.e2e


def keys_in_table(app: FloopApp) -> list[str]:
    table = app.screen.query_one("#runs")
    return [row.key.value for row in table.ordered_rows]


@pytest.fixture
def runs(ff):
    """A waiting run (alias gate-me), a done run (alias finished) and a failed run."""
    waiting = run_id_of(ff("run", "toy", "--rounds", "1", "--alias", "gate-me"))
    done = run_id_of(ff("run", "toy", "--rounds", "1", "--alias", "finished"))
    ff("respond", done, "--set", "decision=approve")
    failed = run_id_of(ff("run", "toy", "--fail-at", "1", check=False))
    return {"waiting": waiting, "done": done, "failed": failed}


def test_the_app_uses_the_floop_theme(ff_home):
    app = make_app(ff_home)

    async def steps(pilot):
        assert app.theme == "floop"

    drive(app, steps)


def test_needs_attention_lists_waiting_and_failed_but_not_done(ff_home, runs):
    app = make_app(ff_home)

    async def steps(pilot):
        assert keys_in_table(app) == [runs["waiting"], runs["failed"]]
        title = str(app.screen.query_one("#counts").content)
        assert "1 waiting" in title and "1 failed" in title and "0 running" in title
        assert title == title_text(app.rows)
        counts = app.screen.query_one("#counts")
        assert "\n" not in title and counts.region.height == 3
        assert counts.region.right == app.screen.region.right
        assert counts.region.width == len(title) + 2
        assert counts.render_line(1).text.strip() == title
        assert counts.render_line(0).text.strip() == counts.render_line(2).text.strip() == ""
        tabs = str(app.screen.query_one("#tabline").content)
        assert "Needs attention (2)" in tabs and "All runs (3)" in tabs

    drive(app, steps)


def test_arrows_switch_to_all_runs_and_back(ff_home, runs):
    app = make_app(ff_home)

    async def steps(pilot):
        await pilot.press("right")
        assert set(keys_in_table(app)) == set(runs.values())
        await pilot.press("left")
        assert runs["done"] not in keys_in_table(app)

    drive(app, steps)


def test_search_narrows_all_runs(ff_home, runs):
    app = make_app(ff_home)

    async def steps(pilot):
        await pilot.press("right", "/")
        await pilot.press(*"finish", "enter")
        assert keys_in_table(app) == [runs["done"]]
        await pilot.press("/", "escape")
        assert len(keys_in_table(app)) == 3

    drive(app, steps)


def test_rows_show_alias_status_and_node(ff_home, runs):
    app = make_app(ff_home)

    async def steps(pilot):
        table = app.screen.query_one("#runs")
        cells = [str(c) for c in table.get_row(runs["waiting"])]
        assert cells[:4] == ["gate-me", "toy", "✓─✓─●", "human_check"]

    drive(app, steps)


def test_headers_are_lowercase_with_symbols_and_a_done_run_is_one_done_mark(ff_home, runs):
    app = make_app(ff_home)

    async def steps(pilot):
        await pilot.press("right")
        table = app.screen.query_one("#runs")
        headers = " ".join(str(c.label) for c in table.ordered_columns)
        assert headers == "alias flow status node created updated ↺ time $"
        status = table.get_row(runs["done"])[2]
        assert status.plain == "✓"
        assert {str(s.style) for s in status.spans if status.plain[s.start] == "✓"} == {styles.DONE}

    drive(app, steps)


def test_the_selected_row_is_purple(ff_home, runs):
    app = make_app(ff_home)

    async def steps(pilot):
        cursor = app.screen.query_one("#runs").get_component_rich_style("datatable--cursor")
        assert cursor.bgcolor == Color.parse(styles.SELECTED_ROW)

    drive(app, steps)


def test_w_moves_the_cursor_to_the_next_waiting_run(ff_home, runs):
    app = make_app(ff_home)

    async def steps(pilot):
        await pilot.press("right")
        table = app.screen.query_one("#runs")
        await pilot.press("w")
        key = table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
        assert key == runs["waiting"]

    drive(app, steps)


def test_a_new_run_appears_without_a_keypress(ff, ff_home, runs):
    app = make_app(ff_home)

    async def steps(pilot):
        later = run_id_of(ff("run", "toy", "--rounds", "1"))
        await wait_until(pilot, lambda: later in keys_in_table(app))

    drive(app, steps)


def test_answer_popup_approves_the_gate(ff_home, runs):
    app = make_app(ff_home)

    async def steps(pilot):
        await pilot.press("a")
        await wait_until(pilot, lambda: app.screen.id == "answer")
        assert {str(b.label) for b in app.screen.query("RadioButton")} == {"approve", "reject"}
        await pilot.press(*"looks good")
        await pilot.press("enter")
        await wait_until(
            pilot,
            lambda: stored_status(ff_home, runs["waiting"]) == "done",
            explain=lambda: (stored_status(ff_home, runs["waiting"]), notifications(app)),
        )

    drive(app, steps)


def test_answer_on_a_run_that_is_not_waiting_says_so(ff_home, runs):
    app = make_app(ff_home)

    async def steps(pilot):
        await pilot.press("down", "a")
        assert app.screen.id != "answer"

    drive(app, steps)


def test_delete_popup_deletes_the_run(ff_home, runs):
    app = make_app(ff_home)

    async def steps(pilot):
        await pilot.press("right")
        table = app.screen.query_one("#runs")
        table.move_cursor(row=table.get_row_index(runs["done"]))
        await pilot.press("d")
        await wait_until(pilot, lambda: app.screen.id == "confirm")
        assert "finished" in str(app.screen.query_one("#message").content)
        await pilot.press("enter")
        await wait_until(pilot, lambda: stored_status(ff_home, runs["done"]) is None)
        await wait_until(pilot, lambda: runs["done"] not in keys_in_table(app))

    drive(app, steps)


def test_escape_closes_the_delete_popup_and_keeps_the_run(ff_home, runs):
    app = make_app(ff_home)

    async def steps(pilot):
        await pilot.press("d")
        await wait_until(pilot, lambda: app.screen.id == "confirm")
        await pilot.press("escape")
        await pilot.pause(0.5)
        assert app.screen.id != "confirm"
        assert stored_status(ff_home, runs["waiting"]) == "waiting"

    drive(app, steps)


def test_resume_popup_resumes_the_failed_run(ff_home, runs):
    conn = db.open_db(ff_home / "factory.db")
    before = db.get_run(conn, runs["failed"]).updated_at
    conn.close()
    app = make_app(ff_home)

    async def steps(pilot):
        table = app.screen.query_one("#runs")
        table.move_cursor(row=table.get_row_index(runs["failed"]))
        await pilot.press("r")
        await wait_until(pilot, lambda: app.screen.id == "confirm")
        await pilot.press("enter")

        def resumed():
            c = db.open_db(ff_home / "factory.db")
            try:
                return db.get_run(c, runs["failed"]).updated_at > before
            finally:
                c.close()

        await wait_until(pilot, resumed)

    drive(app, steps)


def test_q_quits(ff_home, runs):
    app = make_app(ff_home)

    async def steps(pilot):
        await pilot.press("q")
        await pilot.pause()
        assert app.return_code == 0

    drive(app, steps)


def test_a_run_without_an_alias_shows_its_id_without_the_flow(ff_home, runs):
    app = make_app(ff_home)

    async def steps(pilot):
        table = app.screen.query_one("#runs")
        name = str(table.get_row(runs["failed"])[0])
        assert name == runs["failed"].removeprefix("toy-")

    drive(app, steps)


def test_tui_is_a_floop_command(ff):
    assert "Browse runs" in ff("tui", "--help").stdout


def test_the_overview_keys_follow_the_selected_run(ff_home, runs):
    app = make_app(ff_home)

    async def steps(pilot):
        keys = str(app.screen.query_one("#keys").content)
        assert "a answer" in keys and "r resume" not in keys  # the waiting run
        await pilot.press("down")  # the failed run
        keys = str(app.screen.query_one("#keys").content)
        assert "a answer" not in keys and "r resume" in keys and "d delete" in keys

    drive(app, steps)


def test_brackets_no_longer_switch_the_overview_tabs(ff_home, runs):
    app = make_app(ff_home)

    async def steps(pilot):
        await pilot.press("]")
        assert runs["done"] not in keys_in_table(app)
        assert "←/→ tab" in str(app.screen.query_one("#keys").content)

    drive(app, steps)


def test_the_answer_hint_names_the_editor(ff_home, runs, monkeypatch):
    monkeypatch.setenv("VISUAL", "nano -w")
    app = make_app(ff_home)

    async def steps(pilot):
        await pilot.press("a")
        await wait_until(pilot, lambda: app.screen.id == "answer")
        hint = str(app.screen.query_one(".hint").content)
        assert "Editor (nano): ctrl+e" in hint

    drive(app, steps)


def use_sbx_without_binary(ff_home, monkeypatch) -> None:
    """Give the home an sbx isolation profile and a PATH on which no `sbx` is found."""
    with (ff_home / "config.toml").open("a") as f:
        f.write('[isolation.boxed]\nexecutor = "sbx"\n')
    monkeypatch.setenv("PATH", "/usr/bin:/bin")


def delete_message(app) -> str:
    return str(app.screen.query_one("#message").content)


def test_the_delete_popup_without_sbx_installed_removes_no_sandbox(ff_home, runs, monkeypatch):
    use_sbx_without_binary(ff_home, monkeypatch)
    app = make_app(ff_home)

    async def steps(pilot):
        await pilot.press("d")
        await wait_until(pilot, lambda: app.screen.id == "confirm")
        await wait_until(
            pilot,
            lambda: "Sandboxes removed with it: none" in delete_message(app),
            explain=lambda: delete_message(app),
        )

    drive(app, steps)


def test_the_delete_popup_says_unknown_when_the_sandboxes_cannot_be_read(
    ff_home, runs, monkeypatch
):
    use_sbx_without_binary(ff_home, monkeypatch)
    app = make_app(ff_home)

    async def steps(pilot):
        rename_table(ff_home, "run_sandboxes", "run_sandboxes_away")
        try:
            await pilot.press("d")
            await wait_until(pilot, lambda: app.screen.id == "confirm")
            await wait_until(
                pilot,
                lambda: "Sandboxes removed with it: unknown (" in delete_message(app),
                explain=lambda: delete_message(app),
            )
            assert "no such table" in delete_message(app)
            await pilot.press("escape")
        finally:
            rename_table(ff_home, "run_sandboxes_away", "run_sandboxes")
        # After the rename back: open_db would make an empty run_sandboxes table.
        assert stored_status(ff_home, runs["waiting"]) == "waiting"

    drive(app, steps)


def test_a_database_error_shows_a_notice_and_the_overview_goes_on(ff, ff_home, runs):
    app = make_app(ff_home)

    async def steps(pilot):
        rename_table(ff_home, "steps", "steps_away")
        await wait_until(
            pilot,
            lambda: any("stale" in n for n in notifications(app)),
            explain=lambda: notifications(app),
        )
        await pilot.pause(1.5)
        assert sum("stale" in n for n in notifications(app)) == 1  # once, not every second
        rename_table(ff_home, "steps_away", "steps")
        later = run_id_of(ff("run", "toy", "--rounds", "1"))
        await wait_until(pilot, lambda: later in keys_in_table(app))

    drive(app, steps)


def test_the_overview_is_not_read_while_a_run_screen_is_on_top(ff, ff_home, runs):
    app = make_app(ff_home)

    async def steps(pilot):
        await pilot.press("enter")
        await wait_until(pilot, lambda: app.screen.id == "run")
        later = run_id_of(ff("run", "toy", "--rounds", "1"))
        await pilot.pause(1.5)
        assert later not in [r.run_id for r in app.rows]
        await pilot.press("escape")
        await wait_until(pilot, lambda: later in [r.run_id for r in app.rows], timeout=0.5)

    drive(app, steps)


@pytest.fixture
def union_run(ff):
    return run_id_of(ff("run", "toy-union", "--alias", "union-gate"))


def shown_rows(app) -> list[str]:
    return [str(row.id).removeprefix("row-") for row in app.screen.query(".field") if row.display]


async def open_answer(pilot, app):
    await pilot.press("a")
    await wait_until(pilot, lambda: app.screen.id == "answer")


async def pick_reject(pilot, app):
    await pilot.press("down", "space")
    await wait_until(pilot, lambda: "note" in shown_rows(app))


def test_union_form_shows_only_the_fields_of_the_decision(ff_home, union_run):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_answer(pilot, app)
        assert shown_rows(app) == ["decision"]
        await pick_reject(pilot, app)
        assert shown_rows(app) == ["decision", "note", "hint"]
        labels = [str(label.content) for label in app.screen.query(".field-name")]
        assert "note *" in labels
        assert app.screen.query_one("#field-hint").placeholder == "default: none"
        assert app.screen.values() == {"decision": "reject", "note": ""}

    drive(app, steps)


def test_union_form_refuses_an_empty_required_field(ff_home, union_run):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_answer(pilot, app)
        await pick_reject(pilot, app)
        await pilot.press("enter")
        await pilot.pause()
        assert app.screen.id == "answer"
        assert any("note is required" in n for n in notifications(app))

    drive(app, steps)


def test_union_form_draft_survives_esc_and_is_cleared_by_a_successful_answer(ff_home, union_run):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_answer(pilot, app)
        await pick_reject(pilot, app)
        await pilot.press("tab", *"shorter")
        await pilot.press("escape")
        await wait_until(pilot, lambda: app.screen.id != "answer")
        await open_answer(pilot, app)
        assert shown_rows(app) == ["decision", "note", "hint"]
        assert app.screen.values() == {"decision": "reject", "note": "shorter"}
        await pilot.press("enter")
        artifact = ff_home / "runs" / union_run / "artifacts" / "reject-r1.txt"
        await wait_until(pilot, lambda: artifact.exists() and not app.drafts)
        assert artifact.read_text() == "note: shorter\nhint: none"
        await wait_until(pilot, lambda: stored_status(ff_home, union_run) == "waiting")
        await open_answer(pilot, app)
        assert shown_rows(app) == ["decision"]

    drive(app, steps)


def test_union_note_is_required_for_reject_and_optional_for_abort(ff_home, union_run):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_answer(pilot, app)
        await pick_reject(pilot, app)
        await pilot.press("tab", *"shorter")
        labels = [str(label.content) for label in app.screen.query(".field-name")]
        assert "note *" in labels
        await pilot.press("shift+tab", "down", "space")
        await wait_until(pilot, lambda: "hint" not in shown_rows(app))
        assert shown_rows(app) == ["decision", "note"]
        labels = [str(label.content) for label in app.screen.query(".field-name")]
        assert "note" in labels
        assert "note *" not in labels
        assert app.screen.query_one("#field-note").value == "shorter"
        assert "* required" not in str(app.screen.query_one("#hint").content)
        assert app.screen.values() == {"decision": "abort", "note": "shorter"}
        await pilot.press("enter")
        await wait_until(pilot, lambda: stored_status(ff_home, union_run) == "done")

    drive(app, steps)


def test_union_hint_marks_required_only_for_the_visible_fields(ff_home, union_run):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_answer(pilot, app)
        assert "* required" not in str(app.screen.query_one("#hint").content)
        await pick_reject(pilot, app)
        assert "* required" in str(app.screen.query_one("#hint").content)

    drive(app, steps)


SCHEMA_FLOW = '''
from typing import Annotated, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field, RootModel

from floop.gate import gate


class Args(BaseModel):
    """Ask one question."""


class Reject(BaseModel):
    decision: Literal["reject"]
    note: str


class Hint(BaseModel):
    decision: Literal["hint"]
    note: str


class Answer(RootModel[Annotated[Reject | Hint, Field(discriminator="decision")]]):
    pass


def build(ctx):
    def ask(state):
        gate("which?", {}, Answer)
        return {}

    graph = StateGraph(dict)
    graph.add_node("ask", ask)
    graph.add_edge(START, "ask")
    graph.add_edge("ask", END)
    return graph
'''


def test_a_schema_that_gives_a_flow_error_is_a_notice_not_a_crash(ff, ff_home, tmp_path):
    flows = tmp_path / "broken-flows"
    (flows / "broken").mkdir(parents=True)
    (flows / "broken" / "flow.py").write_text(SCHEMA_FLOW)
    config = ff_home / "config.toml"
    config.write_text(config.read_text().replace("flow_paths = [", f'flow_paths = ["{flows}", '))
    # The gate refuses a broken schema, so start with a valid one and swap the file.
    run_id = run_id_of(ff("run", "broken", "--alias", "broken"))
    broken = SCHEMA_FLOW.replace(
        'Annotated[Reject | Hint, Field(discriminator="decision")]', "Reject | Hint"
    )
    (flows / "broken" / "flow.py").write_text(broken)
    app = make_app(ff_home)

    async def steps(pilot):
        await wait_until(pilot, lambda: run_id in keys_in_table(app))
        await pilot.press("a")
        await wait_until(
            pilot,
            lambda: any("needs a discriminator" in n for n in notifications(app)),
            explain=lambda: notifications(app),
        )
        assert app.screen.id != "answer"

    drive(app, steps)
