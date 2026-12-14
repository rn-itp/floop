# ABOUTME: The data and rules of the `floop tui` overview: one row per run built from its steps and
# ABOUTME: calls, the needs-attention list, filters, sorting, title counts, summary and formats.
import sqlite3
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

from floop import db, progress  # a module import: progress imports this module too
from floop.db import CallRow, RunRow, StepRow
from floop.run_graph import GraphEdge
from floop.step_rows import executions, merge_gates

# The needs-attention statuses, in the order that list shows them. A sleeping run waits on a
# timer, so it stays visible.
ATTENTION_ORDER = ("waiting", "running", "failed", "dead", "asleep")
STATUS_ORDER = (*ATTENTION_ORDER, "done")
"""Every run status in the order the TUI lists them (sort, filter)."""
STATUS_MARKS = {
    "waiting": "●",
    "running": "▶",
    "failed": "✗",
    "dead": "✗",
    "done": "✓",
    "asleep": "z",
}
"""The mark shown before a status, in the overview's cells, title bar and summary."""


@dataclass(frozen=True)
class OverviewRow:
    run_id: str
    alias: str | None
    flow: str
    status: str
    """The displayed status (cli's display status: `dead` for a running run whose process is
    gone)."""
    node: str
    """The last step's node; for a running run with an open last step, `node 1m12`."""
    created_at: float
    updated_at: float
    rounds: int | None
    """The most executions of any one node; None without steps."""
    time_s: float
    """Machine time: the run's step durations, human waits left out."""
    cost: float | None
    marks: tuple[str, ...] = ()
    """The progress track's marks (`progress.track_marks`)."""


Graph = tuple[list[str], list[GraphEdge]]
"""A flow's nodes and edges, as `run_graph.flow_graph` gives them."""


def step_order_graph(steps: list[StepRow]) -> Graph:
    """The graph of a run whose flow cannot load: the nodes it went through, in step order,
    without edges."""
    return list(dict.fromkeys(s.node for s in steps)), []


def node_text(steps: list[StepRow], status: str, now: float) -> str:
    """The last step's node; a running run whose last step is open also shows how long it ran."""
    if not steps:
        return ""
    node = steps[-1].node
    if status == "running" and steps[-1].ended_at is None:
        return f"{node} {short_duration(now - steps[-1].started_at)}"
    return node


def build_row(
    run: RunRow,
    status: str,
    steps: list[StepRow],
    calls: list[CallRow],
    now: float,
    graph: Graph | None = None,
) -> OverviewRow:
    """The run's row; the track follows `graph`, or `step_order_graph` without one."""
    nodes, edges = graph if graph is not None else step_order_graph(steps)
    return OverviewRow(
        run_id=run.id,
        alias=run.alias,
        flow=run.flow,
        status=status,
        node=node_text(steps, status, now),
        created_at=run.created_at,
        updated_at=run.updated_at,
        rounds=_rounds(steps),
        time_s=_machine_time(steps, status == "running", now),
        cost=_cost(calls),
        marks=tuple(progress.track_marks(nodes, edges, steps, status)),
    )


def _rounds(steps: list[StepRow]) -> int | None:
    """The most executions of any one node (`step_rows.executions`)."""
    if not steps:
        return None
    return max(len(executions(node, steps)) for node in {s.node for s in steps})


def _machine_time(steps: list[StepRow], running: bool, now: float) -> float:
    """An open step counts up to now only while the run is running; after a crash it has no end
    and counts nothing."""
    total = 0.0
    for s in steps:
        if s.status == "waiting":
            continue
        if s.ended_at is not None:
            total += s.ended_at - s.started_at
        elif running:
            total += now - s.started_at
    return total


def _cost(calls: list[CallRow]) -> float | None:
    costs = [c.cost_usd for c in calls if c.cost_usd is not None]
    return sum(costs) if costs else None


def needs_attention(rows: list[OverviewRow]) -> list[OverviewRow]:
    """Waiting, running, failed, dead and asleep runs, by that status order, then the oldest
    update first. No age filter."""
    picked = [r for r in rows if r.status in ATTENTION_ORDER]
    return sorted(picked, key=lambda r: (ATTENTION_ORDER.index(r.status), r.updated_at))


def filter_rows(
    rows: list[OverviewRow],
    flow: str | None,
    status: str | None,
    max_age_s: float | None,
    search: str,
    now: float,
) -> list[OverviewRow]:
    """None for flow, status or max_age_s means any. The status matches exactly. The search is
    a case-insensitive substring of the alias, run id, flow or node."""
    needle = search.lower()

    def keep(r: OverviewRow) -> bool:
        if flow is not None and r.flow != flow:
            return False
        if status is not None and r.status != status:
            return False
        if max_age_s is not None and now - r.updated_at > max_age_s:
            return False
        haystack = " ".join([r.alias or "", r.run_id, r.flow, r.node]).lower()
        return needle in haystack

    return [r for r in rows if keep(r)]


def _status_rank(status: str) -> int:
    return STATUS_ORDER.index(status) if status in STATUS_ORDER else len(STATUS_ORDER)


SORT_KEYS: dict[str, Callable[[OverviewRow], object]] = {
    "updated": lambda r: r.updated_at,
    "created": lambda r: r.created_at,
    "alias": lambda r: (r.alias or r.run_id).lower(),
    "flow": lambda r: r.flow,
    "status": lambda r: (_status_rank(r.status), r.status),
    # A run without a cost sorts below any cost.
    "cost": lambda r: (r.cost is not None, r.cost or 0.0),
    "time": lambda r: r.time_s,
}


def sort_rows(rows: list[OverviewRow], key: str, descending: bool) -> list[OverviewRow]:
    return sorted(rows, key=SORT_KEYS[key], reverse=descending)


def title_counts(rows: list[OverviewRow]) -> dict[str, int]:
    """The title bar's counts; dead runs count as failed."""
    statuses = [r.status for r in rows]
    return {
        "waiting": statuses.count("waiting"),
        "running": statuses.count("running"),
        "failed": statuses.count("failed") + statuses.count("dead"),
        "asleep": statuses.count("asleep"),
    }


TITLE_SEPARATOR = "   "
"""What stands between the title bar's parts."""


def title_parts(rows: list[OverviewRow]) -> list[tuple[str, str]]:
    """The title bar's parts as (status, text): waiting, running and failed always, asleep only
    when there is one."""
    counts = title_counts(rows)
    statuses = ("waiting", "running", "failed") + (("asleep",) if counts["asleep"] else ())
    return [(s, f"{STATUS_MARKS[s]} {counts[s]} {s}") for s in statuses]


def title_text(rows: list[OverviewRow]) -> str:
    """The title bar's text: the parts of `title_parts` on one line, `TITLE_SEPARATOR` apart."""
    return TITLE_SEPARATOR.join(text for _, text in title_parts(rows))


@dataclass(frozen=True)
class Summary:
    runs: int
    done: int
    failed: int
    """Failed and dead."""
    waiting: int
    agent_time_s: float
    """The agent calls' durations; an open call counts up to now."""
    cost: float | None
    gates_answered: int
    slowest_node: tuple[str, float] | None
    """(node, mean seconds) of the node with the longest mean finished step, gate waits left
    out."""
    most_rounds: tuple[str, int] | None
    """(alias or run id, rounds) of the run with the most rounds."""


def summarise(
    rows: list[OverviewRow],
    steps_by_run: dict[str, list[StepRow]],
    calls_by_run: dict[str, list[CallRow]],
    since: float,
    now: float,
) -> Summary:
    """The summary strip over the runs created at or after `since`."""
    picked = [r for r in rows if r.created_at >= since]
    statuses = [r.status for r in picked]
    steps = [s for r in picked for s in steps_by_run.get(r.run_id, [])]
    calls = [c for r in picked for c in calls_by_run.get(r.run_id, [])]
    costs = [r.cost for r in picked if r.cost is not None]
    answered = sum(
        1
        for r in picked
        for d in merge_gates(steps_by_run.get(r.run_id, []), now)
        if d.status.startswith("human: ") and d.status != "human: waiting"
    )
    with_rounds = [r for r in picked if r.rounds is not None]
    most = max(with_rounds, key=lambda r: r.rounds, default=None)
    return Summary(
        runs=len(picked),
        done=statuses.count("done"),
        failed=statuses.count("failed") + statuses.count("dead"),
        waiting=statuses.count("waiting"),
        agent_time_s=sum((c.ended_at or now) - c.started_at for c in calls),
        cost=sum(costs) if costs else None,
        gates_answered=answered,
        slowest_node=_slowest_node(steps),
        most_rounds=None if most is None else (most.alias or most.run_id, most.rounds),
    )


def _slowest_node(steps: list[StepRow]) -> tuple[str, float] | None:
    durations: dict[str, list[float]] = defaultdict(list)
    for s in steps:
        if s.status != "waiting" and s.ended_at is not None:
            durations[s.node].append(s.ended_at - s.started_at)
    means = [(node, sum(d) / len(d)) for node, d in durations.items()]
    return max(means, key=lambda m: m[1], default=None)


def load_rows(
    conn: sqlite3.Connection,
    now: float,
    status_of: Callable[[RunRow], str],
    graph_of: Callable[[RunRow], Graph | None] = lambda run: None,
) -> tuple[list[OverviewRow], dict[str, list[StepRow]], dict[str, list[CallRow]]]:
    """Every run's row, newest first, plus its steps and calls by run id (for `summarise`).
    `status_of` gives a run's displayed status, `graph_of` its flow's graph (None: the
    `step_order_graph` fallback)."""
    steps_by_run: dict[str, list[StepRow]] = defaultdict(list)
    for s in db.list_all_steps(conn):
        steps_by_run[s.run_id].append(s)
    calls_by_run: dict[str, list[CallRow]] = defaultdict(list)
    for c in db.list_all_calls(conn):
        calls_by_run[c.run_id].append(c)
    rows = [
        build_row(
            run,
            status_of(run),
            steps_by_run.get(run.id, []),
            calls_by_run.get(run.id, []),
            now,
            graph_of(run),
        )
        for run in db.list_runs(conn)
    ]
    return rows, dict(steps_by_run), dict(calls_by_run)


# Formatting


def short_duration(seconds: float) -> str:
    """Two units, minutes always shown: 0m48, 9m03, 1h52, 2d03."""
    total = max(0, int(seconds))
    days, rest = divmod(total, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    if days:
        return f"{days}d{hours:02d}"
    if hours:
        return f"{hours}h{minutes:02d}"
    return f"{minutes}m{secs:02d}"


def ago(seconds: float) -> str:
    if seconds < 60:
        return "now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    return f"{int(seconds // 86400)}d ago"


def created_text(ts: float) -> str:
    return time.strftime("%m-%d %H:%M", time.localtime(ts))


def cost_text(cost: float | None) -> str:
    return "-" if cost is None else f"{cost:.2f}"


def resume_key(status: str) -> str | None:
    """`r` continues a failed or dead run (resume) and an asleep one (wake); nothing else."""
    if status in ("failed", "dead"):
        return "r resume"
    if status == "asleep":
        return "r wake"
    return None


def sleep_key(status: str) -> str | None:
    """`z` puts the selected run to sleep; only a running one."""
    return "z sleep" if status == "running" else None


def status_text(status: str) -> str:
    mark = STATUS_MARKS.get(status)
    return status if mark is None else f"{mark} {status}"
