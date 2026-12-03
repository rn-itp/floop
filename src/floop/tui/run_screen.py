# ABOUTME: The `floop tui` run screen: the flow's graph with a mark per round on the left, the
# ABOUTME: selected node's tabs (gate, trace, commands, state, files; the run's log), live.
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Log, OptionList, Static
from textual.widgets.option_list import Option

from floop import db, deletion, detach, engine, graph_view
from floop.context import FlowContext
from floop.discovery import FlowError, load_flow
from floop.file_open import gate_files
from floop.node_state import node_writes
from floop.overview import (
    OverviewRow,
    build_row,
    cost_text,
    created_text,
    resume_key,
    short_duration,
    status_text,
    step_order_graph,
)
from floop.run_detail import (
    RUN_TABS,
    Part,
    Source,
    Tail,
    agent_commands_in,
    artifact_files,
    call_path,
    command_line,
    commands_for,
    execution_calls,
    execution_state,
    failure_lines,
    files_written,
    node_tabs,
    open_gate,
    round_cells,
    state_lines,
)
from floop.run_graph import (
    GraphEdge,
    flow_graph,
    highlight,
    is_gate,
    layout,
    next_lines,
    reached,
    round_marks,
    timeline,
)
from floop.run_graph import start_node as first_node
from floop.run_status import run_display_status
from floop.step_rows import executions
from floop.tui.styles import MARK_STYLES, styled_track

RUN_ENTRY = "__run__"
MAX_LINES = 5000
# Lines of a command's log shown under it when the commands are expanded.
EXPANDED_LINES = 200
NAME_WIDTH = 16
# Round marks shown per node; more rounds show a count and the last ones.
MAX_MARKS = 8


def _size(n: int) -> str:
    return f"{n} B" if n < 1024 else f"{n / 1024:.1f} KB"


class RunScreen(Screen):
    """One run. The graph (or timeline) has the focus: `↑/↓` node, `→`/`enter` to the details.
    The details have it: `↑/↓` scroll, `←/→` tab (`←` on the first goes back), `enter` expands
    commands, `esc` back to the graph. `[`/`]` round either way."""

    BINDINGS = [
        Binding("escape", "back", "Back"),
        # Priority: the focused `Log` binds left/right to scroll sideways.
        Binding("left", "left", "Previous tab", priority=True),
        Binding("right", "right", "Next tab / details", priority=True),
        Binding("enter", "expand", "Expand commands"),
        Binding("left_square_bracket", "round(-1)", "Previous round"),
        Binding("right_square_bracket", "round(1)", "Next round"),
        Binding("a", "answer", "Answer"),
        Binding("r", "resume", "Resume"),
        Binding("d", "delete", "Delete"),
        Binding("w", "next_waiting", "Next waiting"),
        Binding("o", "open", "Open file"),
        Binding("g", "graph", "Graph in browser"),
        Binding("t", "timeline", "Graph / timeline"),
    ]

    def __init__(self, run_id: str) -> None:
        super().__init__(id="run")
        self.reset(run_id)

    def reset(self, run_id: str) -> None:
        """Forget everything about the run shown so far and show `run_id`."""
        self.run_id = run_id
        self.node = RUN_ENTRY
        self.round: int | None = None  # None: the latest execution
        self.tab_by_node: dict[str, str] = {}
        self.expanded = False
        self.steps: list[db.StepRow] = []
        self.calls: list[db.CallRow] = []
        self.commands: list[db.CommandRow] = []
        self.row: OverviewRow | None = None
        self.writes: dict = {}
        self.writes_steps = -1
        self.writes_reading = False
        self.source: Source | None = None
        self.source_key: tuple | None = None
        self.source_data: tuple | None = None
        self.shown: list[str] = []
        self.pane = "graph"
        """The left pane shown: `graph` (the default) or `timeline`."""
        self.timeline_keys: list[str | None] = []
        self.graph_loaded = False
        """False when the flow could not load: its graph is then the step order, which grows."""
        self.nodes: list[str] = []
        self.edges: list[GraphEdge] = []
        self.mermaid = ""
        self.gate_payload: tuple[str, dict] | None = None
        """(task id, payload) of the open gate last read."""

    # Layout

    def compose(self) -> ComposeResult:
        with Horizontal(id="run-top"):
            yield Static(id="header")
            yield Static(id="header-track")
            yield Static("esc back", id="header-keys")
        with Horizontal(id="run-body"):
            graph = OptionList(id="graph")
            graph.border_title = "Graph"
            yield graph
            timeline_list = OptionList(id="timeline")
            timeline_list.border_title = "Timeline"
            timeline_list.display = False
            yield timeline_list
            with Vertical(id="panel"):
                yield Static(id="rounds")
                with Vertical(id="round-box"):
                    yield Static(id="tabs")
                    yield Static(id="title")
                    yield Log(max_lines=MAX_LINES, id="content")
        yield Static(id="run-keys")

    @property
    def conn(self):
        return self.app.conn

    @property
    def config(self):
        return self.app.config

    @property
    def run_dir(self) -> Path:
        return engine.run_dir(self.config, self.run_id)

    def on_mount(self) -> None:
        self.show_run()
        self.set_interval(1.0, self.tick)

    def show_run(self) -> None:
        """Build the graph of `self.run_id` and put the cursor on the node that matters."""
        run = db.get_run(self.conn, self.run_id)
        self.nodes, self.edges = self.load_graph(run)
        self.lines = layout(self.nodes, self.edges)
        self.load()
        graph = self.query_one("#graph", OptionList)
        graph.clear_options()
        self.query_one("#content", Log).clear()
        options = [Option(self.run_prompt(), id=RUN_ENTRY)]
        for line in self.lines:
            if line.kind == "node":
                options.append(Option(self.node_prompt(line), id=line.node))
            else:
                options.append(Option(f"{line.prefix}{line.text}", disabled=True))
        graph.add_options(options)
        status = self.row.status if self.row else ""
        self.select(first_node(self.steps, status) or RUN_ENTRY)
        self.timeline_keys = []
        self.refresh_timeline()
        self.pane = "graph"
        self.show_pane()
        self.master().focus()
        self.render_panel()

    def load_graph(self, run: db.RunRow | None) -> tuple[list[str], list[GraphEdge]]:
        """The flow's graph from its folder; without it (gone or broken), the nodes the run went
        through, in order, without edges."""
        self.graph_loaded = False
        try:
            spec = load_flow(run.flow, run.flow_dir)
            drawn = spec.build(FlowContext(None, None, None)).compile().get_graph()
            self.mermaid = graph_view.mermaid_text(drawn)
            graph = flow_graph(spec)
            self.graph_loaded = True
            return graph
        except Exception:  # any broken flow still shows the steps it ran
            steps = db.list_steps(self.conn, self.run_id)
            return step_order_graph(steps)

    def run_prompt(self) -> str:
        return f"◆ run{'':<{NAME_WIDTH - 4}} log·files"

    def node_prompt(self, line) -> Text:
        marks = round_marks(line.node, self.steps)
        if len(marks) > MAX_MARKS:
            marks = [f"{len(marks) - MAX_MARKS + 2}×…", *marks[-(MAX_MARKS - 2) :]]
        marks = " ".join(marks)
        gate = " gate" if is_gate(line.node, self.steps) else ""
        running = [s for s in self.steps if s.node == line.node and s.ended_at is None]
        if running and self.row is not None and self.row.status == "running":
            gate += f" {short_duration(time.time() - running[-1].started_at)}"
        style = "" if reached(line.node, self.steps) else "dim"
        return Text(f"{line.prefix}{line.text:<{NAME_WIDTH}}{marks}{gate}", style=style)

    def select(self, node: str) -> None:
        graph = self.query_one("#graph", OptionList)
        index = graph.get_option_index(node) if node in self.node_ids() else 0
        graph.highlighted = index

    def node_ids(self) -> list[str]:
        return [RUN_ENTRY, *(line.node for line in self.lines if line.kind == "node")]

    # Data

    def load(self) -> bool:
        """Read the run, its steps, calls and commands; False when the run is gone."""
        run = db.get_run(self.conn, self.run_id)
        if run is None:
            return False
        now = time.time()
        self.steps = db.list_steps(self.conn, self.run_id)
        self.calls = db.list_calls(self.conn, self.run_id)
        self.commands = db.list_commands(self.conn, self.run_id)
        self.run = run
        graph = (self.nodes, self.edges) if self.graph_loaded else None
        self.row = build_row(run, run_display_status(run, now), self.steps, self.calls, now, graph)
        return True

    def tick(self) -> None:
        try:
            if not self.load():
                self.notify(f"run {self.run_id} is gone")
                self.dismiss_screen()
                return
            graph = self.query_one("#graph", OptionList)
            graph.replace_option_prompt(RUN_ENTRY, self.run_prompt())
            for line in self.lines:
                if line.kind == "node":
                    graph.replace_option_prompt(line.node, self.node_prompt(line))
            self.refresh_timeline()
            self.render_panel()
        except sqlite3.Error as exc:
            self.app.database_failed(exc)
            return
        self.app.database_ok()

    def node_writes_for(self, task_id: str) -> dict | None:
        """What one execution wrote; None until it is read. Read again (off the UI thread) only
        when the run has more steps than at the last read (a finished execution's writes never
        change)."""
        if (
            task_id not in self.writes
            and len(self.steps) != self.writes_steps
            and not self.writes_reading
        ):
            self.writes_reading = True
            self.read_writes(self.run_id, len(self.steps))
        return self.writes.get(task_id)

    @work(thread=True)
    def read_writes(self, run_id: str, steps: int) -> None:
        """Read every execution's writes from the checkpoint history, on its own connection."""
        try:
            with closing(sqlite3.connect(engine.db_path(self.config), timeout=30)) as conn:
                writes = node_writes(conn, run_id)
        except sqlite3.Error as exc:
            self.app.call_from_thread(self.app.database_failed, exc)
            writes = None
        self.app.call_from_thread(self.got_writes, run_id, writes, steps)

    def got_writes(self, run_id: str, writes: dict | None, steps: int) -> None:
        self.writes_reading = False
        # The screen closed, or `w` moved on to another run, while they were read.
        if not self.is_attached or run_id != self.run_id or writes is None:
            return
        self.writes, self.writes_steps = writes, steps
        self.render_panel()

    # The panel

    # The timeline

    def timeline_options(self) -> list[Option]:
        lines = timeline(self.steps, time.time())
        options = [Option(line.text, id=line.key) for line in lines]
        running = self.row is not None and self.row.status in ("running", "waiting")
        if running:
            options += [
                Option(f"  {text}", disabled=True)
                for text in next_lines(self.steps, self.nodes, self.edges)
            ]
        return options

    def refresh_timeline(self) -> None:
        """Bring the timeline up to date: new executions at the bottom; the cursor stays on its
        line, or follows the last execution when it was on it."""
        widget = self.query_one("#timeline", OptionList)
        options = self.timeline_options()
        keys = [o.id for o in options]
        if keys == self.timeline_keys:
            for option in options:
                if option.id:
                    widget.replace_option_prompt(option.id, option.prompt)
            return
        executions_before = [k for k in self.timeline_keys if k]
        on = (
            widget.get_option_at_index(widget.highlighted).id
            if widget.highlighted is not None
            else None
        )
        followed = on is None or (executions_before and on == executions_before[-1])
        widget.clear_options()
        widget.add_options(options)
        self.timeline_keys = keys
        executions_now = [k for k in keys if k]
        if not executions_now:
            return
        wanted = executions_now[-1] if followed or on not in executions_now else on
        widget.highlighted = widget.get_option_index(wanted)

    def timeline_key_of_selection(self) -> str | None:
        """The timeline line of the selected node and round (the node's last when it is the run)."""
        mine = [k for k in self.timeline_keys if k and k.rpartition("#")[0] == self.node]
        if not mine:
            return None
        _, number, _ = self.execution()
        return f"{self.node}#{number}"

    def show_pane(self) -> None:
        graph = self.query_one("#graph", OptionList)
        timeline_list = self.query_one("#timeline", OptionList)
        details = self.in_details()  # hiding the focused pane would move the focus
        timeline_list.display = self.pane == "timeline"
        graph.display = self.pane == "graph"
        if not details:
            self.master().focus()

    def master(self) -> OptionList:
        return self.query_one(f"#{self.pane}", OptionList)

    def in_details(self) -> bool:
        return self.focused is self.query_one("#content", Log)

    def on_descendant_focus(self) -> None:
        self.render_panel()

    def action_timeline(self) -> None:
        if self.pane == "graph":
            self.pane = "timeline"
            self.show_pane()
            key = self.timeline_key_of_selection()
            if key in self.timeline_keys:
                widget = self.query_one("#timeline", OptionList)
                widget.highlighted = widget.get_option_index(key)
        else:
            self.pane = "graph"
            self.show_pane()
            self.select(self.node)
        self.render_panel()

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_list.id != self.pane:
            return
        if self.pane == "timeline":
            if event.option.id:
                node, _, number = event.option.id.rpartition("#")
                if event.option.id == self.timeline_key_of_selection():
                    return  # a rebuild re-highlights the same line: keep the expanded state
                self.node, self.round = node, int(number) - 1
                self.expanded = False
                self.render_panel()
            return
        if event.option.id and event.option.id != self.node:
            self.node = event.option.id
            self.round = None
            self.expanded = False
            self.render_panel()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.query_one("#content", Log).focus()

    def tabs(self) -> list[str]:
        if self.node == RUN_ENTRY:
            return list(RUN_TABS)
        agent = any(c.node == self.node for c in self.calls)
        return node_tabs(agent, is_gate(self.node, self.steps))

    def tab(self) -> str:
        tabs = self.tabs()
        current = self.tab_by_node.get(self.node)
        return current if current in tabs else tabs[0]

    def execution(self) -> tuple[str | None, int, int]:
        """(task id, round number from 1, number of rounds) of the selected node."""
        ids = list(executions(self.node, self.steps))
        if not ids:
            return None, 0, 0
        index = len(ids) - 1 if self.round is None else max(0, min(self.round, len(ids) - 1))
        return ids[index], index + 1, len(ids)

    def render_panel(self) -> None:
        if self.row is None:
            return
        row = self.row
        rounds = "" if row.rounds is None else f" · round {row.rounds}"
        cost = "" if row.cost is None else f" · ${cost_text(row.cost)}"
        self.query_one("#header", Static).update(
            f"{row.alias or row.run_id} · {row.flow} · {status_text(row.status)}{rounds} · "
            f"{short_duration(row.time_s)}{cost}"
        )
        self.query_one("#header-track", Static).update(styled_track(row.marks, row.status))
        current = self.tab()
        tabs = Text()
        for name in self.tabs():
            tabs.append(
                f"[{name}]" if name == current else f" {name} ",
                "bold reverse" if name == current else "",
            )
            tabs.append("  ")
        if self.in_details():
            tabs.append("    ←/→ tabs", "dim")
        self.query_one("#tabs", Static).update(tabs)
        task_id, number, total = self.execution()
        panel = self.query_one("#panel")
        panel.border_title = "run" if self.node == RUN_ENTRY else self.node
        self.render_rounds(number, total)
        self.query_one("#title", Static).update(self.title_text(task_id, number))
        key = (self.node, task_id, current, self.expanded)
        data = self.data_key(current)
        rebuilt = key != self.source_key or data != self.source_data
        if key != self.source_key:
            self.shown = []
            self.query_one("#content", Log).clear()
        if rebuilt:
            # The same view with new data keeps what is shown: only the change is written.
            self.source = self.make_source(current, task_id)
            self.source_key, self.source_data = key, data
        grew = self.source.read()
        if rebuilt or grew:
            self.show_lines(self.source.lines())
        self.query_one("#run-keys", Static).update(self.keys_text(total))

    def render_rounds(self, number: int, total: int) -> None:
        """The round strip above the round's frame: picking a round changes everything in it."""
        strip = self.query_one("#rounds", Static)
        box = self.query_one("#round-box")
        strip.display = total > 0
        box.border_title = f"round {number} of {total}" if total else None
        if not total:
            return
        text = Text("round ", style="dim")
        for label, mark, selected in round_cells(round_marks(self.node, self.steps), number - 1):
            cell = f"{label} {mark}".strip()
            if selected:
                text.append(f"[{cell}]", style="bold reverse")
            else:
                text.append(f" {label} ")
                text.append(f"{mark} " if mark else "", style=MARK_STYLES.get(mark, ""))
            text.append("  ")
        if total > 1:
            text.append("   [ ] round", style="dim")
        strip.update(text)

    def data_key(self, tab: str) -> tuple:
        """What the tab's lines are built from, besides the files it follows: the run's status,
        steps, commands, calls and the writes read. The run's log follows its file only."""
        if self.node == RUN_ENTRY and tab == "log":
            return ()
        return (
            self.row.status,
            tuple((s.seq, s.status, s.ended_at) for s in self.steps),
            tuple((c.seq, c.status) for c in self.commands),
            tuple((c.seq, c.status) for c in self.calls),
            self.writes_steps,
        )

    def expandable(self) -> bool:
        """The commands tab of an execution with a command log to show."""
        task_id, _, _ = self.execution()
        if self.node == RUN_ENTRY or task_id is None or self.tab() != "commands":
            return False
        return any(c.log for c in commands_for(self.commands, task_id, self.node))

    def keys_text(self, rounds: int) -> str:
        """The keys that do something for this run and node, and only those."""
        status = self.row.status
        if self.in_details():
            keys = ["↑/↓ scroll", "←/→ tab", f"esc {self.pane}"]
        else:
            keys = ["↑/↓ node", "→ details"]
        if rounds > 1:
            keys.append("[ ] round")
        if self.in_details() and self.expandable():
            keys.append("enter collapse" if self.expanded else "enter expand")
        if self.tab_files():
            keys.append("o open")
        if status == "waiting":
            keys.append("a answer")
        if (resume := resume_key(status)) is not None:
            keys.append(resume)
        keys.append("t graph" if self.pane == "timeline" else "t timeline")
        if status != "running":
            keys.append("d delete")
        if self.app.next_waiting_after(self.run_id) is not None:
            keys.append("w next waiting")
        if self.mermaid:
            keys.append("g graph-in-browser")
        return "  ".join([*keys, "? help"])

    def title_text(self, task_id: str | None, number: int) -> str:
        if self.node == RUN_ENTRY:
            return f"{self.run_id} · created {created_text(self.run.created_at)}"
        if task_id is None:
            return "not run yet"
        return execution_state(self.node, self.steps, task_id, number, self.row.status, time.time())

    def show_lines(self, lines: list[str]) -> None:
        """Write only what is new when the lines grew; rewrite them when they changed."""
        log = self.query_one("#content", Log)
        lines = [line or " " for line in lines]  # Log drops empty lines
        if lines == self.shown:
            return
        if lines[: len(self.shown)] == self.shown:
            log.write_lines(lines[len(self.shown) :])
        else:
            log.clear()
            log.write_lines(lines)
        self.shown = list(lines)

    def make_source(self, tab: str, task_id: str | None) -> Source:
        if self.node == RUN_ENTRY:
            return self.run_source(tab)
        if task_id is None:
            return Source.of(["(this node has not run yet)"])
        source = self.node_source(tab, task_id)
        failure = failure_lines(self.steps, self.row.status, self.run.error, task_id)
        source.parts.insert(0, Part(failure))
        return source

    def run_source(self, tab: str) -> Source:
        if tab == "log":
            log = self.run_dir / detach.LOG_NAME
            if not log.exists():
                return Source.of(["(no run.log: the run was not started with --detach)"])
            return Source([Part([], Tail(log, MAX_LINES))])
        if tab == "files":
            files = artifact_files(self.run_dir)
            return Source.of([f"{p:<50} {_size(n)}" for p, n in files] or ["(no artifacts)"])
        state = deletion.latest_state(self.config, self.run_id)
        return Source.of(state_lines(state) or ["(no state yet)"])

    def node_source(self, tab: str, task_id: str) -> Source:
        if tab == "gate":
            return Source.of(self.gate_lines(task_id))
        if tab == "trace":
            calls = self.execution_calls(task_id)
            if not calls:
                return Source.of(["(no agent call in this round)"])
            return Source(
                [
                    Part(
                        [f"── call {c.seq:03d} · {c.role} · {c.status}"],
                        Tail(call_path(self.run_dir, c), MAX_LINES),
                        is_trace=True,
                    )
                    for c in calls
                ]
            )
        if tab == "commands":
            return Source.of(self.command_lines(task_id))
        writes = self.node_writes_for(task_id)
        if writes is None:
            if not any(s.task_id for s in self.steps):
                return Source.of(["(this run's steps have no task ids: nothing to show)"])
            return Source.of(["(nothing written yet)"])
        if tab == "state":
            return Source.of(state_lines(writes) or ["(it wrote nothing)"])
        files = files_written(writes, self.run_dir)
        return Source.of([f"{p:<50} {_size(n)}" for p, n in files] or ["(no files)"])

    def execution_calls(self, task_id: str) -> list[db.CallRow]:
        return execution_calls(self.calls, self.node, task_id)

    def command_lines(self, task_id: str) -> list[str]:
        now = time.time()
        lines = []
        for c in commands_for(self.commands, task_id, self.node):
            lines.append(f"step  {command_line(c, now)}")
            if self.expanded and c.log:
                lines += [f"      {line}" for line in self.log_tail(c.log)]
        for c in self.execution_calls(task_id):
            lines += [f"agent $ {cmd}" for cmd in agent_commands_in(call_path(self.run_dir, c))]
        if not lines:
            return ["(no commands)"]
        if not self.expanded:
            lines.append("  ▸ enter to expand the output")
        return lines

    def log_tail(self, rel: str) -> list[str]:
        path = self.run_dir / rel
        if not path.exists():
            return []
        return path.read_text(errors="replace").splitlines()[-EXPANDED_LINES:]

    def gate_lines(self, task_id: str) -> list[str]:
        if open_gate(self.steps, self.row.status) != task_id:
            writes = self.node_writes_for(task_id) or {}
            return ["answered:", *state_lines(writes)] if writes else ["(answered)"]
        if self.gate_payload is None or self.gate_payload[0] != task_id:
            try:
                payload, _ = engine.waiting_gate(self.config, self.run)
            except FlowError as exc:
                return [f"error: {exc}"]
            self.gate_payload = (task_id, payload)
        payload = self.gate_payload[1]
        lines = [payload["message"], ""]
        lines += [f"{k}: {self.run_dir / v}" for k, v in payload["artifacts"].items()]
        return [*lines, "", "a answers it"]

    # Keys

    def action_back(self) -> None:
        if self.in_details():
            self.master().focus()
        else:
            self.dismiss_screen()

    def action_left(self) -> None:
        if not self.in_details():
            return
        if self.tabs().index(self.tab()) == 0:
            self.master().focus()
        else:
            self.action_tab(-1)

    def action_right(self) -> None:
        if self.in_details():
            self.action_tab(1)
        else:
            self.query_one("#content", Log).focus()

    def action_expand(self) -> None:
        if not self.in_details() or not self.expandable():
            return
        self.expanded = not self.expanded
        self.source_key = None
        self.render_panel()

    def dismiss_screen(self) -> None:
        if self.app.screen is self:
            self.app.pop_screen()

    def action_round(self, step: int) -> None:
        _, number, total = self.execution()
        if total <= 1:
            return
        self.round = max(0, min(number - 1 + step, total - 1))
        self.render_panel()

    def action_tab(self, step: int) -> None:
        tabs = self.tabs()
        index = max(0, min(tabs.index(self.tab()) + step, len(tabs) - 1))
        self.tab_by_node[self.node] = tabs[index]
        self.render_panel()

    def action_answer(self) -> None:
        self.app.answer_run(self.row)

    def action_resume(self) -> None:
        self.app.resume_run(self.row)

    def action_delete(self) -> None:
        self.app.delete_run(self.row, confirmed=self.dismiss_screen)

    def action_next_waiting(self) -> None:
        later = self.app.next_waiting_after(self.run_id)
        if later is None:
            self.notify("no other run is waiting")
            return
        self.reset(later)
        self.show_run()

    def action_graph(self) -> None:
        if not self.mermaid:
            self.notify("the flow cannot be loaded, so there is no graph", severity="warning")
            return
        mermaid = self.mermaid if self.node == RUN_ENTRY else highlight(self.mermaid, self.node)
        page = self.config.home / "graphs" / f"{self.run_id}.html"
        graph_view.write_page(page, mermaid, f"{self.row.alias or self.run_id}")
        self.open_page(page)

    def open_page(self, page: Path) -> None:
        self.app.run_opener([graph_view.opener_command(self.config), str(page)])

    def action_open(self) -> None:
        if files := self.tab_files():
            self.app.pick_file_to_open(files)

    def tab_files(self) -> list[tuple[str, Path]]:
        """What the `o` key offers: the files the current tab lists, as (label, path)."""
        tab = self.tab()
        if tab not in ("files", "gate"):
            return []
        if self.node == RUN_ENTRY:
            return self.sized(artifact_files(self.run_dir)) if tab == "files" else []
        task_id, _, _ = self.execution()
        if task_id is None:
            return []
        if tab == "gate":
            if (
                open_gate(self.steps, self.row.status) != task_id
                or self.gate_payload is None
                or self.gate_payload[0] != task_id
            ):
                return []
            return gate_files(self.gate_payload[1], self.run_dir)
        writes = self.node_writes_for(task_id)
        return self.sized(files_written(writes, self.run_dir)) if writes else []

    def sized(self, files: list[tuple[str, int]]) -> list[tuple[str, Path]]:
        return [(f"{p:<50} {_size(n)}", self.run_dir / p) for p, n in files]
