# ABOUTME: Spike helper: a small LangGraph flow shaped like implement-review (a loop and a gate),
# ABOUTME: shared by spikes 15-17. Nodes append to a log file so reruns are visible from outside.
import os
import time
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

LOG = Path(os.environ.get("SPIKE_LOG", "spike-lg.log"))


class State(TypedDict, total=False):
    round: int
    verdict: str
    answer: dict


def log(msg: str) -> None:
    with LOG.open("a") as f:
        f.write(f"{os.getpid()} {msg}\n")


def setup(state: State) -> State:
    log("setup")
    return {"round": 0}


def implement(state: State) -> State:
    r = state["round"] + 1
    log(f"implement start r{r}")
    slow = float(os.environ.get("SLOW_IMPLEMENT", "0"))
    if slow and r == 2:
        time.sleep(slow)  # spike 16 kills the process here
    log(f"implement end r{r}")
    return {"round": r}


def review(state: State) -> State:
    v = "approve" if state["round"] >= 3 else "revise"
    log(f"review r{state['round']} -> {v}")
    return {"verdict": v}


def route(state: State) -> str:
    return "human_check" if state["verdict"] == "approve" else "implement"


def human_check(state: State) -> State:
    log("human_check before interrupt")
    ans = interrupt({"message": "Review ready", "artifacts": {"review": "artifacts/review-r3.md"}})
    log(f"human_check resumed with {ans}")
    return {"answer": ans}


def after_human(state: State) -> str:
    return "implement" if state["answer"].get("decision") == "reject" else END


def build() -> StateGraph:
    g = StateGraph(State)
    g.add_node("setup", setup)
    g.add_node("implement", implement)
    g.add_node("review", review)
    g.add_node("human_check", human_check)
    g.add_edge(START, "setup")
    g.add_edge("setup", "implement")
    g.add_edge("implement", "review")
    g.add_conditional_edges("review", route, ["implement", "human_check"])
    g.add_conditional_edges("human_check", after_human, ["implement", END])
    return g
