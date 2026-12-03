# ABOUTME: Integration tests for agent calls: real `claude -p` on Haiku through the local executor,
# ABOUTME: called from inside a real LangGraph node, with profiles in a temp flow folder.
import json
import time
from pathlib import Path
from typing import TypedDict

import pytest
from langgraph.config import get_config
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, field_validator

from floop import db
from floop.agents.profile import ProfileError
from floop.agents.runner import AgentError, AgentRunner, Session
from floop.config import load_config
from floop.node_state import task_id_from_namespace

pytestmark = pytest.mark.integration

PROFILE = 'model = "{model}"\nisolation = "local"\n'
PROMPTS = {
    "echo": "Put the word $word in the word field. Do nothing else.",
    "lower": "Put the word $word in the word field.",
    "remember": "Remember this code word: $word. Reply with only: OK",
    "recall": "What code word did I give you earlier? Reply with only that word.",
    "secret": "What is the secret word? Use your skills. Reply with only the word.",
}


class Echo(BaseModel):
    word: str


class Shout(BaseModel):
    word: str

    @field_validator("word")
    @classmethod
    def uppercase(cls, value: str) -> str:
        if not value.isupper():
            raise ValueError("word must be all uppercase")
        return value


class S(TypedDict, total=False):
    done: bool


def write_flow(folder: Path, role: str, extra: str = "", model: str = "haiku") -> None:
    (folder / "agents").mkdir(parents=True, exist_ok=True)
    (folder / "prompts").mkdir(exist_ok=True)
    (folder / "agents" / f"{role}.toml").write_text(PROFILE.format(role=role, model=model) + extra)
    (folder / "prompts" / f"{role}.md").write_text(PROMPTS.get(role, "Reply with only: OK"))


@pytest.fixture
def setup(ff_home, tmp_path):
    # These tests pick models through their profiles (Haiku, or a bad one on purpose).
    config_file = ff_home / "config.toml"
    config_file.write_text(config_file.read_text().replace('model_override = "haiku"\n', ""))
    config = load_config(ff_home)
    run_id = "agent-test-1"
    run_dir = ff_home / "runs" / run_id
    run_dir.mkdir(parents=True)
    conn = db.open_db(ff_home / "factory.db")
    now = time.time()
    db.create_run(
        conn,
        db.RunRow(run_id, "t", tmp_path, "h", "{}", "running", None, None, now, now, None),
    )
    flow = tmp_path / "flow"
    work = tmp_path / "work"
    work.mkdir()
    runner = AgentRunner(config, run_id, run_dir, flow)
    return runner, flow, work, conn, run_id, run_dir


def in_node(fn):
    """Run fn inside a one-node LangGraph graph (node name `ask`) and return its result."""
    box = {}

    def ask(state: S) -> S:
        box["value"] = fn()
        return {"done": True}

    graph = StateGraph(S)
    graph.add_node("ask", ask)
    graph.add_edge(START, "ask")
    graph.add_edge("ask", END)
    graph.compile().invoke({})
    return box["value"]


def events_of(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_schema_call_returns_validated_object(setup):
    runner, flow, work, conn, run_id, run_dir = setup
    write_flow(flow, "echo")
    namespaces = []

    def ask():
        namespaces.append(get_config()["metadata"]["langgraph_checkpoint_ns"])
        return runner.run(
            "echo", "prompts/echo.md", {"word": "kiwi"}, work, Session.new(), Echo, round=1
        )

    result = in_node(ask)
    assert result.output == Echo(word="kiwi")
    assert result.cost_usd > 0
    [call] = db.list_calls(conn, run_id)
    assert (call.node, call.round, call.role, call.status) == ("ask", 1, "echo", "done")
    assert call.session_id == result.session_id
    assert call.task_id == task_id_from_namespace(namespaces[0]) and call.task_id
    assert call.exit_code == 0 and call.pid is not None
    assert call.last_event == "finished" and call.last_event_at >= call.started_at
    assert (call.cwd, call.workspace) == (str(work), str(work))
    assert result.transcript_path == "calls/001-ask-r1.jsonl"
    events = events_of(run_dir / result.transcript_path)
    init = next(e for e in events if e.get("subtype") == "init")
    assert init["session_id"] == result.session_id
    assert init["mcp_servers"] == []
    assert (run_dir / "calls" / "001-ask-r1.stderr").exists()
    prompt = (run_dir / "calls" / "001-ask-r1.prompt.md").read_text()
    assert prompt == "Put the word kiwi in the word field. Do nothing else."
    assert (run_dir / "calls" / "001-ask-r1.config" / "settings.json").exists()


def test_schema_failure_retries_once_in_the_same_session(setup):
    runner, flow, work, conn, run_id, _ = setup
    write_flow(flow, "lower")
    result = in_node(
        lambda: runner.run(
            "lower", "prompts/lower.md", {"word": "kiwi"}, work, Session.new(), Shout
        )
    )
    assert result.output == Shout(word="KIWI")
    first, second = db.list_calls(conn, run_id)
    assert (first.resumed, second.resumed) == (False, True)
    assert second.session_id == first.session_id == result.session_id
    assert first.status == second.status == "done"
    assert result.transcript_path == "calls/002-ask.jsonl"


def test_resumed_session_remembers(setup):
    runner, flow, work, conn, run_id, _ = setup
    write_flow(flow, "remember")
    write_flow(flow, "recall")
    first = in_node(
        lambda: runner.run(
            "remember", "prompts/remember.md", {"word": "zebra"}, work, Session.new()
        )
    )
    second = in_node(
        lambda: runner.run(
            "recall", "prompts/recall.md", {}, work, Session.resume(first.session_id)
        )
    )
    assert "zebra" in second.output.lower()
    assert second.session_id == first.session_id
    assert [c.resumed for c in db.list_calls(conn, run_id)] == [False, True]


def test_skill_dir_is_loaded(setup):
    runner, flow, work, _, _, _ = setup
    write_flow(
        flow, "secret", '[tools]\nallow = ["Skill"]\n[skills]\ndirs = ["skills/secret-word"]\n'
    )
    skill = flow / "skills" / "secret-word"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: secret-word\ndescription: Use when asked for the secret word.\n---\n"
        "The secret word is MARMALADE. Reply with only that word.\n"
    )
    result = in_node(lambda: runner.run("secret", "prompts/secret.md", {}, work, Session.new()))
    assert "MARMALADE" in result.output


def test_refused_profile_creates_no_call(setup):
    runner, flow, work, conn, run_id, run_dir = setup
    write_flow(flow, "echo", '[tools]\ndeny = ["Grep"]\n')
    with pytest.raises(ProfileError, match="Grep"):
        in_node(
            lambda: runner.run("echo", "prompts/echo.md", {"word": "x"}, work, Session.new(), Echo)
        )
    assert db.list_calls(conn, run_id) == []
    assert not (run_dir / "calls").exists()


def test_unknown_isolation_refused(setup):
    runner, flow, work, conn, run_id, _ = setup
    write_flow(flow, "echo")
    text = (flow / "agents" / "echo.toml").read_text().replace('"local"', '"nowhere"')
    (flow / "agents" / "echo.toml").write_text(text)
    with pytest.raises(ProfileError, match="nowhere"):
        in_node(
            lambda: runner.run("echo", "prompts/echo.md", {"word": "x"}, work, Session.new(), Echo)
        )
    assert db.list_calls(conn, run_id) == []


def test_failed_call_marks_row_failed(setup):
    runner, flow, work, conn, run_id, _ = setup
    write_flow(flow, "echo", model="no-such-model")
    with pytest.raises(AgentError):
        in_node(lambda: runner.run("echo", "prompts/echo.md", {"word": "x"}, work, Session.new()))
    [call] = db.list_calls(conn, run_id)
    assert call.status == "failed"
    assert call.exit_code not in (0, None)
    assert "no-such-model" in call.error


def test_call_outside_a_node_refused(setup):
    runner, flow, work, conn, run_id, _ = setup
    write_flow(flow, "echo")
    with pytest.raises(AgentError, match="inside a flow node"):
        runner.run("echo", "prompts/echo.md", {"word": "x"}, work, Session.new())
    assert db.list_calls(conn, run_id) == []


def test_missing_claude_binary_marks_row_failed(setup, monkeypatch):
    runner, flow, work, conn, run_id, _ = setup
    write_flow(flow, "echo")
    monkeypatch.setenv("PATH", str(work))
    with pytest.raises(AgentError, match="claude"):
        in_node(
            lambda: runner.run("echo", "prompts/echo.md", {"word": "x"}, work, Session.new(), Echo)
        )
    [call] = db.list_calls(conn, run_id)
    assert call.status == "failed"


def test_bare_dollar_in_prompt_names_the_prompt_file(setup):
    runner, flow, work, conn, run_id, _ = setup
    write_flow(flow, "echo")
    (flow / "prompts" / "echo.md").write_text("Costs $5. Put $word in the word field.")
    with pytest.raises(ProfileError, match="echo.md"):
        in_node(
            lambda: runner.run("echo", "prompts/echo.md", {"word": "x"}, work, Session.new(), Echo)
        )
    assert db.list_calls(conn, run_id) == []


def test_model_override_replaces_the_profile_model(setup, ff_home, tmp_path):
    _, flow, work, conn, run_id, run_dir = setup
    config_file = ff_home / "config.toml"
    config_file.write_text('model_override = "haiku"\n' + config_file.read_text())
    runner = AgentRunner(load_config(ff_home), run_id, run_dir, flow)
    write_flow(flow, "echo", model="sonnet")
    result = in_node(
        lambda: runner.run("echo", "prompts/echo.md", {"word": "kiwi"}, work, Session.new(), Echo)
    )
    init = next(
        e for e in events_of(run_dir / result.transcript_path) if e.get("subtype") == "init"
    )
    assert "haiku" in init["model"]


def runner_with(setup, ff_home, extra_config: str) -> AgentRunner:
    _, flow, _, _, run_id, run_dir = setup
    config_file = ff_home / "config.toml"
    key = extra_config.split("=")[0].strip()
    kept = [line for line in config_file.read_text().splitlines(True) if not line.startswith(key)]
    config_file.write_text(extra_config + "".join(kept))
    return AgentRunner(load_config(ff_home), run_id, run_dir, flow)


def test_compact_always_compacts_after_the_call(setup):
    runner, flow, work, conn, run_id, run_dir = setup
    write_flow(flow, "remember")
    write_flow(flow, "recall")
    first = in_node(
        lambda: runner.run(
            "remember",
            "prompts/remember.md",
            {"word": "zebra"},
            work,
            Session.new(),
            compact="always",
        )
    )
    call, compaction = db.list_calls(conn, run_id)
    assert (call.kind, compaction.kind) == ("call", "compact")
    assert compaction.session_id == call.session_id == first.session_id
    assert compaction.status == "done" and compaction.context_tokens
    assert (run_dir / "calls" / "002-ask.prompt.md").read_text() == "/compact"
    events = events_of(run_dir / "calls" / "002-ask.jsonl")
    assert any(e.get("subtype") == "compact_boundary" for e in events)
    second = in_node(
        lambda: runner.run(
            "recall", "prompts/recall.md", {}, work, Session.resume(first.session_id)
        )
    )
    assert "zebra" in second.output.lower()


def test_compact_before_gate_only_above_the_threshold(setup, ff_home):
    runner, flow, work, conn, run_id, _ = setup
    write_flow(flow, "remember")
    first = in_node(
        lambda: runner.run(
            "remember", "prompts/remember.md", {"word": "zebra"}, work, Session.new()
        )
    )
    high = runner_with(setup, ff_home, "compact_before_gate_above_tokens = 1000000000\n")
    same = in_node(lambda: high.compact_before_gate("remember", first.session_id, work))
    assert same == first.session_id
    assert [c.kind for c in db.list_calls(conn, run_id)] == ["call"]
    low = runner_with(setup, ff_home, "compact_before_gate_above_tokens = 1\n")
    after = in_node(lambda: low.compact_before_gate("remember", first.session_id, work))
    assert after == first.session_id
    assert [c.kind for c in db.list_calls(conn, run_id)] == ["call", "compact"]


def test_compact_after_stop_compacts_a_session_whose_context_is_large_enough(setup, ff_home):
    """After a sleep: compaction of a stopped call's session, outside any node, on the call's
    node and round, when its context (from the transcript) is at least the gate threshold."""
    runner, flow, work, conn, run_id, _ = setup
    write_flow(flow, "remember")
    in_node(
        lambda: runner.run(
            "remember", "prompts/remember.md", {"word": "zebra"}, work, Session.new(), round=2
        )
    )
    [call] = db.list_calls(conn, run_id)
    high = runner_with(setup, ff_home, "compact_before_gate_above_tokens = 1000000000\n")
    high.compact_after_stop(call)
    assert [c.kind for c in db.list_calls(conn, run_id)] == ["call"]
    low = runner_with(setup, ff_home, "compact_before_gate_above_tokens = 1\n")
    low.compact_after_stop(call)
    _, compaction = db.list_calls(conn, run_id)
    assert (compaction.kind, compaction.status) == ("compact", "done")
    assert (compaction.node, compaction.round, compaction.session_id) == (
        "ask",
        2,
        call.session_id,
    )


def test_each_call_names_its_prompt_and_a_resumed_one_may_use_fewer_inputs(setup):
    runner, flow, work, conn, run_id, run_dir = setup
    write_flow(flow, "remember")
    (flow / "prompts" / "follow.md").write_text(
        "What code word did I give you earlier? Reply with only that word. Round $round."
    )
    first = in_node(
        lambda: runner.run(
            "remember", "prompts/remember.md", {"word": "zebra"}, work, Session.new()
        )
    )
    inputs = {"round": "2"}
    second = in_node(
        lambda: runner.run(
            "remember", "prompts/follow.md", inputs, work, Session.resume(first.session_id)
        )
    )
    assert "zebra" in second.output.lower()
    prompt = (run_dir / "calls" / "002-ask.prompt.md").read_text()
    assert prompt.endswith("Round 2.") and "Remember this" not in prompt


def test_a_missing_prompt_is_refused_at_the_call(setup):
    runner, flow, work, conn, run_id, _ = setup
    write_flow(flow, "remember")
    with pytest.raises(ProfileError, match=r"prompts/nope\.md does not exist"):
        in_node(lambda: runner.run("remember", "prompts/nope.md", {}, work, Session.new()))
    assert db.list_calls(conn, run_id) == []


def test_a_prompt_outside_the_flow_folder_is_refused_at_the_call(setup, tmp_path):
    runner, flow, work, conn, run_id, _ = setup
    write_flow(flow, "remember")
    (tmp_path / "outside.md").write_text("Reply with only: OK")
    with pytest.raises(ProfileError, match="outside the flow folder"):
        in_node(lambda: runner.run("remember", "../outside.md", {}, work, Session.new()))
    assert db.list_calls(conn, run_id) == []


def test_unused_input_is_refused_at_the_call(setup):
    runner, flow, work, conn, run_id, _ = setup
    write_flow(flow, "remember")
    with pytest.raises(ProfileError, match="not used by the prompt: extra"):
        in_node(
            lambda: runner.run(
                "remember", "prompts/remember.md", {"word": "x", "extra": "y"}, work, Session.new()
            )
        )
    assert db.list_calls(conn, run_id) == []


def test_was_compacted_after_a_compact_not_after_a_normal_call(setup):
    runner, flow, work, conn, run_id, run_dir = setup
    write_flow(flow, "remember")
    plain = in_node(
        lambda: runner.run(
            "remember", "prompts/remember.md", {"word": "zebra"}, work, Session.new()
        )
    )
    assert runner.was_compacted(plain.session_id) is False
    compacted = in_node(
        lambda: runner.run(
            "remember",
            "prompts/remember.md",
            {"word": "zebra"},
            work,
            Session.new(),
            compact="always",
        )
    )
    assert runner.was_compacted(compacted.session_id) is True
    # A normal call after the compact clears it.
    (flow / "prompts" / "follow.md").write_text("Reply with only: OK")
    after = in_node(
        lambda: runner.run(
            "remember", "prompts/follow.md", {}, work, Session.resume(compacted.session_id)
        )
    )
    assert runner.was_compacted(after.session_id) is False


def test_was_compacted_after_a_compact_before_a_gate(setup, ff_home):
    runner, flow, work, conn, run_id, run_dir = setup
    write_flow(flow, "remember")
    first = in_node(
        lambda: runner.run(
            "remember", "prompts/remember.md", {"word": "zebra"}, work, Session.new()
        )
    )
    low = runner_with(setup, ff_home, "compact_before_gate_above_tokens = 1\n")
    session_id = in_node(lambda: low.compact_before_gate("remember", first.session_id, work))
    assert low.was_compacted(session_id) is True


def test_was_compacted_is_false_for_an_unknown_session(setup):
    runner, *_ = setup
    assert runner.was_compacted("no-such-session") is False
