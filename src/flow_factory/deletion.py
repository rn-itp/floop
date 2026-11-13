# ABOUTME: Deletes a run entirely: the decision logic (pure), the flow's cleanup hook, the run
# ABOUTME: folder, the factory.db rows and the LangGraph checkpoint thread.
import os
import shutil
import signal
import sqlite3
import subprocess
import time
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver

from flow_factory import db, engine
from flow_factory.config import Config
from flow_factory.context import FlowContext
from flow_factory.discovery import FlowSpec
from flow_factory.run_status import StatusRow, pid_alive

KILL_GRACE_S = 5.0
# How long to wait for another process that holds factory.db.
DB_TIMEOUT_S = 30.0


def needs_force(display_status: str) -> bool:
    """Only a run whose process is alive must be stopped first; every other status is deletable."""
    return display_status == "running"


AGE_FORMS = "30d, 12h or 45m (a whole number and one of d, h, m)"
_UNIT_S = {"d": 86400, "h": 3600, "m": 60}


def parse_age(text: str) -> float:
    """Seconds in `30d`, `12h` or `45m`; ValueError naming the accepted forms otherwise."""
    number, unit = text[:-1], text[-1:]
    if unit not in _UNIT_S or not (number.isascii() and number.isdigit()):
        raise ValueError(f"bad age {text!r}: use {AGE_FORMS}")
    return int(number) * _UNIT_S[unit]


def select_older_than(
    rows: list[StatusRow], now: float, age_s: float, include_failed: bool
) -> list[StatusRow]:
    """Runs last updated before `now - age_s` that are done (or also failed or dead)."""
    statuses = ("done", "failed", "dead") if include_failed else ("done",)
    return [r for r in rows if r.status in statuses and r.updated_at < now - age_s]


def is_yes(answer: str) -> bool:
    return answer.strip().lower() in ("y", "yes")


def stop_process(pid: int, grace_s: float = KILL_GRACE_S) -> None:
    """SIGTERM, then SIGKILL if the process is still alive after `grace_s` seconds."""
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    deadline = time.monotonic() + grace_s
    while time.monotonic() < deadline:
        if not _running(pid):
            return
        time.sleep(0.05)
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    deadline = time.monotonic() + grace_s
    while _running(pid) and time.monotonic() < deadline:
        time.sleep(0.05)


def _running(pid: int) -> bool:
    """Alive and not a zombie (a killed process stays a zombie until its parent reaps it)."""
    if not pid_alive(pid):
        return False
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return state.returncode == 0 and not state.stdout.strip().startswith("Z")


def latest_state(config: Config, run_id: str) -> dict[str, Any]:
    """The values of the run's latest LangGraph checkpoint; empty if it has none yet."""
    conn = sqlite3.connect(engine.db_path(config), timeout=30)
    try:
        saver = SqliteSaver(conn)
        found = saver.get_tuple({"configurable": {"thread_id": run_id}})
    finally:
        conn.close()
    return {} if found is None else dict(found.checkpoint["channel_values"])


def delete_run(config: Config, spec: FlowSpec | None, run: db.RunRow) -> None:
    """Run the flow's cleanup hook (if any), then remove everything the factory holds for the
    run. A raising hook propagates and nothing is deleted."""
    if spec is not None and spec.delete is not None:
        ctx = FlowContext(
            run_id=run.id,
            run_dir=engine.run_dir(config, run.id),
            args=spec.args_model.model_validate_json(run.args_json),
            config=config,
        )
        spec.delete(ctx, latest_state(config, run.id))
    conn = sqlite3.connect(engine.db_path(config), timeout=DB_TIMEOUT_S, isolation_level=None)
    try:
        SqliteSaver(conn).delete_thread(run.id)
        db.delete_run(conn, run.id)
    finally:
        conn.close()
    # Last: until the rows are gone the run is still listed, and a retry needs its folder.
    shutil.rmtree(engine.run_dir(config, run.id), ignore_errors=True)
