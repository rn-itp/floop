# ABOUTME: The run screen's graph list: a flow's nodes in run order with loop brackets and sibling
# ABOUTME: prefixes, each node's per-round marks from its step rows, and a highlighted Mermaid text.
import string
from dataclasses import dataclass
from typing import Literal

from floop.context import FlowContext
from floop.db import StepRow
from floop.discovery import FlowSpec

START = "__start__"
END = "__end__"
LOOP_START = "┌▶"
LOOP_BAR = "│ "
LOOP_END = "└─"
LOOP_GOES_ON = "├─"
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


def _successors(nodes: list[str], edges: list[GraphEdge]) -> dict[str, list[str]]:
    known = set(nodes)
    successors: dict[str, list[str]] = {n: [] for n in nodes}
    for e in edges:
        if e.source in known and e.target in known:
            successors[e.source].append(e.target)
    return successors


def _back_edges(successors: dict[str, list[str]]) -> set[tuple[str, str]]:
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


def _order(nodes: list[str], edges: list[GraphEdge]) -> list[str]:
    """Nodes reachable from the start, each after every node with a forward edge into it (ties in
    the order they became ready), then the unreached ones in `nodes` order."""
    successors = _successors(nodes, edges)
    back = _back_edges(successors)
    reachable: set[str] = set()
    pending = [START] if START in successors else []
    while pending:
        node = pending.pop()
        if node not in reachable:
            reachable.add(node)
            pending.extend(successors[node])
    incoming = {n: 0 for n in reachable}
    for source in reachable:
        for target in successors[source]:
            if (source, target) not in back:
                incoming[target] += 1
    order: list[str] = []
    ready = [START] if START in reachable else []
    while ready:
        node = ready.pop(0)
        order.append(node)
        for target in successors[node]:
            if (node, target) in back:
                continue
            incoming[target] -= 1
            if incoming[target] == 0:
                ready.append(target)
    order += [n for n in nodes if n not in order]
    return [n for n in order if n not in (START, END)]


def _sibling_marks(order: list[str], edges: list[GraphEdge]) -> dict[str, str]:
    """`┌ `, `├ `, `└ ` for the targets of a node's unconditional fan-out (they run together)."""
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
    return marks


def layout(nodes: list[str], edges: list[GraphEdge]) -> list[GraphLine]:
    """One line per drawn node in run order, plus a `loop` line after each node that loops back.
    The prefix is a loop column (when there are loops) then a sibling column (when there are
    siblings); overlapping loops share the one bar."""
    order = _order(nodes, edges)
    position = {n: i for i, n in enumerate(order)}
    loops = [
        e
        for e in edges
        if e.source in position
        and e.target in position
        and position[e.target] <= position[e.source]
    ]
    spans = [(position[e.target], position[e.source]) for e in loops]
    siblings = _sibling_marks(order, edges)
    sibling_width = 2 if siblings else 0

    def loop_column(index: int) -> str:
        if not spans:
            return ""
        if any(start == index for start, _ in spans):
            return LOOP_START
        if any(start < index <= end for start, end in spans):
            return LOOP_BAR
        return "  "

    lines: list[GraphLine] = []
    for index, node in enumerate(order):
        sibling = siblings.get(node, "  ") if siblings else ""
        lines.append(GraphLine("node", node, node, loop_column(index) + sibling))
        for e in loops:
            if position[e.source] != index:
                continue
            goes_on = any(start <= index < end for start, end in spans)
            text = f"↺ {e.label or f'{e.source} → {e.target}'}"
            prefix = (LOOP_GOES_ON if goes_on else LOOP_END) + " " * sibling_width
            lines.append(GraphLine("loop", None, text, prefix))
    return lines


def _executions(node: str, steps: list[StepRow]) -> list[list[StepRow]]:
    """A node's step rows grouped by execution (task id; a row without one is its own)."""
    groups: dict[object, list[StepRow]] = {}
    for s in sorted(steps, key=lambda s: s.seq):
        if s.node == node:
            key = s.task_id if s.task_id is not None else ("seq", s.seq)
            groups.setdefault(key, []).append(s)
    return list(groups.values())


def _mark(row: StepRow) -> str:
    if row.status in ("failed", "killed"):
        return "✗"
    if row.status == "done" and row.ended_at is not None:
        return "✓"
    return "●"


def round_marks(node: str, steps: list[StepRow]) -> list[str]:
    """One mark per execution of `node`: ✓ done, ● running or waiting, ✗ failed or killed."""
    return [_mark(rows[-1]) for rows in _executions(node, steps)]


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
