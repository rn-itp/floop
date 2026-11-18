# ABOUTME: The data behind the run screen's node tabs: which tabs a node has, its executions and
# ABOUTME: their commands, state and files, and incremental readers for logs and agent traces.
import json
from collections import deque
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from floop.agents.runner import CALLS_DIR, call_stem
from floop.agents.stream import format_trace, parse
from floop.command_log import RUNNING, short_argv
from floop.db import CallRow, CommandRow, StepRow
from floop.node_state import node_rounds
from floop.step_rows import format_duration

RUN_TABS = ["log", "files", "state"]
"""The tabs of the run entry (`◆ run`)."""
SEQ_ID_PREFIX = "seq:"
ARTIFACTS_DIR = "artifacts"
STATE_INLINE_WIDTH = 60
STATE_VALUE_LINES = 40
MAX_PATH_LENGTH = 1024


def node_tabs(is_agent: bool, is_gate: bool) -> list[str]:
    """`gate` first for a gate, `trace` first for a node with agent calls."""
    first = (["gate"] if is_gate else []) + (["trace"] if is_agent else [])
    return first + ["commands", "state", "files"]


def executions(node: str, steps: list[StepRow]) -> list[str]:
    """The node's executions in order, as task ids. A run whose rows have no task ids (from before
    they were recorded) gets one `seq:<n>` id per step row of the node."""
    task_ids = node_rounds(steps).get(node)
    if task_ids:
        return task_ids
    return [f"{SEQ_ID_PREFIX}{s.seq}" for s in sorted(steps, key=lambda s: s.seq) if s.node == node]


def commands_for(commands: list[CommandRow], task_id: str, node: str) -> list[CommandRow]:
    """The commands of one execution: by task id, or by node for a `seq:<n>` id."""
    if task_id.startswith(SEQ_ID_PREFIX):
        return [c for c in commands if c.task_id is None and c.node == node]
    return [c for c in commands if c.task_id == task_id]


def command_line(c: CommandRow, now: float) -> str:
    """`$ <short argv>  ✓ 0.4s`; `✗ exit 2` or `✗ timed out` when it failed; `● <elapsed>` while
    it runs."""
    head = f"$ {short_argv(c.argv)}  "
    if c.status == RUNNING or c.ended_at is None:
        return head + f"● {format_duration(now - c.started_at)}"
    took = format_duration(c.ended_at - c.started_at)
    if c.status == "done" and c.exit_code == 0:
        return head + f"✓ {took}"
    reason = f"exit {c.exit_code}" if c.status == "done" else c.status
    return head + f"✗ {reason}  {took}"


def agent_commands(events: list[dict[str, Any]]) -> list[str]:
    """The first line of every Bash command the agent ran, in order."""
    found = []
    for event in events:
        if event.get("type") != "assistant":
            continue
        for block in event.get("message", {}).get("content") or []:
            if block.get("type") != "tool_use" or block.get("name") != "Bash":
                continue
            text = str((block.get("input") or {}).get("command") or "")
            if text:
                found.append(text.splitlines()[0])
    return found


def trace_lines(new_jsonl_lines: Iterable[str]) -> list[str]:
    """The trace of some transcript lines. `format_trace` formats each event on its own, so the
    lines can come in batches as the transcript grows."""
    return format_trace(parse(new_jsonl_lines))


def call_path(run_dir: Path, call: CallRow) -> Path:
    """The transcript of an agent call."""
    return run_dir / CALLS_DIR / f"{call_stem(call.seq, call.node, call.round)}.jsonl"


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _strings(item)


def _run_file(text: str, run_dir: Path) -> Path | None:
    """The file `text` names, if it is a relative path to an existing file in the run folder."""
    if not text or len(text) > MAX_PATH_LENGTH or "\n" in text or "\x00" in text:
        return None
    rel = Path(text)
    if rel.is_absolute():
        return None
    try:
        path = (run_dir / rel).resolve()
        if path.is_relative_to(run_dir.resolve()) and path.is_file():
            return path
    except OSError:
        pass
    return None


def files_written(writes: dict[str, Any], run_dir: Path) -> list[tuple[str, int]]:
    """Every string in what an execution wrote (also inside lists and dicts) that is a relative
    path to an existing file in the run folder, with its size; each file once."""
    found: dict[str, int] = {}
    for text in _strings(writes):
        path = _run_file(text, run_dir)
        if path is not None and text not in found:
            found[text] = path.stat().st_size
    return list(found.items())


def artifact_files(run_dir: Path) -> list[tuple[str, int]]:
    """Every file under the run's `artifacts/` folder (the run entry's files), with its size."""
    root = run_dir / ARTIFACTS_DIR
    if not root.is_dir():
        return []
    return [
        (p.relative_to(run_dir).as_posix(), p.stat().st_size)
        for p in sorted(root.rglob("*"))
        if p.is_file()
    ]


def _value_lines(value: Any) -> list[str]:
    if isinstance(value, str):
        return value.splitlines() or [""]
    return json.dumps(value, indent=2, default=str).splitlines()


def state_lines(writes: dict[str, Any]) -> list[str]:
    """`key   value` for short values; a long or structured value goes on the lines below its key
    as indented JSON (a string as its own lines), at most STATE_VALUE_LINES of them."""
    width = max((len(k) for k in writes), default=0) + 3
    lines = []
    for key, value in writes.items():
        inline = value if isinstance(value, str) else json.dumps(value, default=str)
        short = "\n" not in inline and len(inline) <= STATE_INLINE_WIDTH
        if short and not isinstance(value, dict | list):
            lines.append(f"{key:<{width}}{inline}")
            continue
        lines.append(key)
        body = _value_lines(value)
        lines += [f"  {line}" for line in body[:STATE_VALUE_LINES]]
        if len(body) > STATE_VALUE_LINES:
            lines.append(f"  … {len(body) - STATE_VALUE_LINES} more lines")
    return lines


class Tail:
    """Reads a growing text file a piece at a time: each `read_new` returns the complete lines
    added since the last call and keeps a partial last line for the next. The file may not exist
    yet. `lines` holds the last `max_lines` lines read."""

    def __init__(self, path: Path, max_lines: int) -> None:
        self.path = path
        self.lines: deque[str] = deque(maxlen=max_lines)
        self._offset = 0
        self._partial = b""

    def read_new(self) -> list[str]:
        try:
            with self.path.open("rb") as f:
                f.seek(self._offset)
                data = f.read()
        except FileNotFoundError:
            return []
        self._offset += len(data)
        *complete, self._partial = (self._partial + data).split(b"\n")
        new = [line.decode("utf-8", errors="replace").rstrip("\r") for line in complete]
        self.lines.extend(new)
        return new
