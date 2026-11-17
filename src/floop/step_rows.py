# ABOUTME: Turns a run's step rows into the rows `show` prints: a gate's "waiting" row and the
# ABOUTME: re-run that answered it become one row with the human's wait. Pure, no database.
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from floop.db import StepRow


@dataclass(frozen=True)
class DisplayRow:
    seq: int
    node: str
    duration: str
    status: str
    task_id: str | None = None


def format_duration(seconds: float) -> str:
    """One format for every duration `show` prints: 6.6s under a minute, then the two largest
    units: 6m12s, 1h04m, 2d03h."""
    if round(seconds, 1) < 60:
        return f"{max(0.0, seconds):.1f}s"
    total = int(round(seconds))
    days, rest = divmod(total, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    if days:
        return f"{days}d{hours:02d}h"
    if hours:
        return f"{hours}h{minutes:02d}m"
    return f"{minutes}m{secs:02d}s"


def _took(s: StepRow) -> str:
    return "" if s.ended_at is None else format_duration(s.ended_at - s.started_at)


def merge_gates(steps: list[StepRow], now: float) -> list[DisplayRow]:
    """One row per gate. A `waiting` row followed later by a row of the same node is merged with
    it (the wait runs from the end of the first to the start of the second); with no later row it
    is the gate being waited on now. The factory recognises a gate by the status alone."""
    rows: list[DisplayRow] = []
    consumed: set[int] = set()
    for i, s in enumerate(steps):
        if i in consumed:
            continue
        if s.status != "waiting":
            rows.append(DisplayRow(s.seq, s.node, _took(s), s.status, s.task_id))
            continue
        since = s.ended_at if s.ended_at is not None else s.started_at
        nxt = next((j for j in range(i + 1, len(steps)) if steps[j].node == s.node), None)
        if nxt is None:
            rows.append(
                DisplayRow(s.seq, s.node, format_duration(now - since), "human: waiting", s.task_id)
            )
            continue
        after = steps[nxt]
        wait = format_duration(after.started_at - since)
        if after.status == "waiting":  # a second interrupt in the same node: it has its own row
            status = "human: answered"
        else:
            consumed.add(nxt)
            status = "human: answered" if after.status == "done" else f"human: {after.status}"
        rows.append(DisplayRow(s.seq, s.node, wait, status, s.task_id))
    return rows


def format_step_rows(
    rows: list[DisplayRow], writes: Mapping[str, Mapping[str, Any]] | None = None
) -> list[str]:
    """One line per row; with `writes` (task id -> state keys written) a line ends with
    `wrote: key, key` for what that execution wrote. A gate's merged row has the task id its
    answering rerun shares, so it shows what the answer wrote."""
    lines = []
    for r in rows:
        line = f"  {r.seq:>3}  {r.node:<20} {r.duration:>8}  {r.status}"
        keys = list((writes or {}).get(r.task_id, {})) if r.task_id else []
        if keys:
            line += f"  wrote: {', '.join(keys)}"
        lines.append(line)
    return lines
