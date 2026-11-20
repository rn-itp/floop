# ABOUTME: E2E tests for `floop tui`'s run screen, driven by Textual's headless pilot on a real
# ABOUTME: FLOOP_HOME with toy runs: the graph, a node's tabs and rounds, live logs, actions.
import pytest

from .test_cli_runs import run_id_of
from .test_tui_overview import drive, make_app, stored_status, wait_until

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
        assert "round 2 of 2" in text_of(app, "#title")
        await pilot.press("right")  # commands → state
        await wait_until(pilot, lambda: "round" in panel_text(app))
        assert "2" in panel_text(app)
        await pilot.press("right")  # files
        await wait_until(pilot, lambda: "artifacts/count-r2.txt" in panel_text(app))
        await pilot.press("[")
        assert "round 1 of 2" in text_of(app, "#title")
        await wait_until(pilot, lambda: "artifacts/count-r1.txt" in panel_text(app))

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


def test_g_writes_the_graph_page_with_the_node_highlighted(ff_home, waiting):
    app = make_app(ff_home)

    async def steps(pilot):
        await open_run(app, waiting)(pilot)
        await pilot.press("g")
        page = ff_home / "graphs" / f"{waiting}.html"
        await wait_until(pilot, page.exists)
        assert "class human_check current" in page.read_text()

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
        assert "←/→ tab" in keys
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
        assert "enter expand" in keys_text(app, "#run-keys")
        await pilot.press("right")  # state: nothing to expand
        assert "enter" not in keys_text(app, "#run-keys")

    drive(app, steps)
