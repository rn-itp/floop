# ABOUTME: Runs one agent call for a flow node (ctx.agent.run): profile checks, a calls row before
# ABOUTME: the process starts, the raw .jsonl transcript, schema validation with one retry.
import json
import os
import signal
import sqlite3
import subprocess
import time
import uuid
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langgraph.config import get_config
from pydantic import BaseModel, ValidationError

from floop import db, stopping
from floop.agents.claude import check_profile, claude_argv, write_call_config
from floop.agents.profile import (
    Profile,
    ProfileError,
    load_profile,
    profile_path,
    render_prompt,
)
from floop.agents.stream import (
    AgentError,
    activity_label,
    check_result,
    context_tokens,
    parse,
    summarize,
)
from floop.command_log import CommandLog
from floop.config import Config
from floop.executor import Executor, ExecutorError, executor_for, resolve_isolation
from floop.node_state import task_id_from_namespace
from floop.run_status import parse_etime

__all__ = [
    "AgentError",
    "AgentResult",
    "AgentRunner",
    "Session",
    "call_stem",
    "check_agents",
    "session_to_continue",
    "should_compact",
]
COMPACT_MODES = ("never", "always", "auto")

CALLS_DIR = "calls"
STDERR_TAIL = 2000
INTERRUPTED_PROMPT = (
    "You were interrupted before you finished. Check the current state of your work (for "
    "example `git status`), then finish the task from your earlier instructions."
)
RETRY_PROMPT = (
    "Your output did not match the schema: {error}\nReply again with output that matches it."
)


@dataclass(frozen=True)
class Session:
    """Which session a call uses. Every call names one; nothing is shared implicitly."""

    id: str | None

    @classmethod
    def new(cls) -> "Session":
        return cls(None)

    @classmethod
    def resume(cls, session_id: str) -> "Session":
        return cls(session_id)


@dataclass(frozen=True)
class AgentResult:
    output: Any
    """The validated output_schema object, or the reply text when no schema was given."""
    session_id: str
    transcript_path: str
    """The last call's .jsonl, relative to the run folder."""
    cost_usd: float
    duration_s: float


@dataclass(frozen=True)
class _CallOutcome:
    result: dict[str, Any]
    session_id: str
    transcript: str
    context_tokens: int | None
    compacted: tuple[int, int] | None


def session_to_continue(calls: list) -> str | None:
    """The session to continue after an interruption, from one role's calls in this node and
    round (oldest first): the newest interrupted call that did real work. Continuations killed
    before doing anything are skipped; a finished call means there is nothing to continue."""
    for call in reversed(calls):
        if call.status != "interrupted":
            return None
        if call.last_event not in (None, "started"):
            return call.session_id
    return None


def should_compact(mode: str, tokens: int | None, threshold: int) -> bool:
    """compact= of a call: never, always, or auto (when the context is at least `threshold`)."""
    if mode not in COMPACT_MODES:
        raise ValueError(f"compact must be one of {', '.join(COMPACT_MODES)}, not {mode!r}")
    if mode == "auto":
        return tokens is not None and tokens >= threshold
    return mode == "always"


def check_agents(config: Config, flow_dir: Path) -> None:
    """Check every role profile of a flow, so a run refuses to start instead of failing at its
    first agent call. Raises ProfileError naming the profile file."""
    for path in sorted((flow_dir / "agents").glob("*.toml")):
        _checked(config, flow_dir, path.stem)


def _checked(config: Config, flow_dir: Path, role: str) -> Profile:
    profile = load_profile(flow_dir, role)
    try:
        check_profile(profile, flow_dir)
        isolation = resolve_isolation(config, profile.isolation)
        if (
            isolation.executor == "local"
            and any_shell(profile, flow_dir)
            and not config.allow_any_shell_on_local
        ):
            raise ProfileError(
                f"allows any shell command, and isolation {profile.isolation!r} runs on local "
                "(this machine); use a sandbox, or set allow_any_shell_on_local = true in "
                "config.toml"
            )
    except (ProfileError, ExecutorError) as exc:
        raise ProfileError(f"{profile_path(flow_dir, role)}: {exc}") from exc
    return profile


# Permission modes that let every tool run without asking.
_ALLOW_ALL_MODES = ("bypassPermissions", "auto")


def _unrestricted_bash(tool: str) -> bool:
    if tool == "Bash":
        return True
    if not (tool.startswith("Bash(") and tool.endswith(")")):
        return False
    return set(tool[5:-1].replace(" ", "")) <= {"*", ":"}


def any_shell(profile: Profile, flow_dir: Path) -> bool:
    """True if the profile lets its agent run every shell command, not just some. A guard
    against running such a profile on this machine by accident, not a sandbox: a narrow-looking
    pattern such as `Bash(python:*)` is just as wide and is not caught."""
    if profile.claude.permission_mode in _ALLOW_ALL_MODES:
        return True
    allowed = list(profile.tools.allow)
    if profile.claude.settings:
        settings = json.loads((flow_dir / profile.claude.settings).read_text())
        permissions = settings.get("permissions")
        if not isinstance(permissions, dict):
            permissions = {}
        if permissions.get("defaultMode") in _ALLOW_ALL_MODES:
            return True
        allowed += [t for t in permissions.get("allow") or [] if isinstance(t, str)]
    return any(_unrestricted_bash(tool) for tool in allowed)


def call_stem(seq: int, node: str, round: int | None) -> str:
    return f"{seq:03d}-{node}" + ("" if round is None else f"-r{round}")


class AgentRunner:
    def __init__(self, config: Config, run_id: str, run_dir: Path, flow_dir: Path) -> None:
        self.config = config
        self.run_id = run_id
        self.run_dir = run_dir
        self.flow_dir = flow_dir

    def run(
        self,
        role: str,
        inputs: dict[str, str],
        cwd: Path,
        session: Session,
        output_schema: type[BaseModel] | None = None,
        round: int | None = None,
        compact: str = "never",
        workspace: Path | None = None,
    ) -> AgentResult:
        """Run one agent call in `cwd`. compact: `never`, `always`, or `auto` (compact the
        session after the call when its context is at least config compact_above_tokens).
        `workspace` is the host folder the executor mounts (default: cwd); cwd must be in it."""
        should_compact(compact, None, 1)  # reject an unknown mode before anything runs
        node = _current_node()
        profile, executor = self._prepare(role, workspace or cwd)
        prompt = self._render(profile, role, inputs, session)
        schema = None if output_schema is None else output_schema.model_json_schema()
        # This node's previous attempt was cut off mid-call (kill -9, Ctrl-C): continue that
        # session instead of starting the task over. A call that never got going starts over.
        with self._db() as conn:
            earlier = db.calls_for(conn, self.run_id, node, round, role, "call")
        unfinished = session_to_continue(earlier)
        if unfinished is not None:
            session, prompt = Session.resume(unfinished), INTERRUPTED_PROMPT

        started = time.monotonic()
        cost = 0.0
        call = self._call(executor, profile, node, round, role, cwd, prompt, session, schema)
        cost += call.result.get("total_cost_usd") or 0.0
        output: Any = call.result.get("result", "")
        if output_schema is not None:
            output, error = _validate(output_schema, call.result)
            if error is not None:
                retry = RETRY_PROMPT.format(error=error)
                call = self._call(
                    executor,
                    profile,
                    node,
                    round,
                    role,
                    cwd,
                    retry,
                    Session.resume(call.session_id),
                    schema,
                )
                cost += call.result.get("total_cost_usd") or 0.0
                output, error = _validate(output_schema, call.result)
                if error is not None:
                    raise AgentError(f"output did not match {output_schema.__name__}: {error}")
        session_id = call.session_id
        if should_compact(compact, call.context_tokens, self.config.compact_above_tokens):
            session_id = self._compact_or_keep(
                executor, profile, node, round, role, cwd, session_id
            )
        return AgentResult(
            output=output,
            session_id=session_id,
            transcript_path=call.transcript,
            cost_usd=cost,
            duration_s=time.monotonic() - started,
        )

    def _render(self, profile: Profile, role: str, inputs: dict[str, str], session: Session) -> str:
        """The prompt of a call: `prompt` for a new session; for a resumed one `resume_prompt`
        (or, as the first call after a compact, `compact_prompt`, else the full `prompt`)."""
        rel, short = profile.prompt, False
        if session.id is not None:
            if not profile.resume_prompt:
                raise ProfileError(
                    f"{profile_path(self.flow_dir, role)}: role {role!r} cannot be resumed; "
                    "add resume_prompt to its profile"
                )
            rel, short = profile.resume_prompt, True
            with self._db() as conn:
                if db.last_call_kind(conn, self.run_id, session.id) == "compact":
                    rel, short = (
                        (profile.compact_prompt, True)
                        if profile.compact_prompt
                        else (
                            profile.prompt,
                            False,
                        )
                    )
        try:
            return render_prompt((self.flow_dir / rel).read_text(), inputs, allow_unused=short)
        except ProfileError as exc:
            raise ProfileError(f"{self.flow_dir / rel}: {exc}") from exc

    def compact_before_gate(
        self,
        role: str,
        session_id: str,
        cwd: Path,
        round: int | None = None,
        workspace: Path | None = None,
    ) -> str:
        """Before a human gate (answered maybe hours later, with a cold cache): compact the
        session if its context is at least config compact_before_gate_above_tokens. Returns
        the session id to resume next."""
        node = _current_node()
        with self._db() as conn:
            tokens = db.session_context_tokens(conn, self.run_id, session_id)
        if tokens is None or tokens < self.config.compact_before_gate_above_tokens:
            return session_id
        profile, executor = self._prepare(role, workspace or cwd)
        return self._compact_or_keep(executor, profile, node, round, role, cwd, session_id)

    def compact_after_stop(self, call: db.CallRow) -> None:
        """After the run went to sleep: compact the session of a call it stopped, as before a
        gate, when its context (the transcript's last turn, else the session's last finished
        call) is at least config compact_before_gate_above_tokens. Best effort; a call recorded
        without its cwd is left alone."""
        if call.cwd is None or call.workspace is None:
            return
        stem = call_stem(call.seq, call.node, call.round)
        transcript = self.run_dir / CALLS_DIR / f"{stem}.jsonl"
        tokens = None
        if transcript.exists():
            tokens = context_tokens(summarize(parse(transcript.read_text().splitlines())))
        if tokens is None:
            with self._db() as conn:
                tokens = db.session_context_tokens(conn, self.run_id, call.session_id)
        if tokens is None or tokens < self.config.compact_before_gate_above_tokens:
            return
        profile, executor = self._prepare(call.role, Path(call.workspace))
        self._compact_or_keep(
            executor, profile, call.node, call.round, call.role, Path(call.cwd), call.session_id
        )

    def _prepare(self, role: str, workspace: Path) -> tuple[Profile, Executor]:
        # Checked again here: a profile may have changed since the run started.
        profile = _checked(self.config, self.flow_dir, role)
        commands = CommandLog(self.config, self.run_id, self.run_dir)
        executor = executor_for(self.config, profile.isolation, workspace, commands)
        if self.config.model_override is not None:
            profile = profile.model_copy(update={"model": self.config.model_override})
        executor.ensure_ready()
        if executor.sandbox is not None:
            with self._db() as conn:
                db.record_sandbox(conn, self.run_id, executor.sandbox)
        return profile, executor

    def _compact(
        self,
        executor: Executor,
        profile: Profile,
        node: str,
        round: int | None,
        role: str,
        cwd: Path,
        session_id: str,
    ) -> str:
        call = self._call(
            executor,
            profile,
            node,
            round,
            role,
            cwd,
            "/compact",
            Session.resume(session_id),
            None,
            kind="compact",
        )
        if call.compacted is None:
            raise AgentError(f"/compact of session {session_id} did not compact it")
        return call.session_id

    def _compact_or_keep(
        self,
        executor: Executor,
        profile: Profile,
        node: str,
        round: int | None,
        role: str,
        cwd: Path,
        session_id: str,
    ) -> str:
        """Compaction is an optimisation: when it fails, keep the uncompacted session (the
        compaction row records the failure) instead of failing the node and losing its work."""
        try:
            return self._compact(executor, profile, node, round, role, cwd, session_id)
        except AgentError:
            return session_id

    def _call(
        self,
        executor: Executor,
        profile: Profile,
        node: str,
        round: int | None,
        role: str,
        cwd: Path,
        prompt: str,
        session: Session,
        schema: dict[str, Any] | None,
        kind: str = "call",
    ) -> _CallOutcome:
        with self._db() as conn:
            resumed = session.id is not None
            session_id = session.id if resumed else str(uuid.uuid4())
            # The row exists before the process starts, so no call ever runs unrecorded.
            seq = db.call_started(
                conn,
                self.run_id,
                node,
                round,
                role,
                session_id,
                resumed,
                kind,
                _current_task_id(),
                cwd=str(cwd),
                workspace=None if executor.workspace is None else str(executor.workspace),
            )
            stem = call_stem(seq, node, round)
            calls = self.run_dir / CALLS_DIR
            transcript = calls / f"{stem}.jsonl"
            stderr_path = calls / f"{stem}.stderr"
            exit_code = None
            try:
                calls.mkdir(parents=True, exist_ok=True)
                prompt_path = calls / f"{stem}.prompt.md"
                prompt_path.write_text(prompt)
                config_dir = calls / f"{stem}.config"
                files = write_call_config(profile, self.flow_dir, executor.agent_home, config_dir)
                # A fresh copy per call, outside the workspace: the agent cannot edit what its
                # next call reads.
                staged = executor.stage(config_dir, f"{self.run_id}-{stem}")
                argv = claude_argv(
                    profile, files.moved_to(staged), session_id, resumed, schema, executor.add_dirs
                )
                with executor.spawn(argv, cwd, stderr_path, stdin_path=prompt_path) as proc:
                    lines = []
                    try:
                        db.call_pid(conn, self.run_id, seq, proc.pid, executor.kill_ref(proc))
                        # A sleep kills the agent from another thread; this one then raises
                        # RunStopping (a KeyboardInterrupt: the call is `interrupted`).
                        with stopping.tracked(lambda: executor.kill(proc)):
                            with transcript.open("w") as out:
                                for line in proc.stdout:
                                    out.write(line)
                                    out.flush()
                                    lines.append(line)
                                    # Events come per message block, not per token, so each label
                                    # is written as it arrives (status shows it while a tool runs).
                                    for event in parse([line]):
                                        label = activity_label(event)
                                        if label is not None:
                                            _record_activity(conn, self.run_id, seq, label)
                            stopping.check()
                    except BaseException:
                        # Don't leave the agent running (Popen's exit would wait for it), also on
                        # Ctrl-C: the agent's own process group never sees the terminal's SIGINT.
                        executor.kill(proc)
                        raise
                # What the agent left running in the background (a server, a watcher) must not
                # outlive its call: in a reused sandbox it would reach into the next calls.
                executor.kill(proc)
                exit_code = proc.returncode
                summary = summarize(parse(lines))
                if exit_code != 0:
                    raise AgentError(f"claude exited {exit_code}: {_tail(stderr_path)}")
                final_session = check_result(summary, session_id, new=not resumed)
            except KeyboardInterrupt:
                # Resumable: the next attempt of this node continues the session.
                db.call_ended(
                    conn, self.run_id, seq, "interrupted", exit_code, None, None, None, None, None
                )
                raise
            except Exception as exc:
                db.call_ended(
                    conn, self.run_id, seq, "failed", exit_code, None, None, None, None, str(exc)
                )
                if isinstance(exc, AgentError):
                    raise
                raise AgentError(f"agent call {stem} failed: {exc}") from exc
            result = summary.result
            db.call_ended(
                conn,
                self.run_id,
                seq,
                "done",
                exit_code,
                final_session,
                result.get("total_cost_usd"),
                result.get("num_turns"),
                result.get("permission_denials") or [],
                None,
                context_tokens=context_tokens(summary),
            )
            return _CallOutcome(
                result=result,
                session_id=final_session,
                transcript=f"{CALLS_DIR}/{transcript.name}",
                context_tokens=context_tokens(summary),
                compacted=summary.compacted,
            )

    def _db(self) -> AbstractContextManager[sqlite3.Connection]:
        """A connection for one use (any thread: LangGraph runs parallel nodes in worker
        threads), closed after the block."""
        return db.connect(db.db_file(self.config.home))


# `ps` reports whole seconds, so a start up to two seconds before the call still matches.
_STARTED_BEFORE_S = 2
# The process starts after the call's row, its files and (sbx) their copy into the sandbox; a
# claude started later (an interactive session after the crash) is not the agent.
_STARTED_AFTER_S = 30


def is_leftover_agent(command: str, leader: bool, started: float, started_at: float) -> bool:
    """Whether a live process is the agent of a call that started at `started_at` and not a
    reused pid: a group leader whose command names claude, started around the call's start."""
    in_window = started_at - _STARTED_BEFORE_S <= started <= started_at + _STARTED_AFTER_S
    return "claude" in command and leader and in_window


def kill_leftover_agent(pid: int, started_at: float) -> bool:
    """Kill the process group of an agent call (started at `started_at`) left over from a
    crashed run. True if something was killed.

    If `pid` is gone, its group may still hold the agent's children; a group id cannot be
    reused while the group exists, so killing it is safe. If `pid` is alive, it must be our
    agent and not a reused pid (`is_leftover_agent`)."""
    ps = subprocess.run(
        ["ps", "-o", "etime=,command=", "-p", str(pid)], capture_output=True, text=True
    )
    if ps.returncode == 0 and ps.stdout.strip():
        etime, _, command = ps.stdout.strip().partition(" ")
        started = time.time() - parse_etime(etime)
        try:
            leader = os.getpgid(pid) == pid
        except ProcessLookupError:
            return False
        if not is_leftover_agent(command, leader, started, started_at):
            return False
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _record_activity(conn, run_id: str, seq: int, label: str) -> None:
    """Activity is only for display: a failed write must never fail the agent call."""
    try:
        db.call_activity(conn, run_id, seq, time.time(), label)
    except sqlite3.Error:
        pass


def _current_node() -> str:
    try:
        return get_config()["metadata"]["langgraph_node"]
    except (RuntimeError, KeyError) as exc:
        raise AgentError("ctx.agent.run must be called inside a flow node") from exc


def _current_task_id() -> str | None:
    try:
        return task_id_from_namespace(get_config()["metadata"].get("langgraph_checkpoint_ns"))
    except (RuntimeError, KeyError):
        return None


def _validate(
    schema: type[BaseModel], result: dict[str, Any]
) -> tuple[BaseModel | None, str | None]:
    raw = result.get("structured_output")
    if raw is None:
        return None, "no structured output was returned"
    try:
        return schema.model_validate(raw), None
    except ValidationError as exc:
        return None, str(exc)


def _tail(path: Path) -> str:
    text = path.read_text() if path.exists() else ""
    return text[-STDERR_TAIL:].strip() or "(no stderr)"
