# ABOUTME: The `floop tui` run screen: the flow's graph with a mark per round on the left, the
# ABOUTME: selected node's tabs (gate, trace, commands, state, files; the run's log), live.
import subprocess
import time
from dataclasses import dataclass, field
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
from floop.agents.stream import parse
from floop.context import FlowContext
from floop.discovery import FlowError, load_flow
from floop.node_state import node_writes
from floop.overview import (
    OverviewRow,
    build_row,
    cost_text,
    created_text,
    resume_key,
    short_duration,
    status_text,
)
from floop.run_detail import (
    RUN_TABS,
    Tail,
    agent_commands,
    artifact_files,
    call_path,
    command_line,
    commands_for,
    executions,
    files_written,
    node_tabs,
    state_lines,
    trace_lines,
)
from floop.run_graph import GraphEdge, flow_graph, highlight, is_gate, layout, reached, round_marks
from floop.run_graph import start_node as first_node
from floop.run_status import run_display_status
from floop.step_rows import format_duration

RUN_ENTRY = "__run__"
MAX_LINES = 5000
# Lines of a command's log shown under it when the commands are expanded.
EXPANDED_LINES = 200
NAME_WIDTH = 16
# Round marks shown per node; more rounds show a count and the last ones.
MAX_MARKS = 8


@dataclass
class Part:
    """Fixed lines, then the lines of a growing file (a log, or a trace whose new lines are
    formatted as trace lines)."""

    fixed: list[str]
    tail: Tail | None = None
    is_trace: bool = False
    collected: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        if self.tail is not None:
            new = self.tail.read_new()
            if new:
                self.collected += trace_lines(new) if self.is_trace else new
        return self.fixed + self.collected


@dataclass
class Source:
    """The lines of one tab of one execution, part after part."""

    parts: list[Part] = field(default_factory=list)

    @classmethod
    def of(cls, lines: list[str]) -> "Source":
        return cls([Part(lines)])

    def lines(self) -> list[str]:
        return [line for part in self.parts for line in part.lines()]


def _size(n: int) -> str:
    return f"{n} B" if n < 1024 else f"{n / 1024:.1f} KB"


class RunScreen(Screen):
    """One run: `↑/↓` node, `←/→` tab, `[`/`]` round, `enter` expands commands, `esc` back."""

    BINDINGS = [
        Binding("escape", "back", "Back"),
        Binding("left", "tab(-1)", "Previous tab"),
        Binding("right", "tab(1)", "Next tab"),
        Binding("left_square_bracket", "round(-1)", "Previous round"),
        Binding("right_square_bracket", "round(1)", "Next round"),
        Binding("a", "answer", "Answer"),
        Binding("r", "resume", "Resume"),
        Binding("d", "delete", "Delete"),
        Binding("w", "next_waiting", "Next waiting"),
        Binding("g", "graph", "Graph in browser"),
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
        self.source: Source | None = None
        self.source_key: tuple | None = None
        self.shown: list[str] = []
        self.mermaid = ""
        self.gate_payload: dict | None = None

    # Layout

    def compose(self) -> ComposeResult:
        with Horizontal(id="run-top"):
            yield Static(id="header")
            yield Static("esc back", id="header-keys")
        with Horizontal(id="run-body"):
            graph = OptionList(id="graph")
            graph.border_title = "Graph"
            yield graph
            with Vertical(id="panel"):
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
        nodes, edges = self.load_graph(run)
        self.lines = layout(nodes, edges)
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
        graph.focus()
        self.render_panel()

    def load_graph(self, run: db.RunRow | None) -> tuple[list[str], list[GraphEdge]]:
        """The flow's graph from its folder; without it (gone or broken), the nodes the run went
        through, in order, without edges."""
        try:
            spec = load_flow(run.flow, run.flow_dir)
            drawn = spec.build(FlowContext(None, None, None)).compile().get_graph()
            self.mermaid = graph_view.mermaid_text(drawn)
            return flow_graph(spec)
        except Exception:  # any broken flow still shows the steps it ran
            steps = db.list_steps(self.conn, self.run_id)
            return list(dict.fromkeys(s.node for s in steps)), []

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
        self.row = build_row(run, run_display_status(run, now), self.steps, self.calls, now)
        return True

    def tick(self) -> None:
        if not self.load():
            self.notify(f"run {self.run_id} is gone")
            self.dismiss_screen()
            return
        graph = self.query_one("#graph", OptionList)
        graph.replace_option_prompt(RUN_ENTRY, self.run_prompt())
        for line in self.lines:
            if line.kind == "node":
                graph.replace_option_prompt(line.node, self.node_prompt(line))
        self.render_panel()

    def node_writes_for(self, task_id: str) -> dict | None:
        """What one execution wrote. Read again only when the run has more steps than at the
        last read (a finished execution's writes never change)."""
        if task_id not in self.writes and len(self.steps) != self.writes_steps:
            self.writes = node_writes(self.conn, self.run_id)
            self.writes_steps = len(self.steps)
        return self.writes.get(task_id)

    # The panel

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if event.option.id and event.option.id != self.node:
            self.node = event.option.id
            self.round = None
            self.expanded = False
            self.render_panel()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if not self.expandable():
            return
        self.expanded = not self.expanded
        self.source_key = None
        self.render_panel()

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
        ids = executions(self.node, self.steps)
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
        current = self.tab()
        tabs = Text()
        for name in self.tabs():
            tabs.append(
                f"[{name}]" if name == current else f" {name} ",
                "bold reverse" if name == current else "",
            )
            tabs.append("  ")
        tabs.append("    ←/→ tabs", "dim")
        self.query_one("#tabs", Static).update(tabs)
        task_id, number, total = self.execution()
        panel = self.query_one("#panel")
        panel.border_title = "run" if self.node == RUN_ENTRY else self.node
        self.query_one("#title", Static).update(self.title_text(task_id, number, total))
        key = (self.node, task_id, current, self.expanded)
        if key != self.source_key:
            self.source = self.make_source(current, task_id)
            self.source_key = key
            self.shown = []
            self.query_one("#content", Log).clear()
        self.show_lines(self.source.lines() if self.source else [])
        self.query_one("#run-keys", Static).update(self.keys_text(total))

    def expandable(self) -> bool:
        """The commands tab of an execution with a command log to show."""
        task_id, _, _ = self.execution()
        if self.node == RUN_ENTRY or task_id is None or self.tab() != "commands":
            return False
        return any(c.log for c in commands_for(self.commands, task_id, self.node))

    def keys_text(self, rounds: int) -> str:
        """The keys that do something for this run and node, and only those."""
        status = self.row.status
        keys = ["↑/↓ node", "←/→ tab"]
        if rounds > 1:
            keys.append("[ ] round")
        if self.expandable():
            keys.append("enter collapse" if self.expanded else "enter expand")
        if status == "waiting":
            keys.append("a answer")
        if (resume := resume_key(status)) is not None:
            keys.append(resume)
        if status != "running":
            keys.append("d delete")
        if self.app.next_waiting_after(self.run_id) is not None:
            keys.append("w next waiting")
        if self.mermaid:
            keys.append("g graph-in-browser")
        return "  ".join([*keys, "? help"])

    def title_text(self, task_id: str | None, number: int, total: int) -> str:
        if self.node == RUN_ENTRY:
            return f"{self.run_id} · created {created_text(self.run.created_at)}"
        if task_id is None:
            return f"{self.node} · not run yet"
        rows = [s for s in self.steps if s.task_id == task_id or f"seq:{s.seq}" == task_id]
        last = rows[-1]
        if last.status == "waiting" and last is self.steps[-1] and self.row.status == "waiting":
            since = last.ended_at or last.started_at
            state = f"● waiting for an answer, {format_duration(time.time() - since)}"
        elif last.ended_at is None:
            state = f"● {format_duration(time.time() - last.started_at)}"
        else:
            mark = round_marks(self.node, self.steps)[number - 1]
            state = f"{mark} {last.status} {format_duration(last.ended_at - rows[0].started_at)}"
        return f"{self.node} · round {number} of {total} · {state}"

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

    def failure_lines(self, task_id: str | None) -> list[str]:
        """The run's error, on the execution that failed."""
        if self.row.status not in ("failed", "dead") or task_id is None:
            return []
        failed = [s for s in self.steps if s.status in ("failed", "killed")]
        if not failed or (failed[-1].task_id or f"seq:{failed[-1].seq}") != task_id:
            return []
        lines = [f"error: {self.run.error}"] if self.run.error else [f"✗ {failed[-1].status}"]
        return [*lines, "", "The run stopped here. r resumes it from the last checkpoint.", ""]

    def make_source(self, tab: str, task_id: str | None) -> Source:
        if self.node == RUN_ENTRY:
            return self.run_source(tab)
        if task_id is None:
            return Source.of(["(this node has not run yet)"])
        source = self.node_source(tab, task_id)
        source.parts.insert(0, Part(self.failure_lines(task_id)))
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
        if task_id.startswith("seq:"):
            return [c for c in self.calls if c.node == self.node]
        return [c for c in self.calls if c.task_id == task_id]

    def command_lines(self, task_id: str) -> list[str]:
        now = time.time()
        lines = []
        for c in commands_for(self.commands, task_id, self.node):
            lines.append(f"step  {command_line(c, now)}")
            if self.expanded and c.log:
                lines += [f"      {line}" for line in self.log_tail(c.log)]
        for c in self.execution_calls(task_id):
            path = call_path(self.run_dir, c)
            if path.exists():
                with path.open() as f:
                    lines += [f"agent $ {cmd}" for cmd in agent_commands(parse(f))]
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
        waiting = [s for s in self.steps if s.status == "waiting"]
        open_gate = (
            self.row.status == "waiting"
            and waiting
            and (waiting[-1].task_id or f"seq:{waiting[-1].seq}") == task_id
        )
        if not open_gate:
            writes = self.node_writes_for(task_id) or {}
            return ["answered:", *state_lines(writes)] if writes else ["(answered)"]
        if self.gate_payload is None:
            try:
                self.gate_payload, _ = engine.waiting_gate(self.config, self.run)
            except FlowError as exc:
                return [f"error: {exc}"]
        payload = self.gate_payload
        lines = [payload["message"], ""]
        lines += [f"{k}: {self.run_dir / v}" for k, v in payload["artifacts"].items()]
        return [*lines, "", "a answers it"]

    # Keys

    def action_back(self) -> None:
        self.dismiss_screen()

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
        self.tab_by_node[self.node] = tabs[(tabs.index(self.tab()) + step) % len(tabs)]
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
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(graph_view.html_page(mermaid, f"{self.row.alias or self.run_id}"))
        self.open_page(page)

    @work(thread=True)
    def open_page(self, page: Path) -> None:
        opener = graph_view.opener_command(self.config)
        result = subprocess.run(
            [opener, str(page)], capture_output=True, text=True, stdin=subprocess.DEVNULL
        )
        if result.returncode != 0:
            self.app.call_from_thread(
                self.notify, f"{opener} failed: {result.stderr.strip()}", severity="error"
            )
