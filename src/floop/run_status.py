# ABOUTME: Decides the status shown for a run ("running" with a gone process or stale heartbeat
# ABOUTME: is "dead"), formats activity and the grouped `status` table. Pure, plus a pid check.
import os
from dataclasses import dataclass

from floop.db import RunRow

STALE_AFTER_S = 30.0


def display_status(
    status: str,
    pid_alive: bool,
    heartbeat_age_s: float | None,
    stale_after_s: float = STALE_AFTER_S,
) -> str:
    if status != "running":
        return status
    if not pid_alive or heartbeat_age_s is None or heartbeat_age_s > stale_after_s:
        return "dead"
    return status


def run_display_status(run: RunRow, now: float) -> str:
    """The status a run is shown with: its stored status, or dead for a running run whose
    process is gone or whose heartbeat is stale."""
    age = None if run.heartbeat_at is None else now - run.heartbeat_at
    alive = run.pid is not None and pid_alive(run.pid)
    return display_status(run.status, alive, age)


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def activity_text(
    node: str, round: int | None, last_event_at: float | None, last_event: str | None, now: float
) -> str:
    """`implement r2, 12s ago: Bash: mvn test` for an agent call's last stream event."""
    where = node if round is None else f"{node} r{round}"
    if last_event_at is None:
        return f"{where}, no activity yet"
    return f"{where}, {_age(now - last_event_at)} ago: {last_event}"


def _age(seconds: float) -> str:
    if seconds < 60:
        return f"{int(seconds)}s"
    if seconds < 3600:
        return f"{int(seconds // 60)}m"
    return f"{int(seconds // 3600)}h"


def parse_etime(etime: str) -> int:
    """Seconds from `ps -o etime=` (`[[dd-]hh:]mm:ss`, the same on macOS and Linux)."""
    days, _, clock = etime.strip().rpartition("-")
    seconds = 0
    for part in clock.split(":"):
        seconds = seconds * 60 + int(part)
    return seconds + int(days or 0) * 86400


@dataclass(frozen=True)
class StatusRow:
    run_id: str
    flow: str
    status: str  # the displayed status (see display_status)
    updated_at: float
    updated: str
    activity: str
    alias: str | None = None


_GROUPS = (
    ("waiting", ("waiting",)),
    ("running", ("running",)),
    ("failed / dead", ("failed", "dead")),
    ("asleep", ("asleep",)),
    ("done", ("done",)),
)
_MIN_RUN_WIDTH = 44


def format_status_table(rows: list[StatusRow]) -> str:
    """The `status` text: one header, then a section per group (waiting, running, failed / dead,
    asleep, done, then other for any status none of those name), newest first within a group. Empty
    groups are left out."""
    width = max([_MIN_RUN_WIDTH, *(len(r.run_id) for r in rows)])
    alias_width = max([len("ALIAS"), *(len(r.alias or "-") for r in rows)])
    header = (
        f"{'ALIAS':<{alias_width}} {'RUN':<{width}} {'FLOW':<18} {'STATUS':<8} "
        f"{'UPDATED':<19}  ACTIVITY"
    )
    lines = [header]
    known = {s for _, statuses in _GROUPS for s in statuses}
    # A status no group names is still shown, last, rather than silently dropped.
    groups = [*_GROUPS, ("other", tuple({r.status for r in rows} - known))]
    for title, statuses in groups:
        group = sorted((r for r in rows if r.status in statuses), key=lambda r: -r.updated_at)
        if not group:
            continue
        lines.append("")
        lines.append(f"── {title} ({len(group)}) ".ljust(len(header), "─"))
        for r in group:
            line = (
                f"{r.alias or '-':<{alias_width}} {r.run_id:<{width}} {r.flow:<18} "
                f"{r.status:<8} {r.updated:<19}"
            )
            lines.append(f"{line}  {r.activity}" if r.activity else line)
    return "\n".join(lines)
