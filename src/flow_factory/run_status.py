# ABOUTME: Decides the status shown for a run ("running" with a gone process or stale heartbeat
# ABOUTME: is "dead") and formats an agent call's last activity. Pure, plus a pid liveness check.
import os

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
