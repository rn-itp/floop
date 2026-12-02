# ABOUTME: A run's progress track: one mark per node of its flow in the run screen's graph order,
# ABOUTME: earlier-pass nodes (before a loop went back) shown as not reached; a done run is one ✓.
from floop import overview  # a module import: overview imports this module too
from floop.db import StepRow
from floop.run_graph import GraphEdge, back_edges, graph_order, graph_successors
from floop.step_rows import executions

NOT_REACHED = "·"
CONNECTOR = "─"
MAX_CONNECTED = 6
"""Tracks with more marks than this are shown without connectors."""
MAX_CELLS = 12
"""Tracks with more marks than this show one mark per bucket of marks (`track_cells`)."""


def track_order(nodes: list[str], edges: list[GraphEdge]) -> list[str]:
    """The track's node order: the run screen's graph order."""
    return graph_order(nodes, edges)


def _ancestors(nodes: list[str], edges: list[GraphEdge]) -> dict[str, set[str]]:
    """Each node's forward ancestors: the nodes it is reachable from along edges that are not
    back edges (the run screen's back edges, from the flow's own node order), itself left out."""
    successors = graph_successors(nodes, edges)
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


def _stale(node: str, starts: dict[str, float], ancestors: dict[str, set[str]]) -> bool:
    """Whether the node is of an earlier pass: a forward ancestor started its latest execution
    after the node's latest started, and no node off the node's path (neither a forward ancestor
    nor a forward descendant) started after that ancestor, so the run has not left the path."""
    start = starts[node]
    off_path = [
        n for n in starts if n != node and n not in ancestors[node] and node not in ancestors[n]
    ]
    return any(
        starts[a] > start and not any(starts[n] > starts[a] for n in off_path)
        for a in ancestors[node]
        if a in starts
    )


def track_marks(
    nodes: list[str], edges: list[GraphEdge], steps: list[StepRow], status: str
) -> list[str]:
    """One mark per node in the track order (`track_order`); `nodes` is the flow's own node list
    (as `run_graph.flow_graph` gives it), so the back edges are the run screen's. `✓` done, `✗`
    failed or killed (`z` for killed in an asleep run), the run status's mark
    (`overview.STATUS_MARKS`) for an open step, `·` for a node not executed or stale (`_stale`).
    Then, if the run is not done and no node has the status mark, the node of the last step on
    the track (or the first node, with none) gets it. Without nodes, just the status mark. A done
    run is one `✓`: its marks would show the branches it did not take as `·`."""
    if status == "done":
        return ["✓"]
    order = track_order(nodes, edges)
    own_mark = status_mark(status)
    if not order:
        return [own_mark] if own_mark is not None else []
    starts: dict[str, float] = {}
    marks: dict[str, str] = {}
    for node in order:
        found = list(executions(node, steps).values())
        if not found:
            marks[node] = NOT_REACHED
            continue
        rows = found[-1]
        starts[node] = min(r.started_at for r in rows)
        last = rows[-1]
        if last.status == "killed" and status == "asleep":
            marks[node] = overview.STATUS_MARKS["asleep"]
        elif last.status in ("failed", "killed"):
            marks[node] = "✗"
        elif last.status == "done" and last.ended_at is not None:
            marks[node] = "✓"
        elif own_mark is not None:
            marks[node] = own_mark
        else:
            marks[node] = "●"  # as the run screen marks an open step
    ancestors = _ancestors(nodes, edges)
    for node in starts:
        if _stale(node, starts, ancestors):
            marks[node] = NOT_REACHED
    if own_mark is not None and own_mark not in marks.values():
        on_track = [s for s in sorted(steps, key=lambda s: s.seq) if s.node in marks]
        marks[on_track[-1].node if on_track else order[0]] = own_mark
    return [marks[n] for n in order]


def status_mark(status: str) -> str | None:
    """The mark the run status gives its track (`overview.STATUS_MARKS`); none for a done run."""
    return overview.STATUS_MARKS.get(status) if status != "done" else None


def track_cells(marks: list[str], status: str) -> list[str]:
    """The marks, or with more than `MAX_CELLS`, one mark per bucket: the marks split in order
    into `MAX_CELLS` buckets as even as possible (earlier buckets get the extra mark), each shown
    by its most important mark: the run status's mark, then `✗`, then any other mark but `·` and
    `✓`, then `·`, then `✓`."""
    if len(marks) <= MAX_CELLS:
        return list(marks)
    ranks = {status_mark(status): 0, "✗": 1, NOT_REACHED: 3, "✓": 4}
    size, extra = divmod(len(marks), MAX_CELLS)
    cells = []
    start = 0
    for i in range(MAX_CELLS):
        end = start + size + (1 if i < extra else 0)
        cells.append(min(marks[start:end], key=lambda m: ranks.get(m, 2)))
        start = end
    return cells


def track_text(marks: list[str], status: str) -> str:
    """The track's cells (`track_cells`) joined by `─`, or side by side when there are more than
    six."""
    cells = track_cells(marks, status)
    return (CONNECTOR if len(cells) <= MAX_CONNECTED else "").join(cells)
