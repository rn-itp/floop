# ABOUTME: The floop command line: list, run, status, show, respond, resume, sleep, wake, delete…
# ABOUTME: Each command runs in the foreground and exits; all state lives in the factory home.
import json
import os
import sqlite3
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, NoReturn

import typer
from pydantic import BaseModel
from rich.console import Console
from typer.core import TyperGroup

from floop import aliases, db, deletion, detach, engine, graph_view, sleep_wake
from floop.agents.profile import ProfileError
from floop.agents.runner import CALLS_DIR, call_stem
from floop.agents.stream import format_trace, parse
from floop.command_log import short_argv
from floop.config import Config, ConfigError, factory_home, load_config
from floop.context import FlowContext
from floop.discovery import FlowError, FlowLocation, args_command, find_flow, load_flow
from floop.executor import ExecutorError
from floop.flow_hash import FLOW_CHANGED_EXIT, flow_hash
from floop.gate import AnswerError, parse_set_args, validate_answer
from floop.gate_form import FormField, form_fields, union_variants, visible_fields
from floop.listing import format_listing, list_flows
from floop.logo import logo_text
from floop.node_state import node_rounds, node_writes
from floop.overview import node_text
from floop.run_status import (
    StatusRow,
    activity_text,
    format_status_table,
    run_display_status,
)
from floop.step_rows import format_duration, format_step_rows, merge_gates
from floop.trust import is_trusted
from floop.trust import trust as trust_project


class LogoGroup(TyperGroup):
    """The top-level group: `floop --help` shows the logo above the usage text."""

    def format_help(self, ctx, formatter) -> None:
        # A Console picks colour like Rich does for the rest of the help (NO_COLOR, not a tty).
        Console().print(logo_text(), soft_wrap=True, highlight=False)
        super().format_help(ctx, formatter)


app = typer.Typer(cls=LogoGroup, no_args_is_help=True, add_completion=False)

AcceptFlowOption = Annotated[
    bool,
    typer.Option("--accept-flow-change", help="Continue even if the flow changed (stored once)"),
]
ForceOption = Annotated[bool, typer.Option("--force", help="Continue even if the flow changed")]


DetachOption = Annotated[
    bool,
    typer.Option("--detach", help="Continue in a background process, print the run id and return"),
]

CLAIM_WAIT_S = 10.0
CLAIM_POLL_S = 0.1
LOG_TAIL_LINES = 20
SLEEP_WAIT_POLL_S = 0.5


def _fail(message: str, code: int = 1) -> NoReturn:
    typer.echo(f"error: {message}", err=True)
    raise typer.Exit(code)


def _config() -> Config:
    try:
        return load_config(factory_home())
    except ConfigError as exc:
        _fail(str(exc), code=2)


@contextmanager
def _clean_errors() -> Iterator[None]:
    """Turn expected failures (a broken or missing flow, a run taken by another process) into
    one `error:` line and exit code 1 instead of a traceback. A profile the agent adapter cannot
    honour is one of them."""
    try:
        yield
    except (FlowError, ProfileError, engine.RunClaimedError, db.AliasTakenError) as exc:
        _fail(str(exc))


def _open(config: Config) -> closing[sqlite3.Connection]:
    """The command's one connection to factory.db, closed at the end of the `with` block."""
    return closing(db.open_db(engine.db_path(config)))


def _run_row(conn: sqlite3.Connection, run_id: str) -> db.RunRow:
    run = db.resolve_run(conn, run_id)
    if run is None:
        _fail(f"unknown run {run_id}")
    return run


def _status(run: db.RunRow) -> str:
    return run_display_status(run, time.time())


def _activity(conn, run_id: str, status: str) -> str:
    """The last activity of the run's newest unfinished agent call, for a running or dead run.
    A waiting, done or failed run shows none, even if a call row was left open by a crash."""
    if status not in ("running", "dead"):
        return ""
    open_calls = [c for c in db.list_calls(conn, run_id) if c.status == "running"]
    if not open_calls:
        return ""
    c = open_calls[-1]
    return activity_text(c.node, c.round, c.last_event_at, c.last_event, time.time())


def _when(ts: float | None) -> str:
    return "-" if ts is None else datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def _print_gate(config: Config, run_id: str, payload: dict[str, Any]) -> None:
    typer.echo(f"gate: {payload['message']}")
    for name, rel in payload["artifacts"].items():
        typer.echo(f"  {name}: {engine.run_dir(config, run_id) / rel}")


def _report(config: Config, run_id: str, outcome: engine.Outcome, alias: str | None = None) -> None:
    if outcome.status == "waiting":
        _print_gate(config, run_id, outcome.gate)
        typer.echo(f"answer with: floop respond {alias or run_id}")
    elif outcome.status == "done":
        typer.echo(f"run {run_id} done")
    elif outcome.status == "asleep":
        typer.echo(f"run {run_id} asleep; wake it with: floop wake {alias or run_id}")
    else:
        typer.echo(f"run {run_id} failed: {outcome.error}", err=True)
        raise typer.Exit(1)


def _check_hash(config: Config, run: db.RunRow, accept: bool) -> None:
    """A changed flow stops the command (exit 3) unless the user accepts it; an accepted change
    is stored, so it is seen once. This happens before the answer or the flow is validated."""
    current = flow_hash(run.flow_dir)
    if current == run.flow_hash:
        return
    message = f"warning: flow {run.flow} changed since the run started"
    if not accept:
        typer.echo(f"{message}; rerun with --accept-flow-change to continue anyway", err=True)
        raise typer.Exit(FLOW_CHANGED_EXIT)
    typer.echo(f"{message}; continuing because you accepted the change", err=True)
    with _open(config) as conn:
        db.set_flow_hash(conn, run.id, current)


def _prompt_field(f: FormField, default: Any) -> Any:
    """Ask for one field until the answer is acceptable."""
    if f.kind == "choice":
        label = f"{f.name} ({'/'.join(f.choices)})"
    else:
        label = f"{f.name} (required)" if f.required else f.name
    while True:
        value = typer.prompt(label, default=default)
        if f.kind == "choice" and str(value) not in f.choices:
            typer.echo(f"{value} is not one of {', '.join(f.choices)}", err=True)
        elif f.required and f.kind == "text" and not str(value).strip():
            typer.echo(f"{f.name} is required", err=True)
        else:
            return value


def _prompt_answer(schema: type[BaseModel]) -> dict[str, Any]:
    """Ask for each field; for a union schema, the decision first, then that decision's fields."""
    fields = form_fields(schema)
    union = union_variants(schema)
    model: type[BaseModel] = schema
    asked = fields
    values: dict[str, Any] = {}
    if union is not None:
        discriminator, variants = union
        values[discriminator] = _prompt_field(fields[0], None)
        model = variants[str(values[discriminator])]
        asked = [
            f for f in visible_fields(fields, str(values[discriminator])) if f is not fields[0]
        ]
    for f in asked:
        field = model.model_fields[f.name]
        default = None if field.is_required() else field.get_default(call_default_factory=True)
        values[f.name] = _prompt_field(f, default)
    return values


DirOption = Annotated[
    Path | None,
    typer.Option("--dir", help="Folder to find project flows from (default: the current folder)"),
]


def _start_dir(raw: Path | str | None) -> Path:
    return Path(raw) if raw is not None else Path.cwd()


def _no_flows(start: Path) -> str:
    return f"no flows found in ~/.floop/flows or in a .floop/flows at or above {start}"


def _pop_dir(args: list[str]) -> tuple[list[str], str | None]:
    """Take `--dir X` or `--dir=X` out of the arguments after a flow name: `run` needs it to
    find the flow, before the flow's own options exist."""
    rest: list[str] = []
    value: str | None = None
    it = iter(args)
    for arg in it:
        if arg == "--dir":
            value = next(it, None)
            if value is None:
                _fail("--dir needs a folder", code=2)
        elif arg.startswith("--dir="):
            value = arg.split("=", 1)[1]
        else:
            rest.append(arg)
    return rest, value


def _ensure_trusted(config: Config, location: FlowLocation) -> None:
    """Ask before floop imports a project's flow code the first time; without a terminal fail
    and name `floop trust`. A general flow needs no question."""
    project = location.project
    if project is None or is_trusted(config, project):
        return
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        _fail(
            f"flows of project {project} are not trusted; they run code on this machine. "
            f"Run: floop trust {project}"
        )
    if not typer.confirm(f"Run flows from {project}? They run code on this machine."):
        raise typer.Exit(1)
    trust_project(config, project)


def _load_trusted(config: Config, name: str, start: Path):
    """Find a flow, make sure its project is trusted, then import it."""
    location = find_flow(config, name, start)
    _ensure_trusted(config, location)
    return load_flow(location.name, location.dir)


@app.command(name="list")
def list_command(dir: DirOption = None) -> None:
    """List the flows (general and project), what they do and their arguments."""
    config = _config()
    start = _start_dir(dir)
    with _clean_errors():
        listings = list_flows(config, start)
    if not listings:
        typer.echo(_no_flows(start))
        return
    typer.echo(format_listing(listings))
    if any(f.error is not None for f in listings):
        raise typer.Exit(1)


@app.command(name="trust")
def trust_command(path: Annotated[Path | None, typer.Argument(help="The project")] = None) -> None:
    """Trust a project: its flows may run code on this machine. Default: the current folder."""
    config = _config()
    project = (path if path is not None else Path.cwd()).resolve()
    flows = project / ".floop" / "flows"
    if not flows.is_dir():
        _fail(f"{project} has no flows: {flows} does not exist")
    trust_project(config, project)
    typer.echo(f"trusted {project}")


@app.command(
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
    add_help_option=False,
)
def run(ctx: typer.Context, flow: Annotated[str | None, typer.Argument()] = None) -> None:
    """Start a run of a flow. Flow arguments follow the flow name (see `run <flow> --help`)."""
    config = _config()
    flow_args, raw_dir = _pop_dir(list(ctx.args))
    start = _start_dir(raw_dir)
    if flow is None or flow in ("--help", "-h"):
        with _clean_errors():
            listings = list_flows(config, start)
        typer.echo("Usage: floop run <flow> [flow arguments…]\n")
        if listings:
            typer.echo(format_listing(listings, with_args=False) + "\n")
        else:
            typer.echo(_no_flows(start) + "\n")
        typer.echo("See `floop list` for the arguments, or `floop run <flow> --help`.")
        raise typer.Exit(0 if flow is not None else 2)
    try:
        spec = _load_trusted(config, flow, start)
        command = args_command(
            spec.args_model,
            lambda args, name, detached: _start(config, spec, args, name, detached),
            name_option=True,
        )
    except FlowError as exc:
        _fail(str(exc))
    command.main(flow_args, prog_name=f"floop run {flow}", standalone_mode=True)


class BackgroundStartError(Exception):
    """The background `_drive` process exited without claiming the run."""

    def __init__(self, message: str, log_tail: str) -> None:
        super().__init__(message)
        self.log_tail = log_tail


def _start_background(config: Config, conn: sqlite3.Connection, run_id: str, **drive: Any) -> Path:
    """Start the background `_drive` process and wait until it has claimed the run (at most
    CLAIM_WAIT_S, then warn and go on); returns its log. BackgroundStartError if it exited
    without claiming the run."""
    log = engine.run_dir(config, run_id) / detach.LOG_NAME
    with log.open("ab") as log_file:
        proc = subprocess.Popen(
            detach.drive_argv(run_id, **drive),
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=log_file,
            start_new_session=True,
        )
    deadline = time.monotonic() + CLAIM_WAIT_S
    while True:
        # Poll before reading the row: a fast process can claim the run and exit between the
        # two calls, and reading the row second still sees the claim.
        exited = proc.poll() is not None
        row = db.get_run(conn, run_id)
        claimed = row is not None and row.pid == proc.pid
        if claimed:
            break
        if exited:
            lines = log.read_text(errors="replace").splitlines()[-LOG_TAIL_LINES:]
            raise BackgroundStartError(
                f"the background process for run {run_id} exited without starting it",
                "\n".join(lines),
            )
        if time.monotonic() >= deadline:
            typer.echo(f"warning: run {run_id} has not started yet; see {log}", err=True)
            break
        time.sleep(CLAIM_POLL_S)
    return log


def _detach(config: Config, run_id: str, alias: str | None, **drive: Any) -> None:
    """Start the background `_drive` process, wait until it has claimed the run (or exited), print
    the log path and exit. An early failure shows the end of run.log and exits 1."""
    if not drive.get("start"):
        typer.echo(engine.run_line(run_id, alias))
    try:
        with _open(config) as conn:
            log = _start_background(config, conn, run_id, **drive)
    except BackgroundStartError as exc:
        typer.echo(exc.log_tail, err=True)
        _fail(str(exc))
    typer.echo(f"log {log}")
    sys.exit(0)


def _start(config: Config, spec, args: BaseModel, name: str | None, detached: bool = False) -> None:
    if name is not None:
        try:
            aliases.normalise(name)
        except aliases.AliasError as exc:
            _fail(str(exc), code=2)
    if detached:
        with _clean_errors():
            run_id, alias = engine.create_run(config, spec, args, sys.stdout, name)
        _detach(config, run_id, alias, start=True)
    with _clean_errors():
        run_id, outcome = engine.start_run(config, spec, args, sys.stdout, name)
    with _open(config) as conn:
        run = db.get_run(conn, run_id)
    try:
        _report(config, run_id, outcome, run.alias if run else None)
    except typer.Exit as exc:
        sys.exit(exc.exit_code)
    sys.exit(0)


def _status_rows(conn, runs: list[db.RunRow]) -> list[StatusRow]:
    steps: dict[str, list[db.StepRow]] = {}
    for step in db.list_all_steps(conn):
        steps.setdefault(step.run_id, []).append(step)
    rows = []
    for r in runs:
        current = _status(r)
        rows.append(
            StatusRow(
                r.id,
                r.flow,
                current,
                r.updated_at,
                _when(r.updated_at),
                node_text(steps.get(r.id, []), current, time.time()),
                r.alias,
            )
        )
    return rows


@app.command()
def status() -> None:
    """List all runs and their status."""
    with _open(_config()) as conn:
        rows = _status_rows(conn, db.list_runs(conn))
    typer.echo(format_status_table(rows))


@app.command()
def show(
    run_id: str,
    call: Annotated[
        int | None, typer.Option("--call", help="Print the trace of agent call N")
    ] = None,
    node: Annotated[
        str | None, typer.Option("--node", help="Print what step NAME wrote to the flow state")
    ] = None,
    round_: Annotated[
        int | None, typer.Option("--round", help="With --node: the round (default: the last)")
    ] = None,
) -> None:
    """Show the steps, agent calls, gate and artifacts of one run. Opens nothing."""
    if node is not None and call is not None:
        _fail("--node and --call cannot be given together", code=2)
    if round_ is not None and node is None:
        _fail("--round needs --node", code=2)
    config = _config()
    with _open(config) as conn:
        _show(config, conn, run_id, call, node, round_)


def _show(
    config: Config,
    conn: sqlite3.Connection,
    run_id: str,
    call: int | None,
    node: str | None,
    round_: int | None,
) -> None:
    run = _run_row(conn, run_id)
    if call is not None:
        _show_call(config, conn, run.id, call)
        return
    if node is not None:
        _show_node(conn, run.id, node, round_)
        return
    with _clean_errors():
        # Read first, so every line below shows the run as it is after an answer that landed.
        run, gate = engine.run_and_gate(config, run)
    current = _status(run)
    typer.echo(f"run      {run.id}")
    if run.alias:
        typer.echo(f"alias    {run.alias}")
    typer.echo(f"flow     {run.flow} ({run.flow_dir})")
    typer.echo(f"status   {current}")
    activity = _activity(conn, run.id, current)
    if activity:
        typer.echo(f"activity {activity}")
    typer.echo(f"created  {_when(run.created_at)}")
    log = engine.run_dir(config, run.id) / detach.LOG_NAME
    if log.exists():
        typer.echo(f"log      {log}")
    if run.error:
        typer.echo(f"error    {run.error}")
    typer.echo("steps:")
    steps = db.list_steps(conn, run.id)
    for line in format_step_rows(merge_gates(steps, time.time()), _writes(conn, run.id, steps)):
        typer.echo(line)
    calls = db.list_calls(conn, run.id)
    typer.echo("calls:" if calls else "calls: none")
    for c in calls:
        took = "" if c.ended_at is None else format_duration(c.ended_at - c.started_at)
        cost = "" if c.cost_usd is None else f"${c.cost_usd:.4f}"
        label = "-" if c.round is None else f"r{c.round}"
        role = c.role if c.kind == "call" else f"{c.role} [{c.kind}]"
        typer.echo(
            f"  {c.seq:>3}  {c.node:<20} {role:<22} {c.status:<11} {label:<4} {took:>8} "
            f"{cost:>8}  {c.session_id}"
        )
    _print_commands(db.list_commands(conn, run.id))
    if gate is not None:
        _print_gate(config, run.id, gate)


def _print_commands(commands: list[db.CommandRow]) -> None:
    """The `commands:` section: seq, node, status, exit code, duration, argv, log path."""
    typer.echo("commands:" if commands else "commands: none")
    for c in commands:
        took = "" if c.ended_at is None else format_duration(c.ended_at - c.started_at)
        code = "" if c.exit_code is None else str(c.exit_code)
        typer.echo(
            f"  {c.seq:>3}  {c.node:<20} {c.status:<11} {code:>4} {took:>8}  "
            f"{('host ' if c.where == 'host' else '') + short_argv(c.argv):<60}  {c.log}"
        )


def _writes(
    conn: sqlite3.Connection, run_id: str, steps: list[db.StepRow]
) -> dict[str, dict[str, Any]]:
    """What each task wrote; nothing for a run whose steps have no task ids (older runs)."""
    if not any(s.task_id for s in steps):
        return {}
    return node_writes(conn, run_id)


def _show_node(conn: sqlite3.Connection, run_id: str, node: str, round_: int | None) -> None:
    steps = db.list_steps(conn, run_id)
    if node not in {s.node for s in steps}:
        _fail(f"run {run_id} has no step {node}")
    task_ids = node_rounds(steps).get(node, [])
    if not task_ids:
        typer.echo(f"node {node}: no state recorded for this run")
        return
    wanted = round_ if round_ is not None else len(task_ids)
    if not 1 <= wanted <= len(task_ids):
        known = ", ".join(str(n) for n in range(1, len(task_ids) + 1))
        _fail(f"step {node} of run {run_id} has no round {wanted}; its rounds: {known}")
    task_id = task_ids[wanted - 1]
    typer.echo(f"node {node}, round {wanted} of {len(task_ids)}")
    own = [s for s in steps if s.task_id == task_id]
    for line in format_step_rows(merge_gates(own, time.time())):
        typer.echo(line)
    values = _writes(conn, run_id, steps).get(task_id, {})
    _print_commands(db.list_commands(conn, run_id, task_id))
    if not values:
        typer.echo("wrote: nothing")
        return
    typer.echo("wrote:")
    for key, value in values.items():
        typer.echo(f"  {key}:")
        for line in json.dumps(value, indent=2, default=str).splitlines():
            typer.echo(f"    {line}")


def _show_call(config: Config, conn: sqlite3.Connection, run_id: str, seq: int) -> None:
    call = db.get_call(conn, run_id, seq)
    if call is None:
        _fail(f"run {run_id} has no agent call {seq}")
    typer.echo(
        f"call {call.seq}: {call.role} in {call.node}, {call.status}, session {call.session_id}"
    )
    if call.error:
        typer.echo(f"error: {call.error}")
    path = (
        engine.run_dir(config, run_id)
        / CALLS_DIR
        / f"{call_stem(call.seq, call.node, call.round)}.jsonl"
    )
    if not path.exists():
        typer.echo(f"(no transcript at {path})")
        return
    with path.open() as f:
        for line in format_trace(parse(f)):
            typer.echo(line)


@app.command()
def respond(
    run_id: str,
    set_: Annotated[
        list[str] | None, typer.Option("--set", help="Answer a field: --set name=value")
    ] = None,
    accept_flow_change: AcceptFlowOption = False,
    force: ForceOption = False,
    detached: DetachOption = False,
) -> None:
    """Answer the gate a run is waiting on, then continue it in this terminal."""
    config = _config()
    with _open(config) as conn:
        run = _run_row(conn, run_id)
    current = _status(run)
    if current != "waiting":
        _fail(f"run {run.id} is {current}, not waiting")
    _check_hash(config, run, accept_flow_change or force)
    with _clean_errors():
        payload, schema = engine.waiting_gate(config, run)
        try:
            values = parse_set_args(set_, schema) if set_ else _prompt_answer(schema)
            answer = validate_answer(schema, values)
        except AnswerError as exc:
            _fail(str(exc))
        stored = answer.model_dump(mode="json")
        if detached:
            _detach(config, run.id, run.alias, answer=stored)
        outcome = engine.continue_run(
            config, run.id, sys.stdout, stored, expected=("waiting", run.pid)
        )
    _report(config, run.id, outcome, run.alias)


@app.command()
def resume(
    run_id: str,
    accept_flow_change: AcceptFlowOption = False,
    force: ForceOption = False,
    detached: DetachOption = False,
) -> None:
    """Continue a dead, failed or asleep run from its last checkpoint."""
    config = _config()
    with _open(config) as conn:
        run = _run_row(conn, run_id)
    current = _status(run)
    if current == "running":
        _fail(f"run {run.id} is still running (pid {run.pid})")
    if current == "waiting":
        _fail(
            f"run {run.id} is waiting at a gate; "
            f"answer it with: floop respond {run.alias or run.id}"
        )
    if current == "done":
        _fail(f"run {run.id} is already done")
    _check_hash(config, run, accept_flow_change or force)
    if detached:
        _detach(config, run.id, run.alias, force=force)
    with _clean_errors():
        outcome = engine.continue_run(
            config, run.id, sys.stdout, expected=(run.status, run.pid), force=force
        )
    _report(config, run.id, outcome, run.alias)


@app.command(name="sleep")
def sleep_command(
    run_id: Annotated[
        str | None, typer.Argument(help="One run (default: every running run)")
    ] = None,
) -> None:
    """Stop running runs safely, e.g. before closing the lid; `floop wake` continues them."""
    with _open(_config()) as conn:
        _sleep(conn, run_id)


def _sleep(conn: sqlite3.Connection, run_id: str | None) -> None:
    if run_id is None:
        runs = db.list_runs(conn)
        targets = sleep_wake.to_sleep(runs, {r.id: _status(r) for r in runs})
        if not targets:
            typer.echo("no running runs")
            return
    else:
        run = _run_row(conn, run_id)
        current = _status(run)
        if current != "running":
            _fail(f"run {run.id} is {current}, not running")
        targets = [run]
    # The runs' own processes stop them; this command only asks and waits.
    for run in targets:
        db.request_sleep(conn, run.id)
    typer.echo(f"stopping {len(targets)} run(s)")
    pending = list(targets)
    try:
        while pending:
            for run in list(pending):
                row = db.get_run(conn, run.id)
                current = "deleted" if row is None else _status(row)
                if current != "running":
                    typer.echo(sleep_wake.stopped_line(run, current))
                    pending.remove(run)
            if pending:
                time.sleep(SLEEP_WAIT_POLL_S)
    except KeyboardInterrupt:
        typer.echo("the runs still go to sleep; check with: floop status", err=True)
        raise typer.Exit(130) from None
    if run_id is None:
        typer.echo(sleep_wake.ALL_ASLEEP)


@app.command()
def wake(
    run_id: Annotated[
        str | None, typer.Argument(help="One run (default: every asleep run)")
    ] = None,
) -> None:
    """Continue the runs `floop sleep` stopped, each in a background process."""
    config = _config()
    with _open(config) as conn:
        _wake(config, conn, run_id)


def _wake(config: Config, conn: sqlite3.Connection, run_id: str | None) -> None:
    if run_id is None:
        targets = sleep_wake.to_wake(db.list_runs(conn))
        if not targets:
            typer.echo("no asleep runs")
            return
    else:
        run = _run_row(conn, run_id)
        current = _status(run)
        if current != "asleep":
            _fail(f"run {run.id} is {current}, not asleep")
        targets = [run]
    failed = 0
    for run in targets:
        if sleep_wake.flow_changed(run):
            typer.echo(sleep_wake.skipped_line(run), err=True)
            failed += 1
            continue
        try:
            log = _start_background(config, conn, run.id)
        except BackgroundStartError as exc:
            typer.echo(exc.log_tail, err=True)
            typer.echo(f"error: {exc}", err=True)
            failed += 1
            continue
        typer.echo(f"{sleep_wake.ref(run)}  awake, log {log}")
    if failed:
        raise typer.Exit(1)
    if run_id is None:
        typer.echo(sleep_wake.ALL_AWAKE)


@app.command(name="_drive", hidden=True)
def drive(
    run_id: str,
    start: Annotated[bool, typer.Option("--start")] = False,
    answer: Annotated[str | None, typer.Option("--answer")] = None,
    force: Annotated[bool, typer.Option("--force")] = False,
) -> None:
    """Drive a run in this process; started by `--detach`, which already checked everything."""
    config = _config()
    kind = "run" if start else "respond" if answer is not None else "resume"
    typer.echo(detach.header_line(kind, os.getpid(), datetime.now()))
    sys.stdout.flush()
    with _open(config) as conn:
        run = _run_row(conn, run_id)
    with _clean_errors():
        if start:
            outcome = engine.continue_run(
                config, run.id, sys.stdout, fresh=True, expected=("running", None)
            )
        elif answer is not None:
            outcome = engine.continue_run(
                config, run.id, sys.stdout, json.loads(answer), expected=("waiting", run.pid)
            )
        else:
            outcome = engine.continue_run(
                config, run.id, sys.stdout, expected=(run.status, run.pid), force=force
            )
    _report(config, run.id, outcome, run.alias)


@app.command()
def tui() -> None:
    """Browse runs in a terminal UI: answer, resume and delete them (it never runs a flow)."""
    config = _config()
    from floop.tui.app import FloopApp  # Textual loads only for this command

    FloopApp(config).run()


@app.command()
def graph(
    flow: str,
    dir: DirOption = None,
    open_page: Annotated[
        bool, typer.Option("--open", help="Write a local HTML page and open it")
    ] = False,
) -> None:
    """Print a flow's graph: an edge list and Mermaid text."""
    config = _config()
    try:
        spec = _load_trusted(config, flow, _start_dir(dir))
    except FlowError as exc:
        _fail(str(exc))
    drawn = spec.build(FlowContext(None, None, None)).compile().get_graph()
    mermaid = graph_view.mermaid_text(drawn)
    typer.echo(graph_view.edge_list(drawn))
    typer.echo()
    typer.echo(mermaid)
    if open_page:
        page = config.home / "graphs" / f"{flow}.html"
        graph_view.write_page(page, mermaid, flow)
        subprocess.run([graph_view.opener_command(config), str(page)], check=True)
        typer.echo(page)


@app.command()
def delete(
    run_ids: Annotated[list[str] | None, typer.Argument(help="Runs to delete")] = None,
    older_than: Annotated[
        str | None,
        typer.Option(
            "--older-than", help="Delete done runs not updated for this long: 30d, 12h, 45m"
        ),
    ] = None,
    include_failed: Annotated[
        bool, typer.Option("--include-failed", help="With --older-than: also failed and dead runs")
    ] = False,
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            help="Kill a running run's process first; skip the cleanup of a flow that cannot load",
        ),
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="List the runs, delete nothing")
    ] = False,
    yes: Annotated[bool, typer.Option("--yes", help="Do not ask for confirmation")] = False,
    sandboxes: Annotated[
        bool,
        typer.Option("--sandboxes", help="Also remove every sandbox of this home that no run uses"),
    ] = False,
) -> None:
    """Delete runs entirely (their folder, database rows, checkpoints and the flows' own cleanup),
    named by id or picked by age, and the sandboxes they used that no other run uses."""
    try:
        age_s = deletion.check_selectors(run_ids or [], older_than, include_failed, sandboxes)
    except ValueError as exc:
        _fail(str(exc), code=2)
    config = _config()
    with _open(config) as conn:
        _delete(config, conn, run_ids or [], age_s, include_failed, force, dry_run, yes, sandboxes)


def _delete(
    config: Config,
    conn: sqlite3.Connection,
    run_ids: list[str],
    age_s: float | None,
    include_failed: bool,
    force: bool,
    dry_run: bool,
    yes: bool,
    sandboxes: bool,
) -> None:
    """Select, print, ask and execute; the decisions are in `deletion`."""
    try:
        if run_ids:
            found = [(ref, db.resolve_run(conn, ref)) for ref in run_ids]
            runs = deletion.pick_by_id(found, _status, force)
        elif age_s is not None:
            runs = deletion.select_older_than(
                db.list_runs(conn), _status, time.time(), age_s, include_failed
            )
        else:
            runs = []
        chosen = deletion.load_flows(runs, force, refuse=bool(run_ids))
        for warning in chosen.warnings:
            typer.echo(warning, err=True)
        plan = deletion.plan_sandboxes(
            deletion.owned_sandboxes(config),
            db.list_run_sandboxes(conn),
            [r.id for r in chosen.runs],
            every_unused=sandboxes,
        )
    except (deletion.DeleteRefused, ExecutorError) as exc:
        _fail(str(exc))
    count = len(chosen.runs)
    if not count and not plan.to_remove:
        typer.echo("nothing to delete")
        raise typer.Exit(1 if chosen.skipped else 0)
    if count:
        typer.echo(format_status_table(_status_rows(conn, chosen.runs)))
        typer.echo(f"\n{count} run(s) to delete")
    for name in plan.to_remove:
        typer.echo(f"sandbox {name} to remove")
    if dry_run:
        return
    question = deletion.confirm_question(count, len(plan.to_remove))
    if not yes and not deletion.is_yes(typer.prompt(question, default="", show_default=False)):
        typer.echo("aborted", err=True)
        raise typer.Exit(1)
    failures: list[str] = []
    if count:
        deleted, failures = deletion.delete_runs(config, chosen, _status)
        for failure in failures:
            typer.echo(failure, err=True)
        typer.echo(f"deleted {deleted} run(s)" + (f", failed {len(failures)}" if failures else ""))
    if not failures and plan.to_remove:
        remaining = db.list_run_sandboxes(conn)
        try:
            now = deletion.sandboxes_to_remove(
                deletion.owned_sandboxes(config), remaining, plan.candidates
            )
            removed, sandbox_failures = deletion.remove_sandboxes(config, now)
        except ExecutorError as exc:
            removed, sandbox_failures = [], [f"error: {exc}"]
        for name in removed:
            typer.echo(f"sandbox {name} removed")
        for failure in sandbox_failures:
            typer.echo(failure, err=True)
        failures += sandbox_failures
    if failures or chosen.skipped:
        raise typer.Exit(1)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
