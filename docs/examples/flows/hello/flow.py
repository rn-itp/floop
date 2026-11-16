# ABOUTME: The smallest flow: one node that writes one artifact.
# ABOUTME: Shown in the new-flow explainer as the least a flow needs.
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from flow_factory.context import FlowContext


class Args(BaseModel):
    """Say hello."""


def build(ctx: FlowContext) -> StateGraph:
    def hello(state: dict) -> dict:
        return {"page": ctx.write_artifact("hello.txt", "hello\n")}

    graph = StateGraph(dict)
    graph.add_node("hello", hello)
    graph.add_edge(START, "hello")
    graph.add_edge("hello", END)
    return graph
