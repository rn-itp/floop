# ABOUTME: Toy flow with a union gate schema, no LLM: one step, then a human gate. Approve and abort
# ABOUTME: end the run (abort with an optional note); reject (a note and a hint) loops again.
from typing import Annotated, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field, RootModel

from floop.context import FlowContext
from floop.gate import gate


class Args(BaseModel):
    """Ask a human with a union gate: fields per decision."""


class Approve(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve"]


class Reject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["reject"]
    note: str  # required: what to change
    hint: str = "none"


class Abort(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["abort"]
    note: str = ""  # optional: why the run stops


class HumanCheck(RootModel[Annotated[Approve | Reject | Abort, Field(discriminator="decision")]]):
    pass


class State(TypedDict, total=False):
    round: int
    decision: str


def build(ctx: FlowContext) -> StateGraph:
    def step(state: State) -> State:
        current = state.get("round", 0) + 1
        ctx.write_artifact(f"count-r{current}.txt", str(current))
        return {"round": current}

    def human_check(state: State) -> State:
        page = ctx.write_artifact(f"page-r{state['round']}.html", "<p>toy union</p>")
        answer = gate(f"Toy union flow at round {state['round']}.", {"page": page}, HumanCheck)
        found = answer.root
        if isinstance(found, Reject):
            ctx.write_artifact(
                f"reject-r{state['round']}.txt", f"note: {found.note}\nhint: {found.hint}"
            )
        return {"decision": found.decision}

    def after_human(state: State) -> str:
        return "step" if state["decision"] == "reject" else END

    graph = StateGraph(State)
    graph.add_node("step", step)
    graph.add_node("human_check", human_check)
    graph.add_edge(START, "step")
    graph.add_edge("step", "human_check")
    graph.add_conditional_edges("human_check", after_human, ["step", END])
    return graph
