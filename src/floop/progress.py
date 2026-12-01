# ABOUTME: A run's progress track: one mark per node of its flow in the run screen's graph order,
# ABOUTME: nodes of an earlier pass (before a loop went back) shown as not reached, and its text.
from floop.db import StepRow
from floop.overview import STATUS_MARKS
from floop.run_graph import END, START, GraphEdge, back_edges, graph_order, graph_successors
from floop.step_rows import executions

NOT_REACHED = "·"
CONNECTOR = "─"
MAX_CONNECTED = 6
"""Tracks with more marks than this are shown without connectors."""


def track_order(nodes: list[str], edges: list[GraphEdge]) -> list[str]:
    """The track's node order: the run screen's graph order."""
    return graph_order(nodes, edges)


def _ancestors(nodes: list[str], edges: list[GraphEdge]) -> dict[str, set[str]]:
    """Each node's forward ancestors: the nodes it is reachable from along edges that are not
    back edges (the run screen's back edges), itself left out."""
    successors = graph_successors([START, *nodes, END], edges)
    back = back_edges(successors)
    parents: dict[str, set[str]] = {n: set() for n in successors}
    for source, targets in successors.items():
        for target in targets:
            if (source, target) not in back:
                parents[target].add(source)
    found: dict[str, set[str]] = {}
    for node in nodes:
        seen: set[str] = set()
        pending = list(parents[node])
        while pending:
            parent = pending.pop()
            if parent not in seen:
                seen.add(parent)
                pending.extend(parents[parent])
        seen.discard(node)
        found[node] = seen
    return found


def track_marks(
    nodes: list[str], edges: list[GraphEdge], steps: list[StepRow], status: str
) -> list[str]:
    """One mark per node in `nodes`, which must already be in display order (`track_order`):
    `✓` done, `✗` failed or killed, the run status's mark (`overview.STATUS_MARKS`) for an open
    step, `·` for a node not executed or stale (a forward ancestor started its latest execution
    after the node's latest started). Then, if the run is not done and no node has the status
    mark, the last step's node (or the first node, with no steps) gets it."""
    status_mark = STATUS_MARKS.get(status)
    starts: dict[str, float] = {}
    marks: dict[str, str] = {}
    for node in nodes:
        found = list(executions(node, steps).values())
        if not found:
            marks[node] = NOT_REACHED
            continue
        rows = found[-1]
        starts[node] = min(r.started_at for r in rows)
        last = rows[-1]
        if last.status in ("failed", "killed"):
            marks[node] = "✗"
        elif last.status == "done" and last.ended_at is not None:
            marks[node] = "✓"
        elif status != "done" and status_mark is not None:
            marks[node] = status_mark
        else:
            marks[node] = "●"  # as the run screen marks an open step
    ancestors = _ancestors(nodes, edges)
    for node, start in starts.items():
        if any(starts.get(a, start) > start for a in ancestors[node]):
            marks[node] = NOT_REACHED
    if status != "done" and status_mark is not None and status_mark not in marks.values():
        ordered = sorted(steps, key=lambda s: s.seq)
        last_node = ordered[-1].node if ordered else (nodes[0] if nodes else None)
        if last_node in marks:
            marks[last_node] = status_mark
    return [marks[n] for n in nodes]


def track_text(marks: list[str]) -> str:
    """The marks joined by `─`, or side by side when there are more than six."""
    return (CONNECTOR if len(marks) <= MAX_CONNECTED else "").join(marks)
