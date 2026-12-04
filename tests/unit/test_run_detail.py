# ABOUTME: Unit tests for the data behind the run screen's node tabs: which tabs, the executions
# ABOUTME: and their commands, command lines, agent commands, state lines and the call path.
from pathlib import Path

import pytest

from floop.db import CallRow, CommandRow, StepRow
from floop.run_detail import (
    RUN_TABS,
    STATE_VALUE_LINES,
    agent_commands,
    call_path,
    command_line,
    commands_for,
    execution_calls,
    execution_state,
    failure_lines,
    node_tabs,
    open_gate,
    panel_title,
    state_lines,
    trace_lines,
    url_spans,
)

pytestmark = pytest.mark.unit


def step(seq, node, task_id=None, status="done"):
    return StepRow("r", seq, node, float(seq), float(seq) + 1, status, task_id)


def command(seq, node, task_id, status="done", exit_code=0, start=10.0, end=10.4, argv=None):
    return CommandRow(
        "r",
        seq,
        node,
        task_id,
        argv or ["git", "status"],
        "/w",
        start,
        end,
        status,
        exit_code,
        f"commands/{seq:03d}-{node}.log",
    )


def test_tabs_of_a_gate_start_with_gate():
    assert node_tabs(is_agent=False, is_gate=True) == ["gate", "commands", "state", "files"]


def test_tabs_of_an_agent_node_start_with_trace():
    assert node_tabs(is_agent=True, is_gate=False) == ["trace", "commands", "state", "files"]


def test_tabs_of_a_plain_node():
    assert node_tabs(is_agent=False, is_gate=False) == ["commands", "state", "files"]


def test_tabs_of_the_run_entry():
    assert RUN_TABS == ["log", "files", "state"]


def test_commands_for_an_execution_match_its_task_id():
    cmds = [command(1, "a", "t1"), command(2, "a", "t3"), command(3, "b", "t2")]
    assert [c.seq for c in commands_for(cmds, "t3", "a")] == [2]


def test_commands_for_a_seq_id_match_the_node():
    cmds = [command(1, "a", None), command(2, "b", None), command(3, "a", None)]
    assert [c.seq for c in commands_for(cmds, "seq:1", "a")] == [1, 3]


def test_command_line_of_a_passed_command():
    assert command_line(command(1, "a", "t"), now=99.0) == "$ git status  ✓ 0.4s"


def test_command_line_of_a_failed_command_shows_the_exit_code():
    c = command(1, "a", "t", exit_code=2, end=12.0)
    assert command_line(c, now=99.0) == "$ git status  ✗ exit 2  2.0s"


def test_command_line_of_a_timed_out_command():
    c = command(1, "a", "t", status="timed out", exit_code=None, end=70.0)
    assert command_line(c, now=99.0) == "$ git status  ✗ timed out  1m00s"


def test_command_line_of_a_running_command_shows_elapsed_time():
    c = command(1, "a", "t", status="running", exit_code=None, end=None)
    assert command_line(c, now=13.5) == "$ git status  ● 3.5s"


def test_command_line_shortens_a_long_argv():
    c = command(1, "a", "t", argv=["echo", "x" * 100])
    assert command_line(c, now=99.0).startswith("$ echo " + "x" * 54 + "…  ✓")


def assistant(*blocks):
    return {"type": "assistant", "message": {"content": list(blocks)}}


def test_agent_commands_are_the_first_lines_of_bash_tool_uses():
    events = [
        {"type": "system", "subtype": "init"},
        assistant({"type": "tool_use", "name": "Bash", "input": {"command": "ls\npwd"}}),
        assistant({"type": "tool_use", "name": "Read", "input": {"file_path": "/a"}}),
        assistant(
            {"type": "text", "text": "hi"},
            {"type": "tool_use", "name": "Bash", "input": {"command": "uv run pytest"}},
        ),
        {"type": "user", "message": {"content": "plain text"}},
    ]
    assert agent_commands(events) == ["ls", "uv run pytest"]


def test_agent_commands_skip_an_empty_command():
    events = [assistant({"type": "tool_use", "name": "Bash", "input": {"command": ""}})]
    assert agent_commands(events) == []


def test_trace_lines_format_lines_read_in_batches():
    first = ['{"type": "system", "subtype": "init", "model": "m", "session_id": "s"}']
    second = ["", '{"type": "assistant", "message": {"content": [{"type": "text", "text": "ok"}]}}']
    both = trace_lines(first) + trace_lines(second)
    assert both == ["[init] model m, session s", "assistant: ok"]


def test_state_lines_put_short_values_inline_and_align_keys():
    assert state_lines({"n": 3, "status": "approved", "ok": True}) == [
        "n        3",
        "status   approved",
        "ok       true",
    ]


def test_state_lines_show_structured_values_as_indented_json():
    assert state_lines({"ledger": {"open": [1]}, "n": 1}) == [
        "ledger",
        "  {",
        '    "open": [',
        "      1",
        "    ]",
        "  }",
        "n        1",
    ]


def test_state_lines_show_a_multiline_string_line_by_line():
    assert state_lines({"text": "one\ntwo"}) == ["text", "  one", "  two"]


def test_state_lines_put_a_long_string_on_its_own_lines():
    assert state_lines({"t": "y" * 100}) == ["t", "  " + "y" * 100]


def test_state_lines_cap_a_long_value():
    lines = state_lines({"log": "\n".join(str(i) for i in range(100))})
    assert len(lines) == 1 + STATE_VALUE_LINES + 1
    assert lines[-2] == f"  {STATE_VALUE_LINES - 1}"
    assert lines[-1] == f"  … {100 - STATE_VALUE_LINES} more lines"


def test_state_lines_of_nothing():
    assert state_lines({}) == []


def test_call_path_is_the_transcript_under_calls():
    call = CallRow(
        "r",
        7,
        "review",
        2,
        "reviewer",
        "s",
        False,
        None,
        0.0,
        None,
        "running",
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        "call",
        None,
    )
    assert call_path(Path("/runs/r"), call) == Path("/runs/r/calls/007-review-r2.jsonl")


def call(seq, node, task_id, status="done"):
    fields = ["r", seq, node, 1, "role", "s", False, None, 0.0, None, status]
    fields += [None] * 7 + ["call", None]
    return CallRow(*fields, task_id=task_id)


def test_open_gate_is_the_last_waiting_execution_while_the_run_waits():
    steps = [step(1, "g", "t1", "waiting"), step(2, "g", "t1"), step(3, "g", "t2", "waiting")]
    assert open_gate(steps, "waiting") == "t2"
    assert open_gate(steps, "done") is None
    assert open_gate([step(1, "g", None, "waiting")], "waiting") == "seq:1"
    assert open_gate([step(1, "a", "t1")], "waiting") is None


def test_failure_lines_show_the_error_on_the_failed_execution_only():
    steps = [step(1, "a", "t1"), step(2, "a", "t2", "failed")]
    lines = failure_lines(steps, "failed", "boom", "t2")
    assert lines[0] == "error: boom"
    assert "r resumes it" in lines[2]
    assert failure_lines(steps, "failed", "boom", "t1") == []
    assert failure_lines(steps, "done", "boom", "t2") == []
    assert failure_lines(steps, "failed", "boom", None) == []


def test_failure_lines_of_a_killed_step_without_an_error():
    steps = [step(4, "a", None, "killed")]
    assert failure_lines(steps, "dead", None, "seq:4")[0] == "✗ killed"


def test_execution_calls_match_the_task_id_or_the_node_for_a_seq_id():
    calls = [call(1, "a", "t1"), call(2, "a", "t2"), call(3, "b", "t3")]
    assert [c.seq for c in execution_calls(calls, "a", "t2")] == [2]
    assert [c.seq for c in execution_calls(calls, "a", "seq:5")] == [1, 2]


def test_execution_state_of_a_finished_execution():
    steps = [step(1, "a", "t1"), step(2, "a", "t2", "failed")]
    assert execution_state("a", steps, "t1", 1, "failed", now=50.0) == "✓ done 1.0s"
    assert execution_state("a", steps, "t2", 2, "failed", now=50.0) == "✗ failed 1.0s"


def test_execution_state_of_a_running_and_a_waiting_execution():
    running = [StepRow("r", 1, "a", 10.0, None, "running", "t1")]
    assert execution_state("a", running, "t1", 1, "running", now=13.0) == "● 3.0s"
    waiting = [step(1, "g", "t1", "waiting")]
    assert execution_state("g", waiting, "t1", 1, "waiting", now=12.0) == (
        "● waiting for an answer, 10.0s"
    )


def test_panel_title_names_the_round_when_there_are_several():
    assert panel_title("step", 1, 2) == "step - Round 1 of 2"


def test_panel_title_is_the_node_alone_with_one_round_or_none():
    assert panel_title("step", 1, 1) == "step"
    assert panel_title("step", 0, 0) == "step"


def urls_in(line):
    return [line[a:b] for a, b in url_spans(line)]


def test_url_spans_finds_http_and_https_urls_and_none_in_plain_text():
    line = "see http://a.example/x and https://b.example/y?q=1 now"
    assert urls_in(line) == ["http://a.example/x", "https://b.example/y?q=1"]
    assert url_spans("no link here, just text") == []


@pytest.mark.parametrize("tail", [".", ",", ";", ")", ".)", "),"])
def test_url_spans_leaves_trailing_punctuation_outside(tail):
    assert urls_in(f"go to https://x.example/p{tail}") == ["https://x.example/p"]


def test_url_spans_finds_a_url_in_json_without_the_quotes():
    assert urls_in('  "pr_urls": ["https://github.com/o/r/pull/1"],') == [
        "https://github.com/o/r/pull/1"
    ]


@pytest.mark.parametrize("line", ["https://", "http://.", "see https://).", "x http:// y"])
def test_url_spans_ignores_a_bare_scheme(line):
    assert url_spans(line) == []


def test_url_spans_keeps_balanced_parentheses():
    assert urls_in("see https://en.wikipedia.org/wiki/Foo_(bar).") == [
        "https://en.wikipedia.org/wiki/Foo_(bar)"
    ]
    assert urls_in("(see https://x.example/a)") == ["https://x.example/a"]
