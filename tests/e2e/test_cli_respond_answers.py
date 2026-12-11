# ABOUTME: E2E tests for how `floop respond` asks for and stores a gate answer, on a flow whose
# ABOUTME: gate has optional, default_factory and Path fields: prompt labels and the stored value.
import sqlite3
import textwrap

import pytest
from langgraph.checkpoint.sqlite import SqliteSaver

pytestmark = pytest.mark.e2e

FLOW = '''
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from floop.gate import gate


class Args(BaseModel):
    """Ask one question."""


class Answer(BaseModel):
    where: Path
    note: str | None = None
    tag: str = Field(default_factory=lambda: "made")


class State(TypedDict, total=False):
    where: str


def build(ctx):
    def ask(state):
        answer = gate("where?", {}, Answer)
        return {"where": str(answer.where)}

    graph = StateGraph(State)
    graph.add_node("ask", ask)
    graph.add_edge(START, "ask")
    graph.add_edge("ask", END)
    return graph
'''


@pytest.fixture
def asking(ff, ff_home, tmp_path):
    """Starts a run of the `ask` flow, waiting at its gate; returns its id."""
    flows = tmp_path / "answer-flows"
    (flows / "ask").mkdir(parents=True)
    (flows / "ask" / "flow.py").write_text(textwrap.dedent(FLOW))
    config = ff_home / "config.toml"
    config.write_text(config.read_text().replace("flow_paths = [", f'flow_paths = ["{flows}", '))
    return ff("run", "ask").stdout.splitlines()[0].split()[1]


def resume_values(ff_home, run_id):
    conn = sqlite3.connect(ff_home / "factory.db")
    try:
        saver = SqliteSaver(conn)
        return [
            value
            for found in saver.list({"configurable": {"thread_id": run_id}})
            for _, channel, value in found.pending_writes or []
            if channel == "__resume__"
        ]
    finally:
        conn.close()


def test_prompt_labels_show_choices_only_for_literals_and_the_real_defaults(ff, asking):
    result = ff("respond", asking, input="/x\nhello\n\n")
    assert "where (required): " in result.stdout
    assert "note: " in result.stdout
    assert "tag [made]: " in result.stdout
    assert "NoneType" not in result.stdout
    assert "PydanticUndefined" not in result.stdout


def test_foreground_respond_stores_the_answer_as_json(ff, ff_home, asking):
    ff("respond", asking, "--set", "where=/x")
    assert {"where": "/x", "note": None, "tag": "made"} in resume_values(ff_home, asking)
