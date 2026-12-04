# ABOUTME: The data behind the run screen's details: a node's tabs, title, execution state,
# ABOUTME: error, calls, commands, state and files, and incremental readers for logs and traces.
import json
import re
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from floop.agents.runner import CALLS_DIR, call_stem
from floop.agents.stream import format_trace, parse
from floop.command_log import RUNNING, short_argv
from floop.db import CallRow, CommandRow, StepRow
from floop.run_graph import round_marks
from floop.step_rows import SEQ_ID_PREFIX, execution_id, executions, format_duration

RUN_TABS = ["log", "files", "state"]
"""The tabs of the run entry (`◆ run`)."""
ARTIFACTS_DIR = "artifacts"
STATE_INLINE_WIDTH = 60
STATE_VALUE_LINES = 40
MAX_PATH_LENGTH = 1024


def node_tabs(is_agent: bool, is_gate: bool) -> list[str]:
    """`gate` first for a gate, `trace` first for a node with agent calls."""
    first = (["gate"] if is_gate else []) + (["trace"] if is_agent else [])
    return first + ["commands", "state", "files"]


def commands_for(commands: list[CommandRow], task_id: str, node: str) -> list[CommandRow]:
    """The commands of one execution: by task id, or by node for a `seq:<n>` id."""
    if task_id.startswith(SEQ_ID_PREFIX):
        return [c for c in commands if c.task_id is None and c.node == node]
    return [c for c in commands if c.task_id == task_id]


def execution_calls(calls: list[CallRow], node: str, execution: str) -> list[CallRow]:
    """The agent calls of one execution: by task id, or every call of the node for a `seq:<n>`
    id."""
    if execution.startswith(SEQ_ID_PREFIX):
        return [c for c in calls if c.node == node]
    return [c for c in calls if c.task_id == execution]


def open_gate(steps: list[StepRow], run_status: str) -> str | None:
    """The execution waiting for an answer (the last `waiting` row's) while the run waits."""
    waiting = [s for s in steps if s.status == "waiting"]
    if run_status != "waiting" or not waiting:
        return None
    return execution_id(waiting[-1])


def failure_lines(
    steps: list[StepRow], run_status: str, error: str | None, execution: str | None
) -> list[str]:
    """The run's error, shown on the execution that failed (the last failed or killed row's)."""
    if run_status not in ("failed", "dead") or execution is None:
        return []
    failed = [s for s in steps if s.status in ("failed", "killed")]
    if not failed or execution_id(failed[-1]) != execution:
        return []
    lines = [f"error: {error}"] if error else [f"✗ {failed[-1].status}"]
    return [*lines, "", "The run stopped here. r resumes it from the last checkpoint.", ""]


def execution_state(
    node: str, steps: list[StepRow], execution: str, number: int, run_status: str, now: float
) -> str:
    """`✓ done 4.2s` for round `number`; an open execution shows how long it has run, the open
    gate how long it has waited."""
    rows = executions(node, steps)[execution]
    last = rows[-1]
    if last.status == "waiting" and last is steps[-1] and run_status == "waiting":
        since = last.ended_at or last.started_at
        state = f"● waiting for an answer, {format_duration(now - since)}"
    elif last.ended_at is None:
        state = f"● {format_duration(now - last.started_at)}"
    else:
        mark = round_marks(node, steps)[number - 1]
        state = f"{mark} {last.status} {format_duration(last.ended_at - rows[0].started_at)}"
    return state


def panel_title(node: str, number: int, total: int) -> str:
    """`step - Round 1 of 2`; the node alone when it has run once or not at all."""
    return f"{node} - Round {number} of {total}" if total > 1 else node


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


def agent_commands_in(transcript: Path) -> list[str]:
    """The agent's Bash commands in a call's transcript (`agent_commands`); none when the file is
    missing. Bytes that are not UTF-8 (a line cut while it is written) are replaced."""
    try:
        with transcript.open(encoding="utf-8", errors="replace") as f:
            return agent_commands(parse(f))
    except FileNotFoundError:
        return []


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


_URL = re.compile(r"https?://[^\s\"'<>]+")
_URL_END = ".,;:!?)]}"


def url_spans(line: str) -> list[tuple[int, int]]:
    """The `(start, end)` of each http(s) URL in `line`, without trailing punctuation. A closing
    `)` stays when the URL has an opening `(` for it."""
    spans = []
    for m in _URL.finditer(line):
        start, end = m.start(), m.end()
        while end > start and line[end - 1] in _URL_END:
            if line[end - 1] == ")" and line[start:end].count("(") >= line[start:end].count(")"):
                break
            end -= 1
        if end > start + line[start:end].index("://") + len("://"):
            spans.append((start, end))
    return spans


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


@dataclass
class Part:
    """Fixed lines, then the last lines of a growing file: a log, or a trace whose new lines are
    formatted as trace lines. It keeps at most the tail's `max_lines` of them."""

    fixed: list[str]
    tail: Tail | None = None
    is_trace: bool = False
    formatted: deque[str] = field(init=False)

    def __post_init__(self) -> None:
        self.formatted = deque(maxlen=self.tail.lines.maxlen if self.tail else 0)

    def read(self) -> bool:
        """Read what the file has new; True when there was any."""
        if self.tail is None:
            return False
        new = self.tail.read_new()
        if new and self.is_trace:
            self.formatted.extend(trace_lines(new))
        return bool(new)

    def lines(self) -> list[str]:
        if self.tail is None:
            return self.fixed
        return self.fixed + list(self.formatted if self.is_trace else self.tail.lines)


@dataclass
class Source:
    """The lines of one tab of one execution, part after part."""

    parts: list[Part] = field(default_factory=list)

    @classmethod
    def of(cls, lines: list[str]) -> "Source":
        return cls([Part(lines)])

    def read(self) -> bool:
        """Read every part; True when one of them grew."""
        return any([part.read() for part in self.parts])

    def lines(self) -> list[str]:
        return [line for part in self.parts for line in part.lines()]
