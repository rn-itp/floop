# ABOUTME: Decides the status shown for a run: a stored "running" run whose process is gone or
# ABOUTME: whose heartbeat is stale is "dead". Pure logic plus a pid liveness check.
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
