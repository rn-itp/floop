# ABOUTME: Parses Claude Code stream-json output: a call summary (session ids, result event, last
# ABOUTME: usage), the checks that make a call fail, and a short human-readable trace.
import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TRACE_WIDTH = 200


class AgentError(Exception):
    """An agent call failed: the CLI errored, gave no result, or its output was unusable."""


@dataclass
class CallSummary:
    first_session_id: str | None
    result: dict[str, Any] | None
    last_assistant_usage: dict[str, Any] | None
    compacted: tuple[int, int] | None = None
    """(pre_tokens, post_tokens) when the call compacted the session."""


def parse(lines: Iterable[str]) -> list[dict[str, Any]]:
    """One event per non-empty line; a line that is not JSON becomes a `raw` event."""
    events = []
    for line in lines:
        text = line.strip()
        if not text:
            continue
        try:
            events.append(json.loads(text))
        except json.JSONDecodeError:
            events.append({"type": "raw", "text": text})
    return events


def summarize(events: list[dict[str, Any]]) -> CallSummary:
    first = next((e["session_id"] for e in events if "session_id" in e), None)
    result = next((e for e in reversed(events) if e.get("type") == "result"), None)
    usage = next(
        (
            e["message"].get("usage")
            for e in reversed(events)
            if e.get("type") == "assistant" and "message" in e
        ),
        None,
    )
    boundary = next((e for e in reversed(events) if e.get("subtype") == "compact_boundary"), None)
    compacted = None
    if boundary is not None:
        meta = boundary.get("compact_metadata", {})
        compacted = (meta.get("pre_tokens"), meta.get("post_tokens"))
    return CallSummary(
        first_session_id=first, result=result, last_assistant_usage=usage, compacted=compacted
    )


def context_tokens(summary: CallSummary) -> int | None:
    """The session's context size after the call: the last assistant event's input tokens
    (result.usage adds up all turns and only fits cost, spike 5)."""
    if summary.compacted is not None:
        return summary.compacted[1]
    usage = summary.last_assistant_usage
    if not usage:
        return None
    return (
        usage.get("input_tokens", 0)
        + usage.get("cache_read_input_tokens", 0)
        + usage.get("cache_creation_input_tokens", 0)
    )


def check_result(summary: CallSummary, expected_session_id: str, new: bool) -> str:
    """Raise AgentError if the call failed; return the session id the result reports."""
    result = summary.result
    if result is None:
        raise AgentError("claude gave no result event")
    if result.get("is_error"):
        detail = result.get("result") or ""
        raise AgentError(f"claude reported an error ({result.get('subtype')}): {detail}".strip())
    if new and summary.first_session_id != expected_session_id:
        raise AgentError(
            f"claude used session {summary.first_session_id}, not the requested "
            f"{expected_session_id}"
        )
    return result["session_id"]


def format_trace(events: list[dict[str, Any]]) -> list[str]:
    lines = []
    for event in events:
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            lines.append(f"[init] model {event.get('model')}, session {event.get('session_id')}")
        elif kind == "system" and event.get("subtype") == "compact_boundary":
            meta = event.get("compact_metadata", {})
            lines.append(f"[compact] {meta.get('pre_tokens')} -> {meta.get('post_tokens')} tokens")
        elif kind == "assistant":
            lines += _assistant_lines(event.get("message", {}).get("content", []))
        elif kind == "user":
            lines += _tool_result_lines(event.get("message", {}).get("content", []))
        elif kind == "result":
            lines += _result_lines(event)
        elif kind == "raw":
            lines.append(f"raw: {event['text']}")
    return lines


ACTIVITY_WIDTH = 80


def activity_label(event: dict[str, Any]) -> str | None:
    """A short label for what the agent is doing at this event; None if it says nothing new."""
    kind = event.get("type")
    if kind == "system" and event.get("subtype") == "init":
        return "started"
    if kind == "result":
        return "finished"
    if kind != "assistant":
        return None
    content = event.get("message", {}).get("content") or []
    if not content:
        return None
    block = content[-1]
    if block.get("type") == "thinking":
        return "thinking"
    if block.get("type") == "text":
        return "writing"
    if block.get("type") != "tool_use":
        return None
    tool_input = block.get("input") or {}
    if "command" in tool_input:
        detail = str(tool_input["command"]).splitlines()[0] if tool_input["command"] else ""
    elif "file_path" in tool_input:
        detail = Path(str(tool_input["file_path"])).name
    else:
        detail = ""
    label = f"{block.get('name')}: {detail}" if detail else str(block.get("name"))
    return label if len(label) <= ACTIVITY_WIDTH else label[: ACTIVITY_WIDTH - 3] + "..."


def _assistant_lines(content: list[dict[str, Any]]) -> list[str]:
    lines = []
    for block in content:
        if block.get("type") == "text" and block.get("text"):
            lines.append(f"assistant: {block['text']}")
        elif block.get("type") == "tool_use":
            lines.append(_clip(f"tool: {block['name']} {json.dumps(block.get('input', {}))}"))
    return lines


def _tool_result_lines(content: Any) -> list[str]:
    if not isinstance(content, list):
        return []
    lines = []
    for block in content:
        if not isinstance(block, dict) or block.get("type") != "tool_result":
            continue
        body = block.get("content", "")
        if isinstance(body, list):
            body = " ".join(b.get("text", "") for b in body if isinstance(b, dict))
        first = str(body).splitlines()[0] if str(body) else ""
        lines.append(_clip(f"  -> {first}"))
    return lines


def _result_lines(event: dict[str, Any]) -> list[str]:
    denied = [d.get("tool_name", "?") for d in event.get("permission_denials") or []]
    cost = event.get("total_cost_usd")
    head = (
        f"[result] {event.get('subtype')}, {event.get('num_turns')} turns, "
        f"${'?' if cost is None else f'{cost:.4f}'}"
    )
    if denied:
        head += f", denied: {', '.join(denied)}"
    output = event.get("structured_output")
    body = json.dumps(output) if output is not None else event.get("result") or ""
    return [head, f"output: {body}"]


def _clip(text: str) -> str:
    return text if len(text) <= TRACE_WIDTH else text[: TRACE_WIDTH - 3] + "..."
