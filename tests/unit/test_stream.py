# ABOUTME: Unit tests for parsing Claude Code stream-json: call summaries, the checks that make a
# ABOUTME: call fail (no result, is_error, wrong session id) and the human-readable trace.
import json

import pytest

from flow_factory.agents.stream import (
    AgentError,
    activity_label,
    check_result,
    context_tokens,
    format_trace,
    parse,
    summarize,
)

pytestmark = pytest.mark.unit

SID = "219fda97-dd93-4775-96fa-a757bb99f69d"


def init(sid=SID):
    return {"type": "system", "subtype": "init", "session_id": sid, "model": "claude-haiku-5-5"}


def assistant(*content, usage=None):
    message = {"content": list(content), "usage": usage or {}}
    return {"type": "assistant", "session_id": SID, "message": message}


def tool_result(text):
    content = [{"type": "tool_result", "tool_use_id": "t1", "content": text}]
    return {"type": "user", "session_id": SID, "message": {"content": content}}


def result(**overrides):
    event = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "session_id": SID,
        "result": "done",
        "num_turns": 2,
        "total_cost_usd": 0.0067,
        "permission_denials": [],
        "structured_output": None,
    }
    return {**event, **overrides}


def test_parse_keeps_non_json_lines_as_raw():
    events = parse(['{"type": "system"}\n', "not json\n", "\n"])
    assert events == [{"type": "system"}, {"type": "raw", "text": "not json"}]


def test_summarize_takes_first_session_result_and_last_usage():
    events = [
        init(),
        assistant({"type": "text", "text": "a"}, usage={"input_tokens": 1}),
        assistant({"type": "text", "text": "b"}, usage={"input_tokens": 9}),
        result(session_id="other"),
    ]
    summary = summarize(events)
    assert summary.first_session_id == SID
    assert summary.result["session_id"] == "other"
    assert summary.last_assistant_usage == {"input_tokens": 9}


def test_check_result_returns_result_session_id():
    assert check_result(summarize([init(), result()]), SID, new=True) == SID


def test_check_result_without_result_event_fails():
    with pytest.raises(AgentError, match="no result"):
        check_result(summarize([init()]), SID, new=True)


def test_check_result_is_error_fails():
    summary = summarize([init(), result(is_error=True, subtype="error_max_turns")])
    with pytest.raises(AgentError, match="error_max_turns"):
        check_result(summary, SID, new=True)


def test_check_result_new_session_with_other_id_fails():
    with pytest.raises(AgentError, match="session"):
        check_result(summarize([init("x"), result()]), SID, new=True)


def test_check_result_resumed_session_reports_result_id():
    summary = summarize([init(SID), result(session_id="new-id")])
    assert check_result(summary, SID, new=False) == "new-id"


def test_format_trace():
    events = [
        init(),
        {"type": "rate_limit_event"},
        assistant({"type": "thinking", "thinking": "hmm"}, {"type": "text", "text": "Looking."}),
        assistant(
            {"type": "tool_use", "name": "Bash", "input": {"command": "git log -1"}, "id": "t1"}
        ),
        tool_result("abc123 first\nsecond line"),
        result(structured_output={"word": "kiwi"}, permission_denials=[{"tool_name": "Write"}]),
    ]
    assert format_trace(events) == [
        "[init] model claude-haiku-5-5, session " + SID,
        "assistant: Looking.",
        'tool: Bash {"command": "git log -1"}',
        "  -> abc123 first",
        "[result] success, 2 turns, $0.0067, denied: Write",
        'output: {"word": "kiwi"}',
    ]


def test_format_trace_text_result_and_long_input_truncated():
    long_input = {"x": "y" * 500}
    events = [
        assistant({"type": "tool_use", "name": "Write", "input": long_input, "id": "t"}),
        tool_result([{"type": "text", "text": "ok"}]),
        result(),
    ]
    lines = format_trace(events)
    assert lines[0].startswith("tool: Write ") and lines[0].endswith("...")
    assert len(lines[0]) <= 220
    assert lines[1] == "  -> ok"
    assert lines[-1] == "output: done"


def test_format_trace_raw_lines_shown():
    assert format_trace([{"type": "raw", "text": "boom"}]) == ["raw: boom"]


def test_parse_round_trips_a_real_line():
    line = json.dumps(result()) + "\n"
    assert parse([line]) == [result()]


def test_format_trace_tolerates_missing_fields():
    events = [
        {"type": "assistant"},
        {"type": "user"},
        {"type": "result", "subtype": "error_during_execution", "total_cost_usd": None},
    ]
    assert format_trace(events) == ["[result] error_during_execution, None turns, $?", "output: "]


@pytest.mark.parametrize(
    ("event", "label"),
    [
        (init(), "started"),
        (assistant({"type": "thinking", "thinking": "x"}), "thinking"),
        (assistant({"type": "text", "text": "Looking."}), "writing"),
        (
            assistant({"type": "tool_use", "name": "Bash", "input": {"command": "mvn -q test\nx"}}),
            "Bash: mvn -q test",
        ),
        (
            assistant(
                {"type": "tool_use", "name": "Edit", "input": {"file_path": "/a/b/Foo.java"}}
            ),
            "Edit: Foo.java",
        ),
        (
            assistant({"type": "tool_use", "name": "StructuredOutput", "input": {}}),
            "StructuredOutput",
        ),
        (result(), "finished"),
        (tool_result("ok"), None),
        ({"type": "rate_limit_event"}, None),
        ({"type": "raw", "text": "x"}, None),
    ],
)
def test_activity_label(event, label):
    assert activity_label(event) == label


def test_activity_label_is_clipped():
    long = assistant({"type": "tool_use", "name": "Bash", "input": {"command": "x" * 300}})
    assert len(activity_label(long)) <= 80


def test_context_tokens_from_the_last_assistant_event():
    usage = {"input_tokens": 3, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 20}
    events = [
        assistant({"type": "text", "text": "a"}, usage={"input_tokens": 1}),
        assistant({"type": "text", "text": "b"}, usage=usage),
        result(),
    ]
    assert context_tokens(summarize(events)) == 123


def test_context_tokens_unknown_without_assistant_events():
    assert context_tokens(summarize([init(), result()])) is None
