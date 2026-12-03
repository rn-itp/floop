# ABOUTME: Toy flow for testing the factory without an LLM: two parallel branches that join, then
# ABOUTME: a Send fan-out of one node into copies, to check per-task state writes and commands.
import operator
from pathlib import Path
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from pydantic import BaseModel, Field

from floop.context import FlowContext


class Args(BaseModel):
    """For testing: parallel branches, a join, then a fan-out of copies (no LLM)."""

    items: int = Field(3, description="Number of parallel copies after the join")
    command: str = Field("", description="A shell command that `left` runs (needs --workspace)")
    right_command: str = Field(
        "", description="A shell command that `right` runs (needs --workspace)"
    )
    workspace: str = Field("", description="The folder `left` runs --command in")


class State(TypedDict, total=False):
    left: str
    right: str
    joined: str
    copies: Annotated[list[int], operator.add]


def build(ctx: FlowContext) -> StateGraph:
    args = ctx.args if isinstance(ctx.args, Args) else Args()

    def start(state: State) -> State:
        return {}

    def left(state: State) -> State:
        if args.command and args.workspace:
            workspace = Path(args.workspace)
            ctx.executor("local", workspace).run(["sh", "-c", args.command], workspace)
        return {"left": "L"}

    def right(state: State) -> State:
        if args.right_command and args.workspace:
            workspace = Path(args.workspace)
            ctx.executor("local", workspace).run(["sh", "-c", args.right_command], workspace)
        return {"right": "R"}

    def join(state: State) -> State:
        return {"joined": state["left"] + state["right"]}

    def fan_out(state: State) -> list[Send]:
        return [Send("copy", {"item": i}) for i in range(1, args.items + 1)]

    def copy(state: dict) -> State:
        return {"copies": [state["item"]]}

    def done(state: State) -> State:
        return {}

    graph = StateGraph(State)
    for name, node in [
        ("start", start),
        ("left", left),
        ("right", right),
        ("join", join),
        ("copy", copy),
        ("done", done),
    ]:
        graph.add_node(name, node)
    graph.add_edge(START, "start")
    graph.add_edge("start", "left")
    graph.add_edge("start", "right")
    graph.add_edge("left", "join")
    graph.add_edge("right", "join")
    graph.add_conditional_edges("join", fan_out, ["copy"])
    graph.add_edge("copy", "done")
    graph.add_edge("done", END)
    return graph
