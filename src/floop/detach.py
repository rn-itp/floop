# ABOUTME: The pure part of `--detach`: the argv of the background `_drive` process for a new run,
# ABOUTME: a respond and a resume, and the header line each process writes to run.log.
import json
import sys
from datetime import datetime
from typing import Any

LOG_NAME = "run.log"


def drive_argv(
    run_id: str, start: bool = False, answer: dict[str, Any] | None = None, force: bool = False
) -> list[str]:
    """The command that drives a run in the background: `--start` for a new run, `--answer` (the
    validated answer as JSON) for a respond, neither for a resume (`--force` to take over a run
    whose process is alive)."""
    argv = [sys.executable, "-m", "floop.cli", "_drive", run_id]
    if start:
        argv.append("--start")
    if answer is not None:
        argv += ["--answer", json.dumps(answer)]
    if force:
        argv.append("--force")
    return argv


def header_line(kind: str, pid: int, now: datetime) -> str:
    """The line a background process starts its part of run.log with; `kind` is run, respond or
    resume."""
    return f"--- {now.isoformat(timespec='seconds')} {kind} (pid {pid})"
