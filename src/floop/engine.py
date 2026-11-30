# ABOUTME: Runs a flow: builds its LangGraph graph with a SqliteSaver on factory.db, streams the
# ABOUTME: steps into the steps table and the terminal, keeps a heartbeat, and records the outcome.
import json
import os
import secrets
import signal
import sqlite3
import sys
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, TextIO

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from pydantic import BaseModel

from floop import aliases, db, stopping
from floop.agents.runner import AgentRunner, check_agents, kill_leftover_agent
from floop.config import Config
from floop.context import FlowContext
from floop.discovery import FlowError, FlowSpec, load_flow
from floop.executor import kill_leftover
from floop.flow_hash import flow_hash
from floop.gate import resolve_schema
from floop.run_status import pid_alive

HEARTBEAT_INTERVAL_S = 5.0
# How often the run's process looks for a sleep request (`floop sleep`).
SLEEP_POLL_S = 1.0
# After a sleep killed the run's processes: how long the main thread has to notice (a killed
# command or agent raises there) before it is interrupted (pure Python work, e.g. time.sleep).
SLEEP_INTERRUPT_AFTER_S = 2.0
# Flows bound their own loops; LangGraph's default of 25 supersteps is far too low for them.
RECURSION_LIMIT = 10_000


class RunClaimedError(Exception):
    """Another process took the run over between the check and the claim, or still drives it."""


class RunTakenOverError(RunClaimedError):
    """Another process claimed the run while this one drove it; this one stopped."""


@dataclass
class Outcome:
    status: Literal["waiting", "done", "failed", "asleep"]
    gate: dict[str, Any] | None = None
    error: str | None = None


def db_path(config: Config):
    return db.db_file(config.home)


def run_dir(config: Config, run_id: str):
    return config.home / "runs" / run_id


def run_line(run_id: str, alias: str | None) -> str:
    """`run <id> (<alias>)`, or `run <id>` for a run without an alias."""
    return f"run {run_id} ({alias})" if alias else f"run {run_id}"


def new_run_id(flow: str) -> str:
    return f"{flow}-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"


def requested_alias(spec: FlowSpec, args: BaseModel, name: str | None) -> str | None:
    """The alias asked for: `--alias`, else the flow's `alias(args)`; None when neither (the run
    then has no alias). A flow's alias that is not valid is a flow bug."""
    if name is not None:
        return aliases.normalise(name)
    if spec.alias is None:
        return None
    try:
        derived = spec.alias(args)
        if not isinstance(derived, str):
            raise aliases.AliasError(f"alias() returned {derived!r}, not a string")
        return aliases.normalise(derived)
    except aliases.AliasError as exc:
        raise FlowError(f"flow {spec.name}: its alias(args) gave an invalid name: {exc}") from exc
    except Exception as exc:
        raise FlowError(
            f"flow {spec.name}: alias(args) failed: {type(exc).__name__}: {exc}"
        ) from exc


def start_run(
    config: Config, spec: FlowSpec, args: BaseModel, out: TextIO, name: str | None = None
) -> tuple[str, Outcome]:
    """Create the run and drive it. `name` is the alias asked for with `--alias`. A taken alias
    raises db.AliasTakenError before any run row or folder exists."""
    run_id, _ = create_run(config, spec, args, out, name)
    return run_id, continue_run(config, run_id, out, fresh=True, expected=("running", None))


def create_run(
    config: Config, spec: FlowSpec, args: BaseModel, out: TextIO, name: str | None = None
) -> tuple[str, str]:
    """Check the agents, create the run row and folder and print `run <id> (<alias>)`, without
    driving the run. Returns the run id and its alias."""
    check_agents(config, spec.dir)
    alias = requested_alias(spec, args, name)
    run_id = new_run_id(spec.name)
    now = time.time()
    with db.connect(db_path(config)) as conn:
        db.create_run(
            conn,
            db.RunRow(
                id=run_id,
                flow=spec.name,
                flow_dir=spec.dir,
                flow_hash=flow_hash(spec.dir),
                args_json=args.model_dump_json(),
                status="running",
                pid=None,
                heartbeat_at=None,
                created_at=now,
                updated_at=now,
                error=None,
                alias=alias,
            ),
        )
    run_dir(config, run_id).mkdir(parents=True)
    _line(out, run_line(run_id, alias))
    return run_id, alias


def continue_run(
    config: Config,
    run_id: str,
    out: TextIO,
    resume_value: dict[str, Any] | None = None,
    expected: tuple[str, int | None] | None = None,
    fresh: bool = False,
    force: bool = False,
) -> Outcome:
    """Drive an existing run on; with `fresh` it is a new run and starts from the graph's
    beginning. `expected` is the (status, pid) the caller checked; the claim
    fails with RunClaimedError if the run changed since, so two processes never drive one run.
    A running run whose process is alive is refused too (RunClaimedError), whatever its
    heartbeat, unless `force`: that pid may be another program's now. A process that finds its
    run claimed by another one stops with RunTakenOverError."""
    with db.connect(db_path(config)) as conn:
        run = db.get_run(conn, run_id)
        if run is None:
            raise KeyError(run_id)
        spec = load_flow(run.flow, run.flow_dir)
        args = spec.args_model.model_validate(json.loads(run.args_json))
        graph_input = (
            {} if fresh else None if resume_value is None else Command(resume=resume_value)
        )
        claim = expected if expected is not None else (run.status, run.pid)
        return _drive(config, conn, spec, args, run_id, graph_input, out, claim, force)


def build_graph(config: Config, spec: FlowSpec, args: BaseModel | None, run_id: str | None):
    folder = run_dir(config, run_id) if run_id else None
    ctx = FlowContext(
        run_id=run_id,
        run_dir=folder,
        args=args,
        agent=AgentRunner(config, run_id, folder, spec.dir) if run_id else None,
        config=config if run_id else None,
    )
    saver_conn = sqlite3.connect(db_path(config), check_same_thread=False, timeout=db.DB_TIMEOUT_S)
    try:
        return spec.build(ctx).compile(checkpointer=SqliteSaver(saver_conn)), saver_conn
    except BaseException:
        saver_conn.close()
        raise


def waiting_gate(config: Config, run: db.RunRow) -> tuple[dict[str, Any], type[BaseModel]]:
    """The payload of the gate the run waits on (message, artifacts, schema name) and its answer
    schema; FlowError if the run has no open gate."""
    spec = load_flow(run.flow, run.flow_dir)
    payload = _open_gate(config, spec, run.id)
    if payload is None:
        raise FlowError(f"run {run.id} has no open gate")
    return payload, resolve_schema(spec.module, payload["schema"])


def run_and_gate(config: Config, run: db.RunRow) -> tuple[db.RunRow, dict[str, Any] | None]:
    """The run and the payload of the gate it waits on (None if it is not waiting). A run row
    read before an answer landed is waiting while its checkpoint is past the gate: the row is
    read again. FlowError if the run is waiting without a gate, or was deleted meanwhile."""
    if run.status != "waiting":
        return run, None
    spec = load_flow(run.flow, run.flow_dir)
    payload = _open_gate(config, spec, run.id)
    if payload is not None:
        return run, payload
    with db.connect(db_path(config)) as conn:
        current = db.get_run(conn, run.id)
    if current is None:
        raise FlowError(f"run {run.id} was deleted")
    if current.status == "waiting":
        # At a later gate already, or waiting without one (an error, as in waiting_gate).
        payload, _ = waiting_gate(config, current)
    return current, payload


def _open_gate(config: Config, spec: FlowSpec, run_id: str) -> dict[str, Any] | None:
    graph, saver_conn = build_graph(config, spec, None, run_id)
    try:
        snapshot = graph.get_state({"configurable": {"thread_id": run_id}})
    finally:
        saver_conn.close()
    payloads = [i.value for task in snapshot.tasks for i in task.interrupts]
    return payloads[0] if payloads else None


def kill_open_calls(conn: sqlite3.Connection, run_id: str, pid: int | None = None) -> None:
    """Agent calls of a crashed or killed process: their process group may still be working.
    None are killed if the process `pid` no longer drives the run."""
    for call in db.close_open_calls(conn, run_id, pid):
        if call.pid is not None:
            kill_leftover_agent(call.pid, call.started_at)
        # Inside a sandbox the agent outlives its host `sbx exec` process.
        kill_leftover(call.kill_ref)


def _drive(
    config: Config,
    conn: sqlite3.Connection,
    spec: FlowSpec,
    args: BaseModel,
    run_id: str,
    graph_input: Any,
    out: TextIO,
    expected: tuple[str, int | None],
    force: bool = False,
) -> Outcome:
    status, pid = expected
    if status == "running" and pid is not None and not force and pid_alive(pid):
        raise RunClaimedError(
            f"run {run_id} is still running in pid {pid} (its heartbeat may only be late, e.g. "
            f"after the laptop slept); if pid {pid} is not floop, take the run over with --force"
        )
    owner = os.getpid()
    if not db.claim_run(conn, run_id, owner, *expected):
        raise RunClaimedError(f"run {run_id} was taken over by another process")
    claimed_at = time.time()
    db.close_open_steps(conn, run_id, "killed")
    db.close_open_commands(conn, run_id)
    kill_open_calls(conn, run_id)
    sleep = _SleepSwitch(threading.get_ident())
    ctrl_c = _CtrlCStopsAll()
    stop = threading.Event()
    lost = threading.Event()

    def on_lost() -> None:
        lost.set()
        sleep.fire()

    def taken_over() -> RunTakenOverError:
        """Stop this process's commands and agents: the run is no longer its own."""
        lost.set()
        stopping.stop_all()
        return RunTakenOverError(f"run {run_id} was taken over by another process; stopped")

    beat = threading.Thread(
        target=_watch,
        args=(db_path(config), run_id, owner, stop, sleep.fire, on_lost),
        daemon=True,
    )
    beat.start()
    graph_config = {"configurable": {"thread_id": run_id}, "recursion_limit": RECURSION_LIMIT}
    open_steps: dict[str, tuple[int, float]] = {}
    saver_conn = None
    graph = None
    try:
        graph, saver_conn = build_graph(config, spec, args, run_id)
        if graph_input is None and graph.checkpointer.get_tuple(graph_config) is None:
            # Failed before its first checkpoint (e.g. in build): it starts from the beginning.
            graph_input = {}
        ctrl_c.install()
        sleep.armed(True)
        for event in graph.stream(graph_input, graph_config, stream_mode="tasks"):
            if "input" in event:
                seq = db.step_started(conn, run_id, event["name"], event["id"], owner)
                if seq is None:
                    raise taken_over()
                open_steps[event["id"]] = (seq, time.time())
                continue
            seq, started = open_steps.pop(event["id"])
            if event["interrupts"]:
                db.step_ended(conn, run_id, seq, "waiting", owner)
            elif isinstance(event["error"], KeyboardInterrupt):
                # A sleep killed its process (RunStopping): it reruns on wake like a killed step.
                db.step_ended(conn, run_id, seq, "killed", owner)
            elif event["error"] is not None:
                db.step_ended(conn, run_id, seq, "failed", owner)
            else:
                db.step_ended(conn, run_id, seq, "done", owner)
                _line(out, f"{event['name']:<20} {time.time() - started:6.1f}s")
        if sleep.catch() and not lost.is_set():
            # Stopped as the graph ended on its own: nothing is left to stop.
            stopping.reset()
        snapshot = graph.get_state(graph_config)
        interrupts = [i.value for task in snapshot.tasks for i in task.interrupts]
        outcome = Outcome("waiting", gate=interrupts[0]) if interrupts else Outcome("done")
        if lost.is_set() or not db.set_status(conn, run_id, outcome.status, pid=owner):
            raise taken_over()
        return outcome
    except KeyboardInterrupt:
        slept = sleep.catch()
        if lost.is_set():
            raise taken_over() from None
        if slept:
            return _fall_asleep(
                config, conn, spec, graph, graph_config, run_id, open_steps, claimed_at, owner
            )
        # Ctrl-C counts as a kill: the open steps may rewrite their artifacts on resume.
        for seq, _ in open_steps.values():
            db.step_ended(conn, run_id, seq, "killed", owner)
        db.close_open_commands(conn, run_id, owner)
        error = f"interrupted (Ctrl-C); continue with: floop resume {run_id}"
        if not db.set_status(conn, run_id, "failed", error=error, pid=owner):
            raise taken_over() from None
        return Outcome("failed", error=error)
    except Exception as exc:
        slept = sleep.catch()
        if lost.is_set():
            raise taken_over() from None
        if slept and graph is not None:
            # Whatever a killed process made a node raise, the run is going to sleep.
            return _fall_asleep(
                config, conn, spec, graph, graph_config, run_id, open_steps, claimed_at, owner
            )
        for seq, _ in open_steps.values():
            db.step_ended(conn, run_id, seq, "failed", owner)
        traceback.print_exc(file=sys.stderr)
        if not db.set_status(conn, run_id, "failed", error=str(exc), pid=owner):
            raise taken_over() from None
        return Outcome("failed", error=str(exc))
    finally:
        ctrl_c.restore()
        stopping.reset()
        stop.set()
        beat.join()
        if saver_conn is not None:
            saver_conn.close()


class _CtrlCStopsAll:
    """While the graph streams: Ctrl-C (SIGINT) also kills the processes the run has alive in
    other threads. LangGraph waits for every parallel task before the KeyboardInterrupt
    surfaces, so a branch's command would otherwise run to its end. Python delivers signals to
    the main thread only: a run driven from another thread keeps the default handling."""

    def __init__(self) -> None:
        self._previous = None
        self._stopper: threading.Thread | None = None

    def install(self) -> None:
        if threading.current_thread() is threading.main_thread():
            self._previous = signal.signal(signal.SIGINT, self._stop_all)

    def restore(self) -> None:
        if self._previous is not None:
            signal.signal(signal.SIGINT, self._previous)
            self._previous = None
        if self._stopper is not None:
            # Done before the stop is reset, so it cannot set it again afterwards.
            self._stopper.join()

    def _stop_all(self, signum, frame) -> None:
        # In a thread: the main thread may hold the stopping lock where this handler runs.
        self._stopper = threading.Thread(target=stopping.stop_all, daemon=True)
        self._stopper.start()
        raise KeyboardInterrupt


class _SleepSwitch:
    """Stops the run for a sleep request: only while its graph streams (outside of that the run
    ends on its own), and at most once. Kills every process the run has alive (in any thread);
    the main thread then raises where it waited on one. Only if it has not noticed after
    SLEEP_INTERRUPT_AFTER_S is it interrupted (SIGINT, a KeyboardInterrupt in Python): a second
    interruption on top of a noticed stop would land in the middle of going to sleep."""

    def __init__(self, main_thread: int) -> None:
        self.main_thread = main_thread
        self.fired = False
        self._armed = False
        self._caught = False
        self._lock = threading.Lock()

    def armed(self, value: bool) -> None:
        with self._lock:
            self._armed = value

    def catch(self) -> bool:
        """Called by the main thread once it stopped driving the graph (an exception or the
        end): no interrupt is sent after this. True if a sleep had fired."""
        with self._lock:
            self._armed = False
            self._caught = True
            return self.fired

    def fire(self) -> bool:
        """True once the run was stopped; False while it cannot be (try again later)."""
        with self._lock:
            if not self._armed:
                return False
            self.fired = True
            self._armed = False
        stopping.stop_all()
        deadline = time.monotonic() + SLEEP_INTERRUPT_AFTER_S
        while time.monotonic() < deadline:
            with self._lock:
                if self._caught:
                    return True
            time.sleep(0.05)
        with self._lock:
            if not self._caught:
                signal.pthread_kill(self.main_thread, signal.SIGINT)
        return True


def _fall_asleep(
    config: Config,
    conn: sqlite3.Connection,
    spec: FlowSpec,
    graph,
    graph_config: dict[str, Any],
    run_id: str,
    open_steps: dict[str, tuple[int, float]],
    claimed_at: float,
    owner: int,
) -> Outcome:
    """After a sleep stopped the run: its open steps were killed (they rerun on wake), the
    sessions of the agent calls it stopped are compacted, as before a gate. The status comes
    from the checkpoint: a run that reached its gate or its end meanwhile is waiting or done.
    RunTakenOverError if another process claimed the run meanwhile."""
    for seq, _ in open_steps.values():
        db.step_ended(conn, run_id, seq, "killed", owner)
    db.close_open_commands(conn, run_id, owner)
    kill_open_calls(conn, run_id, owner)
    stopping.reset()
    lost = RunTakenOverError(f"run {run_id} was taken over by another process; stopped")
    if not db.drives_run(conn, run_id, owner):
        # The sessions are the new owner's to continue now.
        raise lost
    _compact_stopped_calls(config, conn, spec, run_id, claimed_at)
    snapshot = graph.get_state(graph_config)
    interrupts = [i.value for task in snapshot.tasks for i in task.interrupts]
    if interrupts:
        outcome = Outcome("waiting", gate=interrupts[0])
    else:
        outcome = Outcome("asleep" if snapshot.next else "done")
    if not db.set_status(conn, run_id, outcome.status, pid=owner):
        raise lost
    return outcome


def _compact_stopped_calls(
    config: Config, conn: sqlite3.Connection, spec: FlowSpec, run_id: str, since: float
) -> None:
    """The newest call per session that this process started and the sleep interrupted after
    it did real work; best effort (a Ctrl-C or a failure only skips it)."""
    stopped: dict[str, db.CallRow] = {}
    for call in db.list_calls(conn, run_id):
        if (
            call.kind == "call"
            and call.status == "interrupted"
            and call.started_at >= since
            and call.last_event not in (None, "started")
        ):
            stopped[call.session_id] = call
    if not stopped:
        return
    runner = AgentRunner(config, run_id, run_dir(config, run_id), spec.dir)
    for call in stopped.values():
        try:
            runner.compact_after_stop(call)
        except (Exception, KeyboardInterrupt):
            traceback.print_exc(file=sys.stderr)


def _line(out: TextIO, text: str) -> None:
    """One log line, flushed at once: a piped stdout must still show progress as it happens."""
    out.write(text + "\n")
    out.flush()


def _watch(
    path: Path,
    run_id: str,
    pid: int,
    stop: threading.Event,
    on_sleep: Callable[[], bool],
    on_lost: Callable[[], None],
    poll_s: float = SLEEP_POLL_S,
    beat_every_s: float = HEARTBEAT_INTERVAL_S,
    db_timeout_s: float = db.DB_TIMEOUT_S,
) -> None:
    """The heartbeat of the run the process `pid` drives (every `beat_every_s`), and a look for
    a sleep request every `poll_s`. It keeps beating after a sleep stopped the run: its
    compaction can take a minute, and a stale heartbeat would show the run dead. A failing
    database (locked longer than `db_timeout_s`) only skips a beat. It calls on_lost and ends
    when another process claimed the run."""
    beat_at = time.monotonic()
    slept = False
    with db.connect(path, db_timeout_s) as conn:
        while not stop.wait(poll_s):
            try:
                if time.monotonic() - beat_at >= beat_every_s:
                    if not db.heartbeat(conn, run_id, pid):
                        on_lost()
                        return
                    beat_at = time.monotonic()
                if not slept and db.sleep_requested(conn, run_id):
                    slept = on_sleep()
            except sqlite3.Error as exc:
                print(f"warning: heartbeat of run {run_id} failed: {exc}", file=sys.stderr)
