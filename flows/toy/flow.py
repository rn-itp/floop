# ABOUTME: Toy flow for testing the factory without an LLM: a counting step that loops, writes one
# ABOUTME: artifact per round, and stops at a human gate (approve ends it, reject loops again).
import time
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from floop.context import FlowContext
from floop.gate import gate


class Args(BaseModel):
    """Count up in a loop, then ask a human."""

    rounds: int = Field(2, description="Loop iterations before the gate")
    sleep: float = Field(0.0, description="Seconds each step sleeps (for crash tests)")
    fail_at: int = Field(0, description="Raise in this iteration (0 = never)")


class HumanCheck(BaseModel):
    decision: Literal["approve", "reject"]
    note: str = ""


class State(TypedDict, total=False):
    round: int
    artifacts: list[str]
    decision: str
    note: str


def build(ctx: FlowContext) -> StateGraph:
    args = ctx.args if isinstance(ctx.args, Args) else Args()

    def start(state: State) -> State:
        return {"round": 0, "artifacts": []}

    def step(state: State) -> State:
        current = state["round"] + 1
        time.sleep(args.sleep)
        if current == args.fail_at:
            raise RuntimeError("toy failure")
        rel = ctx.write_artifact(f"count-r{current}.txt", str(current))
        return {"round": current, "artifacts": [*state["artifacts"], rel]}

    def after_step(state: State) -> str:
        return "step" if state["round"] % args.rounds != 0 else "human_check"

    def human_check(state: State) -> State:
        page = ctx.write_artifact(f"page-r{state['round']}.html", "<p>toy</p>")
        answer = gate(
            f"Toy flow at round {state['round']}.",
            {"last": state["artifacts"][-1], "page": page},
            HumanCheck,
        )
        return {"decision": answer.decision, "note": answer.note}

    def after_human(state: State) -> str:
        return "step" if state["decision"] == "reject" else END

    graph = StateGraph(State)
    graph.add_node("start", start)
    graph.add_node("step", step)
    graph.add_node("human_check", human_check)
    graph.add_edge(START, "start")
    graph.add_edge("start", "step")
    graph.add_conditional_edges("step", after_step, ["step", "human_check"])
    graph.add_conditional_edges("human_check", after_human, ["step", END])
    return graph
