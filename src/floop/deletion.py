# ABOUTME: Deletes a run entirely: the decision logic (pure), the flow's cleanup hook, the run
# ABOUTME: folder, the factory.db rows and the LangGraph checkpoint thread.
import os
import shutil
import signal
import sqlite3
import subprocess
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver

from floop import db, engine, sbx
from floop.config import Config
from floop.context import FlowContext
from floop.discovery import FlowSpec, load_flow
from floop.run_status import pid_alive

KILL_GRACE_S = 5.0
# How long to wait for another process that holds factory.db.
DB_TIMEOUT_S = 30.0


def sandboxes_to_remove(
    owned: Iterable[str],
    remaining_rows: Iterable[tuple[str, str]],
    deleted_rows: Iterable[tuple[str, str]] | None = None,
) -> list[str]:
    """The owned sandboxes no remaining run uses (rows are (run_id, name)). With `deleted_rows`
    (a run delete) only those the deleted runs used; without, every unused one."""
    used = {name for _, name in remaining_rows}
    candidates = None if deleted_rows is None else {name for _, name in deleted_rows}
    return [
        name
        for name in dict.fromkeys(owned)
        if name not in used and (candidates is None or name in candidates)
    ]


@dataclass(frozen=True)
class SandboxPlan:
    """The sandboxes a delete removes, and its `candidates`: the deleted runs' rows (run_id,
    name), or None when every unused sandbox goes (`--sandboxes`). After the runs are gone the
    plan is checked again with `sandboxes_to_remove(owned, remaining_rows, candidates)`."""

    to_remove: list[str]
    candidates: list[tuple[str, str]] | None


def plan_sandboxes(
    owned: Iterable[str],
    rows: Iterable[tuple[str, str]],
    run_ids: Iterable[str],
    every_unused: bool,
) -> SandboxPlan:
    """The owned sandboxes to remove when the runs `run_ids` are deleted (rows are every run's
    (run_id, name)): those the runs used that no other run uses, or with `every_unused` all that
    no other run uses."""
    ids = set(run_ids)
    rows = list(rows)
    candidates = None if every_unused else [r for r in rows if r[0] in ids]
    remaining = [r for r in rows if r[0] not in ids]
    return SandboxPlan(sandboxes_to_remove(owned, remaining, candidates), candidates)


def uses_sbx(config: Config) -> bool:
    return any(p.executor == "sbx" for p in config.isolation.values())


def owned_sandboxes(config: Config) -> list[str]:
    """This home's sandboxes; empty (and sbx never called) when no isolation profile uses sbx."""
    return sbx.owned_sandboxes(config.home) if uses_sbx(config) else []


def sandboxes_for_delete(
    config: Config, conn: sqlite3.Connection, run_ids: Iterable[str]
) -> list[str]:
    """The owned sandboxes `floop delete <run_ids>` (without --sandboxes) removes: those the runs
    used that no other run uses. Empty, and sbx never called, when no profile uses sbx."""
    rows = db.list_run_sandboxes(conn)
    return plan_sandboxes(owned_sandboxes(config), rows, run_ids, every_unused=False).to_remove


def remove_sandboxes(config: Config, names: Sequence[str]) -> tuple[list[str], list[str]]:
    """Remove each sandbox; one failure does not stop the others. Returns the names removed and
    a message per failure."""
    removed, failures = [], []
    for name in names:
        try:
            sbx.remove_sandbox(config.home, name)
            removed.append(name)
        except Exception as exc:
            failures.append(f"error: {exc}")
    return removed, failures


class DeleteRefused(Exception):
    """The whole command is refused; nothing was deleted."""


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


def check_selectors(
    run_ids: Sequence[str], older_than: str | None, include_failed: bool, sandboxes: bool
) -> float | None:
    """The age in seconds of `--older-than` (None without it). ValueError for a bad combination
    of selectors or a bad age: a usage error."""
    if include_failed and older_than is None:
        raise ValueError("--include-failed needs --older-than")
    if run_ids and older_than is not None:
        raise ValueError("give run ids or --older-than, not both")
    if not run_ids and older_than is None and not sandboxes:
        raise ValueError("give run ids, --older-than or --sandboxes")
    return None if older_than is None else parse_age(older_than)


def select_older_than(
    runs: Iterable[db.RunRow],
    status_of: Callable[[db.RunRow], str],
    now: float,
    age_s: float,
    include_failed: bool,
) -> list[db.RunRow]:
    """Runs last updated before `now - age_s` whose displayed status is done (or also failed or
    dead)."""
    statuses = ("done", "failed", "dead") if include_failed else ("done",)
    return [r for r in runs if status_of(r) in statuses and r.updated_at < now - age_s]


def pick_by_id(
    found: Sequence[tuple[str, db.RunRow | None]],
    status_of: Callable[[db.RunRow], str],
    force: bool,
) -> list[db.RunRow]:
    """The named runs (`found`: each ref given and its run, None if unknown), each once, in the
    order given. Refuses all of them if one is unknown, or if one is running and `force` is not
    set."""
    unknown = [ref for ref, run in found if run is None]
    if unknown:
        raise DeleteRefused("; ".join(f"no run {i}" for i in unknown))
    picked = list({run.id: run for _, run in found if run is not None}.values())
    running = [r for r in picked if needs_force(status_of(r)) and not force]
    if running:
        raise DeleteRefused(
            "; ".join(f"run {r.id} is running; stop it first, or use --force" for r in running)
        )
    return picked


@dataclass
class Selection:
    """The runs to delete, the flow of each (None: cannot load, deleted without its cleanup),
    warnings for stderr, and how many runs were left out."""

    runs: list[db.RunRow] = field(default_factory=list)
    specs: dict[str, FlowSpec | None] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    skipped: int = 0


def load_flows(runs: list[db.RunRow], force: bool, refuse: bool) -> Selection:
    """Load each run's flow for its cleanup hook. A flow that cannot load: with `force` the run is
    deleted without the hook; otherwise the whole command is refused (`refuse`, runs named by id)
    or the run is left out with a warning (runs picked by age)."""
    chosen = Selection()
    for run in runs:
        try:
            spec = load_flow(run.flow, run.flow_dir)
        except Exception as exc:
            if force:
                chosen.warnings.append(
                    f"warning: cannot load flow {run.flow} ({exc}); its cleanup was skipped"
                    f" for {run.id}"
                )
                spec = None
            elif refuse:
                raise DeleteRefused(
                    f"cannot load flow {run.flow}: {exc}; use --force to delete without its cleanup"
                ) from exc
            else:
                chosen.warnings.append(
                    f"skipped {run.id}: cannot load flow {run.flow}: {exc}; use --force"
                )
                chosen.skipped += 1
                continue
        chosen.runs.append(run)
        chosen.specs[run.id] = spec
    return chosen


def delete_runs(
    config: Config, chosen: Selection, status_of: Callable[[db.RunRow], str]
) -> tuple[int, list[str]]:
    """Delete each chosen run: stop its process if it is running (only chosen with --force), kill
    its open agent calls, then delete_run. One failure does not stop the others. Returns the
    number deleted and a message per failure."""
    deleted, failures = 0, []
    for run in chosen.runs:
        try:
            if needs_force(status_of(run)) and run.pid is not None:
                stop_process(run.pid)
            # A dead run's agent may still be working in its sandbox.
            conn = db.open_db(engine.db_path(config))
            try:
                engine.kill_open_calls(conn, run.id)
            finally:
                conn.close()
            delete_run(config, chosen.specs[run.id], run)
            deleted += 1
        except Exception as exc:
            failures.append(f"failed {run.id}: {exc}")
    return deleted, failures


def confirm_question(runs: int, sandboxes: int) -> str:
    """The question before deleting `runs` runs and removing `sandboxes` sandboxes."""
    if runs and sandboxes:
        what = f"{runs} run(s) and {sandboxes} sandbox(es)"
    elif runs:
        what = "this run" if runs == 1 else f"these {runs} runs"
    else:
        what = "this sandbox" if sandboxes == 1 else f"these {sandboxes} sandboxes"
    return f"{'delete' if runs else 'remove'} {what}? [y/N]"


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


def delete_run(
    config: Config, spec: FlowSpec | None, run: db.RunRow, db_timeout_s: float = DB_TIMEOUT_S
) -> None:
    """Run the flow's cleanup hook (if any), then remove everything the factory holds for the
    run. A raising hook propagates and nothing is deleted. `db_timeout_s`: how long to wait for
    another process that holds factory.db."""
    if spec is not None and spec.delete is not None:
        ctx = FlowContext(
            run_id=run.id,
            run_dir=engine.run_dir(config, run.id),
            args=spec.args_model.model_validate_json(run.args_json),
            config=config,
        )
        spec.delete(ctx, latest_state(config, run.id))
    conn = sqlite3.connect(engine.db_path(config), timeout=db_timeout_s, isolation_level=None)
    try:
        SqliteSaver(conn).delete_thread(run.id)
        db.delete_run(conn, run.id)
    finally:
        conn.close()
    # Last: until the rows are gone the run is still listed, and a retry needs its folder.
    shutil.rmtree(engine.run_dir(config, run.id), ignore_errors=True)
