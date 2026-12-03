# ABOUTME: Toy flow with one agent call, for testing the factory against a real agent: a role
# ABOUTME: `echo` (Haiku, no tools) returns the given word as structured output.
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from floop.agents.runner import Session
from floop.context import FlowContext


class Args(BaseModel):
    """Ask an agent to echo a word back as structured output."""

    cwd: Path = Field(description="Folder the agent runs in")
    word: str = Field("kiwi", description="The word to echo")


class Echo(BaseModel):
    word: str


class State(TypedDict, total=False):
    word: str
    session_id: str
    transcript: str


def build(ctx: FlowContext) -> StateGraph:
    def ask(state: State) -> State:
        result = ctx.agent.run(
            "echo",
            "prompts/echo.md",
            {"word": ctx.args.word},
            ctx.args.cwd,
            Session.new(),
            Echo,
            round=1,
        )
        return {
            "word": result.output.word,
            "session_id": result.session_id,
            "transcript": result.transcript_path,
        }

    graph = StateGraph(State)
    graph.add_node("ask", ask)
    graph.add_edge(START, "ask")
    graph.add_edge("ask", END)
    return graph
