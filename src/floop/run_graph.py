# ABOUTME: The run screen's graph list: a flow's nodes in run order with loop brackets and sibling
# ABOUTME: prefixes, each node's per-round marks from its step rows, and a highlighted Mermaid text.
import string
from dataclasses import dataclass
from typing import Literal

from floop.context import FlowContext
from floop.db import StepRow
from floop.discovery import FlowSpec
from floop.step_rows import execution_id, executions, format_duration

START = "__start__"
END = "__end__"
LOOP_START = "┌▶"
LOOP_BAR = "│ "
LOOP_END = "└─"
LOOP_GOES_ON = "├─"
ALTERNATIVE = "? "
HIGHLIGHT_CLASS = "classDef current fill:#f5c542,stroke:#333,stroke-width:2px;"


@dataclass(frozen=True)
class GraphEdge:
    source: str
    target: str
    conditional: bool
    label: str | None = None


@dataclass(frozen=True)
class GraphLine:
    kind: Literal["node", "loop"]
    node: str | None
    text: str
    prefix: str


def flow_graph(spec: FlowSpec) -> tuple[list[str], list[GraphEdge]]:
    """A flow's nodes and edges as LangGraph draws them, built without a run like `floop graph`."""
    drawn = spec.build(FlowContext(None, None, None)).compile().get_graph()
    edges = [
        GraphEdge(e.source, e.target, e.conditional, e.data if isinstance(e.data, str) else None)
        for e in drawn.edges
    ]
    return list(drawn.nodes), edges


def graph_successors(nodes: list[str], edges: list[GraphEdge]) -> dict[str, list[str]]:
    known = set(nodes)
    successors: dict[str, list[str]] = {n: [] for n in nodes}
    for e in edges:
        if e.source in known and e.target in known:
            successors[e.source].append(e.target)
    index = {n: i for i, n in enumerate(nodes)}
    for targets in successors.values():
        targets.sort(key=index.__getitem__)  # LangGraph sorts conditional edges by name
    return successors


def back_edges(successors: dict[str, list[str]]) -> set[tuple[str, str]]:
    """Edges that go back to a node still being visited in a depth-first walk from the start."""
    back: set[tuple[str, str]] = set()
    visiting: set[str] = set()
    finished: set[str] = set()

    def visit(node: str) -> None:
        visiting.add(node)
        for target in successors[node]:
            if target in visiting:
                back.add((node, target))
            elif target not in finished:
                visit(target)
        visiting.discard(node)
        finished.add(node)

    if START in successors:
        visit(START)
    return back


def graph_order(nodes: list[str], edges: list[GraphEdge]) -> list[str]:
    """Nodes reachable from the start, depth first: after a node comes its first successor whose
    forward predecessors are all placed, and so on along the chain, before a sibling starts. A
    node is always after every node with a forward edge into it. Then the unreached ones in
    `nodes` order."""
    successors = graph_successors(nodes, edges)
    back = back_edges(successors)
    reachable: set[str] = set()
    pending = [START] if START in successors else []
    while pending:
        node = pending.pop()
        if node not in reachable:
            reachable.add(node)
            pending.extend(successors[node])
    waiting = {n: 0 for n in reachable}
    for source in reachable:
        for target in successors[source]:
            if (source, target) not in back:
                waiting[target] += 1
    order: list[str] = []

    def place(node: str) -> None:
        order.append(node)
        for target in successors[node]:
            if (node, target) in back:
                continue
            waiting[target] -= 1
            if waiting[target] == 0:
                place(target)

    if START in reachable:
        place(START)
    order += [n for n in nodes if n not in order]
    return [n for n in order if n not in (START, END)]


def _sibling_marks(
    order: list[str], edges: list[GraphEdge], loops: list[GraphEdge]
) -> dict[str, str]:
    """The sibling column: `┌ `, `├ `, `└ ` for the targets of a node's unconditional fan-out (they
    run together), else `? ` for the targets of a node's conditional edges (only one runs; two or
    more of them)."""
    position = {n: i for i, n in enumerate(order)}
    groups: dict[str, list[str]] = {}
    for e in edges:
        if not e.conditional and e.target in position:
            group = groups.setdefault(e.source, [])
            if e.target not in group:
                group.append(e.target)
    marks: dict[str, str] = {}
    for group in groups.values():
        if len(group) < 2:
            continue
        group.sort(key=position.__getitem__)
        for i, node in enumerate(group):
            mark = "┌ " if i == 0 else "└ " if i == len(group) - 1 else "├ "
            marks.setdefault(node, mark)
    choices: dict[str, list[str]] = {}
    for e in edges:
        if e.conditional and e.target in position and e not in loops:
            choice = choices.setdefault(e.source, [])
            if e.target not in choice:
                choice.append(e.target)
    for choice in choices.values():
        if len(choice) >= 2:
            for node in choice:
                marks.setdefault(node, ALTERNATIVE)
    return marks


@dataclass(frozen=True)
class _Loop:
    start: int
    end: int
    sources: tuple[int, ...]
    column: int = 0


def _loop_columns(loops: list[GraphEdge], position: dict[str, int]) -> tuple[list[_Loop], int]:
    """One loop per back-edge target, with its column: a loop with no later loop overlapping it
    is in the inner column (1), the others share the outer one (0). One column when none nest."""
    by_target: dict[int, list[int]] = {}
    for e in loops:
        by_target.setdefault(position[e.target], []).append(position[e.source])
    spans = sorted(
        (start, max(sources), tuple(sorted(sources))) for start, sources in by_target.items()
    )
    found: list[_Loop] = []
    for i, (start, end, sources) in enumerate(spans):
        later = sum(1 for s2, e2, _ in spans[i + 1 :] if s2 <= end and start <= e2)
        found.append(_Loop(start, end, sources, 1 if later == 0 else 0))
    if not found:
        return [], 0
    if not any(loop.column == 0 for loop in found):
        found = [_Loop(lp.start, lp.end, lp.sources, 0) for lp in found]
        return found, 1
    return found, 2


def layout(nodes: list[str], edges: list[GraphEdge]) -> list[GraphLine]:
    """One line per drawn node in run order, plus a `loop` line after each node that loops back.
    The prefix is the loop columns (one per loop, two at most; the outer loops share the outer
    one) then a sibling column (when there are siblings or alternatives)."""
    order = graph_order(nodes, edges)
    position = {n: i for i, n in enumerate(order)}
    loop_edges = [
        e
        for e in edges
        if e.source in position
        and e.target in position
        and position[e.target] <= position[e.source]
    ]
    loops, width = _loop_columns(loop_edges, position)
    siblings = _sibling_marks(order, edges, loop_edges)
    sibling_width = 2 if siblings else 0

    def node_columns(index: int) -> str:
        cells = []
        for column in range(width):
            mine = [lp for lp in loops if lp.column == column]
            if any(lp.start == index for lp in mine):
                cells.append(LOOP_START)
            elif any(lp.start < index <= lp.end for lp in mine):
                cells.append(LOOP_BAR)
            else:
                cells.append("  ")
        return "".join(cells)

    def loop_columns(index: int, own: _Loop, later: list[_Loop]) -> str:
        """The columns of one back-edge line of loop `own`; `later` are the loops whose back-edge
        lines at this node come after it. Only `own`'s column gets the corner."""
        cells = []
        for column in range(width):
            mine = [lp for lp in loops if lp.column == column]
            if own.column == column:
                goes_on = own.start <= index < own.end or any(lp.column == column for lp in later)
                cells.append(LOOP_GOES_ON if goes_on else LOOP_END)
            elif any(lp.start <= index < lp.end for lp in mine) or any(
                lp.column == column for lp in later
            ):
                cells.append(LOOP_BAR)
            else:
                cells.append("  ")
        return "".join(cells)

    by_start = {lp.start: lp for lp in loops}
    lines: list[GraphLine] = []
    for index, node in enumerate(order):
        sibling = siblings.get(node, "  ") if siblings else ""
        lines.append(GraphLine("node", node, node, node_columns(index) + sibling))
        here = [e for e in loop_edges if position[e.source] == index]
        here.sort(key=lambda e: -by_start[position[e.target]].column)  # inner loops first
        for i, e in enumerate(here):
            own = by_start[position[e.target]]
            later = [by_start[position[x.target]] for x in here[i + 1 :]]
            text = f"↺ {e.label or f'{e.source} → {e.target}'}"
            lines.append(
                GraphLine("loop", None, text, loop_columns(index, own, later) + " " * sibling_width)
            )
    return lines


def _mark(row: StepRow) -> str:
    if row.status in ("failed", "killed"):
        return "✗"
    if row.status == "done" and row.ended_at is not None:
        return "✓"
    return "●"


def round_marks(node: str, steps: list[StepRow]) -> list[str]:
    """One mark per execution of `node`: ✓ done, ● running or waiting, ✗ failed or killed."""
    return [_mark(rows[-1]) for rows in executions(node, steps).values()]


@dataclass(frozen=True)
class TimelineLine:
    node: str
    number: int
    """The round: the execution's index (from 1) among the node's executions."""
    mark: str
    duration: str

    @property
    def key(self) -> str:
        return f"{self.node}#{self.number}"

    @property
    def text(self) -> str:
        return f"{self.node:<16} r{self.number} {self.mark} {self.duration}"


def timeline(steps: list[StepRow], now: float) -> list[TimelineLine]:
    """One line per execution in run order (a gate's wait and its answer are one execution): the
    node, its round, the mark and how long it took (so far, for an open one)."""
    ordered = sorted(steps, key=lambda s: s.seq)
    found: dict[tuple[str, str], list[StepRow]] = {}
    for s in ordered:
        found.setdefault((s.node, execution_id(s)), []).append(s)
    numbers: dict[str, int] = {}
    lines = []
    for (node, _), rows in found.items():
        numbers[node] = numbers.get(node, 0) + 1
        last = rows[-1]
        end = last.ended_at if last.ended_at is not None else now
        lines.append(
            TimelineLine(
                node, numbers[node], _mark(last), format_duration(end - rows[0].started_at)
            )
        )
    return lines


def next_lines(steps: list[StepRow], nodes: list[str], edges: list[GraphEdge]) -> list[str]:
    """One `next: …` line per node that runs or waits now: its successors in the graph (back edges
    too), `a | b` for the targets of conditional edges (one of them runs)."""
    known = set(nodes)
    index = {n: i for i, n in enumerate(nodes)}
    last: dict[str, StepRow] = {}
    for s in sorted(steps, key=lambda s: s.seq):
        last[s.node] = s
    current = [n for n, row in sorted(last.items(), key=lambda i: i[1].seq) if _mark(row) == "●"]
    lines = []
    for node in current:
        targets: dict[bool, list[str]] = {False: [], True: []}
        for e in sorted(edges, key=lambda e: index.get(e.target, len(index))):
            if e.source == node and e.target in known | {END}:
                name = "end" if e.target == END else e.target
                if name not in targets[e.conditional]:
                    targets[e.conditional].append(name)
        parts = [", ".join(targets[False]), " | ".join(targets[True])]
        lines.append("next: " + ", ".join(p for p in parts if p))
    return lines


def reached(node: str, steps: list[StepRow]) -> bool:
    """Whether the run has a step row for `node`."""
    return bool(round_marks(node, steps))


def is_gate(node: str, steps: list[StepRow]) -> bool:
    return any(s.node == node and s.status == "waiting" for s in steps)


def start_node(steps: list[StepRow], status: str) -> str | None:
    """The node the run screen's cursor starts on, for a run with this (display) status."""
    if not steps:
        return None
    ordered = sorted(steps, key=lambda s: s.seq)
    if status == "running":
        wanted = [s for s in ordered if s.ended_at is None]
    elif status == "waiting":
        wanted = [s for s in ordered if s.status == "waiting"]
    elif status in ("failed", "dead"):
        wanted = [s for s in ordered if s.status in ("failed", "killed")]
    else:
        wanted = []
    return (wanted or ordered)[-1].node


def _mermaid_id(node: str) -> str:
    """The id LangGraph's Mermaid gives a node: [a-zA-Z0-9_-] kept, others as `\\<hex>`."""
    allowed = string.ascii_letters + string.digits + "_-"
    return "".join(ch if ch in allowed else "\\" + format(ord(ch), "x") for ch in node)


def highlight(mermaid: str, node: str) -> str:
    """The Mermaid text with `node` coloured as the current node."""
    text = mermaid if mermaid.endswith("\n") else mermaid + "\n"
    return text + f"\t{HIGHLIGHT_CLASS}\n\tclass {_mermaid_id(node)} current;\n"
