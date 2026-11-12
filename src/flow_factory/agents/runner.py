# ABOUTME: Runs one agent call for a flow node (ctx.agent.run): profile checks, a calls row before
# ABOUTME: the process starts, the raw .jsonl transcript, schema validation with one retry.
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langgraph.config import get_config
from pydantic import BaseModel, ValidationError

from flow_factory import db
from flow_factory.agents.claude import check_profile, claude_argv, write_call_config
from flow_factory.agents.profile import (
    Profile,
    ProfileError,
    load_profile,
    profile_path,
    render_prompt,
)
from flow_factory.agents.stream import AgentError, check_result, parse, summarize
from flow_factory.config import Config
from flow_factory.executor import Executor, ExecutorError, executor_for

__all__ = ["AgentError", "AgentResult", "AgentRunner", "Session", "call_stem"]

CALLS_DIR = "calls"
STDERR_TAIL = 2000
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


def call_stem(seq: int, node: str, round: int | None) -> str:
    return f"{seq:03d}-{node}" + ("" if round is None else f"-r{round}")


class AgentRunner:
    def __init__(self, config: Config, run_id: str, run_dir: Path, flow_dir: Path) -> None:
        self.config = config
        self.run_id = run_id
        self.run_dir = run_dir
        self.flow_dir = flow_dir
        self._conn = None

    def run(
        self,
        role: str,
        inputs: dict[str, str],
        cwd: Path,
        session: Session,
        output_schema: type[BaseModel] | None = None,
        round: int | None = None,
    ) -> AgentResult:
        node = _current_node()
        profile = load_profile(self.flow_dir, role)
        where = profile_path(self.flow_dir, role)
        try:
            check_profile(profile, self.flow_dir)
            executor = executor_for(self.config, profile.isolation)
        except (ProfileError, ExecutorError) as exc:
            raise ProfileError(f"{where}: {exc}") from exc
        prompt = render_prompt((self.flow_dir / profile.prompt).read_text(), inputs)
        schema = None if output_schema is None else output_schema.model_json_schema()
        executor.ensure_ready()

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
        return AgentResult(
            output=output,
            session_id=call.session_id,
            transcript_path=call.transcript,
            cost_usd=cost,
            duration_s=time.monotonic() - started,
        )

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
    ) -> _CallOutcome:
        conn = self._db()
        resumed = session.id is not None
        session_id = session.id if resumed else str(uuid.uuid4())
        # The row exists before the process starts, so no call ever runs unrecorded.
        seq = db.call_started(conn, self.run_id, node, round, role, session_id, resumed)
        stem = call_stem(seq, node, round)
        calls = self.run_dir / CALLS_DIR
        transcript = calls / f"{stem}.jsonl"
        stderr_path = calls / f"{stem}.stderr"
        exit_code = None
        try:
            files = write_call_config(
                profile, self.flow_dir, executor.agent_home, calls / f"{stem}.config"
            )
            argv = claude_argv(profile, files, prompt, session_id, resumed, schema)
            with executor.spawn(argv, cwd, stderr_path) as proc:
                db.call_pid(conn, self.run_id, seq, proc.pid)
                lines = []
                with transcript.open("w") as out:
                    for line in proc.stdout:
                        out.write(line)
                        out.flush()
                        lines.append(line)
            exit_code = proc.returncode
            summary = summarize(parse(lines))
            if exit_code != 0:
                raise AgentError(f"claude exited {exit_code}: {_tail(stderr_path)}")
            final_session = check_result(summary, session_id, new=not resumed)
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
        )
        return _CallOutcome(
            result=result,
            session_id=final_session,
            transcript=f"{CALLS_DIR}/{transcript.name}",
        )

    def _db(self):
        if self._conn is None:
            self._conn = db.open_db(self.config.home / "factory.db")
        return self._conn


def _current_node() -> str:
    try:
        return get_config()["metadata"]["langgraph_node"]
    except (RuntimeError, KeyError) as exc:
        raise AgentError("ctx.agent.run must be called inside a flow node") from exc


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
