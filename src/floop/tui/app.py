# ABOUTME: The `floop tui` overview: Needs attention / All runs tables refreshed from factory.db
# ABOUTME: every second, title counts, the summary strip, and keys that start floop commands.
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical
from textual.widgets import DataTable, Input, Static

from floop import db, deletion, engine, graph_view
from floop.config import Config
from floop.discovery import FlowError
from floop.executor import ExecutorError
from floop.file_open import editor_command, gate_files, open_command
from floop.flow_hash import FLOW_CHANGED_EXIT
from floop.gate_form import (
    delete_argv,
    form_fields,
    respond_argv,
    resume_argv,
    with_accept_flow_change,
)
from floop.overview import (
    SORT_KEYS,
    STATUS_MARKS,
    STATUS_ORDER,
    TITLE_SEPARATOR,
    OverviewRow,
    Summary,
    ago,
    cost_text,
    created_text,
    filter_rows,
    load_rows,
    needs_attention,
    resume_key,
    short_duration,
    sleep_key,
    sort_rows,
    summarise,
    title_parts,
)
from floop.run_status import run_display_status
from floop.tui.flow_graphs import FlowGraphs
from floop.tui.logo_view import LogoView
from floop.tui.popups import (
    ALL,
    AnswerScreen,
    ConfirmScreen,
    FilePickerScreen,
    FilterScreen,
    HelpScreen,
)
from floop.tui.run_screen import RunScreen
from floop.tui.sleep_screen import SleepScreen
from floop.tui.styles import PUPIL, STATUS_STYLES, THEME, styled_track

REFRESH_S = 1.0
COLUMNS = (
    ("alias", "alias"),
    ("flow", "flow"),
    ("status", "status"),
    ("node", "node"),
    ("created", "created"),
    ("updated", "updated"),
    ("rnd", "↺"),
    ("time", "time"),
    ("cost", "$"),
)
RIGHT_ALIGNED = ("updated", "rnd", "time", "cost")
# All runs' age filter: label → seconds (None: any age). The summary strip covers the same period.
AGES = {"1d": 86400.0, "7d": 7 * 86400.0, "30d": 30 * 86400.0, ALL: None}
PERIOD_TITLES = {"1d": "Last day", "7d": "Last 7 days", "30d": "Last 30 days", ALL: "All time"}
ATTENTION, ALL_RUNS = 0, 1


@dataclass
class Filters:
    flow: str = ALL
    status: str = ALL
    age: str = "7d"
    search: str = ""
    sort: str = "updated"
    descending: bool = True


def name_cell(row: OverviewRow) -> Text:
    """The alias; a run without one shows its id without the flow prefix (the FLOW column has
    it), dimmed."""
    if row.alias:
        return Text(row.alias)
    return Text(row.run_id.removeprefix(f"{row.flow}-"), style="dim")


def cells(row: OverviewRow, now: float) -> tuple[Text, ...]:
    def right(text: str) -> Text:
        return Text(text, justify="right")

    return (
        name_cell(row),
        Text(row.flow),
        styled_track(row.marks, row.status),
        Text(row.node),
        Text(created_text(row.created_at)),
        right(ago(now - row.updated_at)),
        right("" if row.rounds is None else str(row.rounds)),
        right(short_duration(row.time_s)),
        right(cost_text(row.cost)),
    )


def summary_text(s: Summary) -> str:
    cost = "-" if s.cost is None else f"${s.cost:.2f}"
    marks = STATUS_MARKS
    first = (
        f"runs {s.runs} ({marks['done']} {s.done} {marks['failed']} {s.failed} "
        f"{marks['waiting']} {s.waiting})   "
        f"agent time {short_duration(s.agent_time_s)}   cost {cost}   "
        f"gates answered {s.gates_answered}"
    )
    slowest = (
        "-"
        if s.slowest_node is None
        else (f"{s.slowest_node[0]} {short_duration(s.slowest_node[1])}")
    )
    most = "-" if s.most_rounds is None else f"{s.most_rounds[0]} ({s.most_rounds[1]})"
    return f"{first}\nslowest step on average: {slowest}   ·   most rounds: {most}"


class RunsTable(DataTable):
    """The runs table: left/right switch the overview's tabs (a row has no cells to move to)."""

    BINDINGS = [
        Binding("left", "app.tab(0)", "Needs attention", show=False),
        Binding("right", "app.tab(1)", "All runs", show=False),
    ]


class SearchInput(Input):
    BINDINGS = [Binding("escape", "app.clear_search", "Clear")]


class FloopApp(App):
    """The overview of every run. It reads factory.db through one connection and starts floop
    commands for the actions; it never runs a flow."""

    TITLE = "floop"
    CSS = """
    Screen { layout: vertical; }
    #tabbar { height: 1; }
    #titlebar { height: 3; background: $panel; }
    #logo { margin: 0 1; }
    #counts { dock: right; width: auto; height: 100%; padding: 0 1; content-align: right middle; }
    #tabline { width: auto; padding: 0 1; }
    #runs > .datatable--cursor, #runs:focus > .datatable--cursor {
        background: $selected-row; color: $foreground; text-style: none;
    }
    #filters { width: 1fr; text-align: right; padding: 0 1; color: $text-muted; }
    #search { display: none; }
    #search.shown { display: block; }
    #runs-area { height: 1fr; layers: base top; }
    #runs { layer: base; height: 1fr; border: round $line-dim; }
    #empty {
        layer: top; display: none; width: 100%; height: 100%; align: center middle;
        background: $background; border: round $line-dim;
    }
    #empty.shown { display: block; }
    #empty-box { width: auto; height: auto; align-horizontal: center; }
    #empty-hint { width: auto; color: $text-muted; margin-top: 1; }
    #summary { height: 4; border: round $line-dim; padding: 0 1; }
    #keys { height: 1; color: $text-muted; padding: 0 1; }
    ModalScreen { align: center middle; }
    #run-top { height: 1; background: $panel; }
    #header { width: 1fr; text-style: bold; padding: 0 1; }
    #header-track { width: auto; padding: 0 1; }
    #header-keys { width: auto; color: $text-muted; padding: 0 1; }
    #run-body { height: 1fr; }
    #graph, #timeline { width: 42; height: 1fr; border: round $line-dim; }
    #graph:focus, #timeline:focus { border: round $focus-border; }
    #graph > .option-list--option-highlighted, #graph:focus > .option-list--option-highlighted,
    #timeline > .option-list--option-highlighted,
    #timeline:focus > .option-list--option-highlighted {
        background: $selected-row; color: $foreground; text-style: none;
    }
    #panel { width: 1fr; height: 1fr; border: round $line-dim; padding: 0 1; }
    #panel:focus-within { border: round $focus-border; }
    #tabs { height: 1; }
    #title { height: 1; margin-bottom: 1; color: $text-muted; }
    #content {
        height: 1fr; border: none; background: $surface;
        scrollbar-background: $surface; scrollbar-corner-color: $surface;
    }
    #panel { background: $surface; }
    #run-keys { height: 1; color: $text-muted; padding: 0 1; }
    #sleep-body { height: 1fr; border: round $line-dim; padding: 1 2; }
    #sleep-runs { height: auto; margin-bottom: 1; }
    #sleep-progress { margin-bottom: 1; }
    #sleep-end { text-style: bold; }
    #dialog {
        width: 80; height: auto; max-height: 90%; border: round $accent; padding: 1 2;
        background: $surface;
    }
    .field { height: auto; margin-bottom: 1; }
    .field-name { width: 10; padding-top: 1; }
    RadioSet { layout: horizontal; width: 1fr; }
    RadioSet > RadioButton { width: auto; margin-right: 2; }
    .field Input, .field Select { width: 1fr; }
    #footnote { color: $text-muted; margin-bottom: 1; }
    #message { margin-bottom: 1; }
    .hint { color: $text-muted; }
    #picker-files { height: auto; max-height: 20; margin-bottom: 1; }
    """
    BINDINGS = [
        Binding("a", "answer", "Answer"),
        Binding("r", "resume", "Resume"),
        Binding("d", "delete", "Delete"),
        Binding("w", "next_waiting", "Next waiting"),
        Binding("z", "sleep_one", "Sleep"),
        Binding("Z", "sleep_all", "Sleep all"),
        Binding("W", "wake_all", "Wake all"),
        Binding("slash", "search", "Search"),
        Binding("f", "filter", "Filter"),
        Binding("s", "sort", "Sort"),
        Binding("S", "reverse", "Reverse sort", show=False),
        Binding("question_mark", "help", "Help"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, config: Config) -> None:
        super().__init__()
        self.register_theme(THEME)
        self.theme = THEME.name
        self.config = config
        self.conn = db.open_db(engine.db_path(config))
        self.tab = ATTENTION
        self.filters = Filters()
        self.rows: list[OverviewRow] = []
        self.steps: dict = {}
        self.calls: dict = {}
        self.shown: dict[str, tuple[Text, ...]] = {}
        self.graphs = FlowGraphs()
        self.stale = False
        """A database read failed; the data shown is from before it."""
        self.drafts: dict[tuple[str, str], dict[str, str]] = {}
        """Answer form values kept per gate (run id, payload) until the answer succeeds."""

    def compose(self) -> ComposeResult:
        with Horizontal(id="titlebar"):
            yield LogoView("mini", animated=True, id="logo")
            yield Static(id="counts")
        with Horizontal(id="tabbar"):
            yield Static(id="tabline")
            yield Static(id="filters")
        yield SearchInput(placeholder="search alias, run id, flow, node", id="search")
        table = RunsTable(id="runs", cursor_type="row", zebra_stripes=False)
        for key, label in COLUMNS:
            justify = "right" if key in RIGHT_ALIGNED else "left"
            table.add_column(Text(label, justify=justify), key=key)
        with Container(id="runs-area"):
            yield table
            with Vertical(id="empty"):
                with Vertical(id="empty-box"):
                    yield LogoView("full", animated=True, id="empty-logo")
                    yield Static(Text("no runs yet · floop run <flow>"), id="empty-hint")
        yield Static(id="summary")
        yield Static(id="keys")

    def on_mount(self) -> None:
        self.reload()
        self.set_interval(REFRESH_S, self.reload)
        self.screen_change_signal.subscribe(self, self.screen_changed)
        self.query_one("#runs").focus()

    def screen_changed(self, screen) -> None:
        if self.overview_shown():
            self.reload()

    def on_unmount(self) -> None:
        self.conn.close()

    # Data

    def overview_shown(self) -> bool:
        """No other screen (a run, a popup) is on top of the overview."""
        return len(self.screen_stack) == 1

    def reload(self) -> None:
        """Read every run and show the overview; skipped while another screen is on top (it is
        read again when the overview shows)."""
        if not self.overview_shown():
            return
        now = time.time()
        try:
            self.rows, self.steps, self.calls = load_rows(
                self.conn, now, lambda r: run_display_status(r, now), self.graphs
            )
        except sqlite3.Error as exc:
            self.database_failed(exc)
            return
        self.database_ok()
        self.render_all(now)

    def database_failed(self, exc: sqlite3.Error) -> None:
        """Say once that the data shown is stale; the next good read clears it."""
        if not self.stale:
            self.stale = True
            self.notify(f"database error, the data shown is stale: {exc}", severity="warning")

    def database_ok(self) -> None:
        self.stale = False

    def visible(self, now: float) -> list[OverviewRow]:
        f = self.filters
        if self.tab == ATTENTION:
            rows = needs_attention(self.rows)
            return filter_rows(rows, None, None, None, f.search, now)
        rows = filter_rows(
            self.rows,
            None if f.flow == ALL else f.flow,
            None if f.status == ALL else f.status,
            AGES[f.age],
            f.search,
            now,
        )
        return sort_rows(rows, f.sort, f.descending)

    def counts_text(self) -> Text:
        """The title bar's counts (`overview.title_text`), each part in its status style."""
        text = Text()
        for i, (status, part) in enumerate(title_parts(self.rows)):
            text.append(TITLE_SEPARATOR if i else "")
            text.append(part, style=STATUS_STYLES[status])
        return text

    def render_all(self, now: float) -> None:
        rows = self.visible(now)
        self.fill_table(rows, now)
        self.query_one("#counts", Static).update(self.counts_text())
        # The logo shows only when there are no runs at all, not when a filter hides them.
        self.query_one("#empty").set_class(not self.rows, "shown")
        self.query_one("#keys", Static).update(self.keys_text())
        attention = len(needs_attention(self.rows))
        all_runs = len(filter_rows(self.rows, None, None, AGES[self.filters.age], "", now))
        names = (f"Needs attention ({attention})", f"All runs ({all_runs})")
        tabline = Text()
        for i, name in enumerate(names):
            if i:
                tabline.append("   ")
            if i == self.tab:
                tabline.append(f"[ {name} ]", style=f"bold underline {PUPIL}")
            else:
                tabline.append(f"  {name}  ")
        self.query_one("#tabline", Static).update(tabline)
        self.query_one("#filters", Static).update(self.filter_text())
        self.render_summary(now)

    def filter_text(self) -> str:
        f = self.filters
        search = f"  search: {f.search}" if f.search else ""
        if self.tab == ATTENTION:
            return f"←/→ switch tab{search}"
        arrow = "↓" if f.descending else "↑"
        return f"flow: {f.flow}  status: {f.status}  age: {f.age}  sort: {f.sort} {arrow}{search}"

    def render_summary(self, now: float) -> None:
        age = "7d" if self.tab == ATTENTION else self.filters.age
        seconds = AGES[age]
        since = 0.0 if seconds is None else now - seconds
        summary = summarise(self.rows, self.steps, self.calls, since, now)
        widget = self.query_one("#summary", Static)
        widget.border_title = PERIOD_TITLES[age]
        widget.update(summary_text(summary))

    def fill_table(self, rows: list[OverviewRow], now: float) -> None:
        """Update cells in place while the rows and their order stay the same; otherwise rebuild
        and keep the cursor on the same run."""
        table = self.query_one("#runs", DataTable)
        wanted = {r.run_id: cells(r, now) for r in rows}
        if list(wanted) == list(self.shown):
            for run_id, values in wanted.items():
                old = self.shown[run_id]
                for (column, _), new, before in zip(COLUMNS, values, old, strict=True):
                    if new != before:
                        table.update_cell(run_id, column, new)
            self.shown = wanted
            return
        current = self.cursor_run()
        index = table.cursor_row
        table.clear()
        for run_id, values in wanted.items():
            table.add_row(*values, key=run_id)
        self.shown = wanted
        if current in wanted:
            table.move_cursor(row=list(wanted).index(current))
        elif wanted:
            table.move_cursor(row=min(index, len(wanted) - 1))

    def cursor_run(self) -> str | None:
        table = self.query_one("#runs", DataTable)
        if table.row_count == 0:
            return None
        return table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value

    def selected(self) -> OverviewRow | None:
        run_id = self.cursor_run()
        return next((r for r in self.rows if r.run_id == run_id), None)

    # Navigation

    def action_tab(self, tab: int) -> None:
        self.tab = tab
        self.render_all(time.time())

    def keys_text(self) -> str:
        """The keys that do something for the selected run, and only those."""
        row = self.selected()
        keys = []
        if row is not None:
            keys.append("enter open")
            if row.status == "waiting":
                keys.append("a answer")
            if (resume := resume_key(row.status)) is not None:
                keys.append(resume)
            if (sleep := sleep_key(row.status)) is not None:
                keys.append(sleep)
            if row.status != "running":
                keys.append("d delete")
        if any(r.status == "waiting" for r in self.rows):
            keys.append("w next-waiting")
        if any(r.status == "running" for r in self.rows):
            keys.append("Z sleep all")
        if any(r.status == "asleep" for r in self.rows):
            keys.append("W wake all")
        keys += ["/ search", "f filter", "s sort", "←/→ tab", "? help", "q quit"]
        return "  ".join(keys)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        self.query_one("#keys", Static).update(self.keys_text())

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self.push_screen(RunScreen(event.row_key.value))

    def next_waiting_after(self, run_id: str) -> str | None:
        """The waiting run after `run_id` in Needs attention's order (wrapping), not itself.
        Read from the runs table, as the overview's rows are not read while a run is shown."""
        runs = [r for r in db.list_runs(self.conn) if r.status == "waiting"]
        waiting = [r.id for r in sorted(runs, key=lambda r: r.updated_at)]
        if run_id in waiting:
            i = waiting.index(run_id)
            waiting = waiting[i + 1 :] + waiting[:i]
        return waiting[0] if waiting else None

    def action_next_waiting(self) -> None:
        table = self.query_one("#runs", DataTable)
        keys = list(self.shown)
        by_id = {r.run_id: r for r in self.rows}
        start = table.cursor_row if keys else 0
        for step in range(1, len(keys) + 1):
            i = (start + step) % len(keys)
            if by_id[keys[i]].status == "waiting":
                table.move_cursor(row=i)
                return
        self.notify("no run is waiting")

    def action_search(self) -> None:
        search = self.query_one("#search", Input)
        search.value = self.filters.search
        search.add_class("shown")
        search.focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "search":
            return
        self.filters.search = event.value.strip()
        self.hide_search()

    def action_clear_search(self) -> None:
        self.filters.search = ""
        self.hide_search()

    def hide_search(self) -> None:
        self.query_one("#search", Input).remove_class("shown")
        self.query_one("#runs").focus()
        self.render_all(time.time())

    def action_filter(self) -> None:
        flows = [ALL, *sorted({r.flow for r in self.rows})]
        current = (self.filters.flow, self.filters.status, self.filters.age)

        def apply(choice: tuple[str, str, str] | None) -> None:
            if choice is not None:
                self.filters.flow, self.filters.status, self.filters.age = choice
                self.tab = ALL_RUNS
                self.render_all(time.time())

        self.push_screen(FilterScreen(flows, [ALL, *STATUS_ORDER], list(AGES), current), apply)

    def action_sort(self) -> None:
        keys = list(SORT_KEYS)
        self.filters.sort = keys[(keys.index(self.filters.sort) + 1) % len(keys)]
        self.tab = ALL_RUNS
        self.render_all(time.time())

    def action_reverse(self) -> None:
        self.filters.descending = not self.filters.descending
        self.tab = ALL_RUNS
        self.render_all(time.time())

    def action_help(self) -> None:
        self.push_screen(HelpScreen())

    # Actions: each starts a floop command

    def action_answer(self) -> None:
        if (row := self.selected()) is not None:
            self.answer_run(row)

    def action_resume(self) -> None:
        if (row := self.selected()) is not None:
            self.resume_run(row)

    def action_delete(self) -> None:
        if (row := self.selected()) is not None:
            self.delete_run(row)

    def answer_run(self, row: OverviewRow) -> None:
        if row.status != "waiting":
            self.notify(f"{row.alias or row.run_id} is {row.status}, not waiting")
            return
        run = db.get_run(self.conn, row.run_id)
        try:
            payload, schema = engine.waiting_gate(self.config, run)
            fields = form_fields(schema)
        except FlowError as exc:
            self.notify(str(exc), severity="error")
            return
        ref = row.alias or row.run_id
        artifacts = "  ".join(f"{k}: {v}" for k, v in payload["artifacts"].items())
        key = (row.run_id, json.dumps(payload, sort_keys=True))
        # A draft belongs to one gate: another gate of the run drops the old draft.
        for old in [k for k in self.drafts if k[0] == row.run_id and k != key]:
            del self.drafts[old]

        def keep(values: dict[str, str]) -> None:
            self.drafts[key] = values

        def sent() -> None:
            self.drafts.pop(key, None)

        screen = AnswerScreen(
            f"Answer gate · {ref} · {payload['message']}",
            fields,
            artifacts,
            gate_files(payload, engine.run_dir(self.config, row.run_id)),
            self.drafts.get(key),
            keep,
        )

        def answered(values: dict[str, str] | None) -> None:
            if values is not None:
                self.start_command(respond_argv(row.run_id, values), f"answer {ref}", on_ok=sent)

        self.push_screen(screen, answered)

    def pick_file_to_open(self, files: list[tuple[str, Path]]) -> None:
        """Ask which of `files` (label, path) to open, then open it."""

        def picked(path: Path | None) -> None:
            if path is not None:
                self.open_file(path)

        self.push_screen(FilePickerScreen(files), picked)

    def open_file(self, path: Path) -> None:
        """Open `path` as `file_open.open_command` says: the opener in a thread, the editor with
        the TUI suspended."""
        if not path.is_file():
            self.notify(f"{path} does not exist", severity="error")
            return
        command = open_command(path, graph_view.opener_command(self.config), editor_command())
        if not command.suspend:
            self.run_opener(command.argv)
            return
        with tempfile.TemporaryDirectory() as tmp:
            argv = command.argv
            if command.read_only_copy:
                copy = Path(tmp) / path.name
                shutil.copyfile(path, copy)
                copy.chmod(0o444)
                argv = [*argv[:-1], str(copy)]
            failed = None
            with self.suspend():
                # Caught inside: an exception leaving `suspend` would not resume the TUI.
                try:
                    subprocess.run(argv)
                except OSError as exc:
                    failed = exc
            if failed is not None:
                self.notify(f"cannot start the editor {argv[0]}: {failed}", severity="error")

    @work(thread=True)
    def run_opener(self, argv: list[str]) -> None:
        try:
            result = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        except OSError as exc:
            self.call_from_thread(self.notify, f"{argv[0]} failed: {exc}", severity="error")
            return
        if result.returncode != 0:
            self.call_from_thread(
                self.notify, f"{argv[0]} failed: {result.stderr.strip()}", severity="error"
            )

    def resume_run(self, row: OverviewRow) -> None:
        ref = row.alias or row.run_id
        if resume_key(row.status) is None:
            self.notify(f"{ref} is {row.status}; only a failed, dead or asleep run can be resumed")
            return
        if row.status == "asleep":
            message = f"Wake {ref} ({row.run_id}): continue it where it went to sleep?"
            self.confirm("Wake run", message, resume_argv(row.run_id), f"wake {ref}")
            return
        message = f"Resume {ref} ({row.run_id}, {row.status}) from its last checkpoint?"
        self.confirm("Resume run", message, resume_argv(row.run_id), f"resume {ref}")

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Z and W act on the overview's runs; they do nothing on top of a run's screen."""
        if action in ("sleep_all", "wake_all", "sleep_one") and not self.overview_shown():
            return False
        return True

    def action_sleep_one(self) -> None:
        row = self.selected()
        if row is not None:
            self.sleep_one(row)

    def sleep_one(self, row: OverviewRow) -> None:
        """Ask, then put the one running run to sleep (the overview's z and the run screen's)."""
        ref = row.alias or row.run_id
        if sleep_key(row.status) is None:
            self.notify(f"{ref} is {row.status}, not running")
            return
        message = (
            f"Put {ref} ({row.run_id}) to sleep? It stops where it is: an agent call is cut off, "
            "its session compacted. r wakes it."
        )
        self.ask_then_show("Sleep run", message, SleepScreen("sleep", [row.run_id], one=True))

    def action_sleep_all(self) -> None:
        running = [r.run_id for r in self.rows if r.status == "running"]
        if not running:
            self.notify("no running runs")
            return
        n = len(running)
        message = (
            f"Put {n} running run{'' if n == 1 else 's'} to sleep?\n"
            "Each stops where it is: an agent call is cut off, its session compacted.\n"
            "W wakes them where they stopped."
        )
        self.ask_then_show("Sleep", message, SleepScreen("sleep", running))

    def action_wake_all(self) -> None:
        asleep = [r.run_id for r in self.rows if r.status == "asleep"]
        if not asleep:
            self.notify("no asleep runs")
            return
        n = len(asleep)
        message = f"Wake {n} asleep run{'' if n == 1 else 's'}? Each continues where it stopped."
        self.ask_then_show("Wake", message, SleepScreen("wake", asleep))

    def ask_then_show(self, title: str, message: str, screen: SleepScreen) -> None:
        def chosen(yes: bool | None) -> None:
            if yes:
                self.push_screen(screen)

        self.push_screen(ConfirmScreen(title, message), chosen)

    def delete_run(self, row: OverviewRow, confirmed=None) -> None:
        """Ask, then delete the run; `confirmed()` is called once the user said yes."""
        ref = row.alias or row.run_id
        if row.status == "running":
            self.notify(
                f"{ref} is running; stop it with: floop delete {ref} --force", severity="warning"
            )
            return

        def message(removed: str) -> str:
            return (
                f"Delete {ref} ({row.run_id}, {row.status})?\n"
                f"Its folder, database rows and checkpoints go, as if it never existed.\n"
                f"Sandboxes removed with it: {removed}"
            )

        screen = self.confirm(
            "Delete run", message("checking…"), delete_argv(row.run_id), f"delete {ref}", confirmed
        )
        self.find_sandboxes(row.run_id, lambda removed: screen.set_message(message(removed)))

    @work(thread=True)
    def find_sandboxes(self, run_id: str, show: Callable[[str], None]) -> None:
        """The sandboxes a delete of the run removes, found off the UI thread (`sbx ls` can be
        slow); `unknown` when sbx or the database fails."""
        try:
            with closing(sqlite3.connect(engine.db_path(self.config), timeout=30)) as conn:
                sandboxes = deletion.sandboxes_for_delete(self.config, conn, [run_id])
            removed = ", ".join(sandboxes) if sandboxes else "none"
        except (
            ExecutorError,
            subprocess.SubprocessError,
            ValueError,
            OSError,
            sqlite3.Error,
        ) as exc:
            removed = f"unknown ({exc})"
        self.call_from_thread(show, removed)

    def confirm(
        self, title: str, message: str, argv: list[str], what: str, confirmed=None
    ) -> ConfirmScreen:
        def chosen(yes: bool | None) -> None:
            if yes:
                self.start_command(argv, what)
                if confirmed is not None:
                    confirmed()

        screen = ConfirmScreen(title, message)
        self.push_screen(screen, chosen)
        return screen

    def start_command(
        self, argv: list[str], what: str, on_ok: Callable[[], None] | None = None
    ) -> None:
        self.notify(f"{what}: started")
        self.run_command(argv, what, on_ok)

    def ask_accept_flow_change(
        self, argv: list[str], what: str, flow: str, on_ok: Callable[[], None] | None = None
    ) -> None:
        """The flow changed since the run started: ask, then rerun with only that consent."""

        def chosen(yes: bool | None) -> None:
            if yes:
                self.start_command(with_accept_flow_change(argv), what, on_ok)

        message = f"Flow {flow} changed since the run started. Continue anyway? ({what})"
        self.push_screen(ConfirmScreen("Flow changed", message), chosen)

    @work(thread=True)
    def run_command(
        self, argv: list[str], what: str, on_ok: Callable[[], None] | None = None
    ) -> None:
        """Run a floop command against this app's home; report how it ended."""
        env = {**os.environ, "FLOOP_HOME": str(self.config.home)}
        result = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            env=env,
            start_new_session=True,
        )
        if result.returncode == 0:
            if on_ok is not None:
                self.call_from_thread(on_ok)
            self.call_from_thread(self.notify, f"{what}: ok")
        elif result.returncode == FLOW_CHANGED_EXIT:
            found = re.search(r"flow (\S+) changed", result.stderr)
            flow = found.group(1) if found else "the flow"
            self.call_from_thread(self.ask_accept_flow_change, argv, what, flow, on_ok)
            return
        else:
            lines = (result.stderr or result.stdout).strip().splitlines()
            detail = lines[-1] if lines else f"exit {result.returncode}"
            self.call_from_thread(self.notify, f"{what}: {detail}", severity="error")
        self.call_from_thread(self.reload)
