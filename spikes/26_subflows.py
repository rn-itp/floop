# ABOUTME: Spike 26: a child LangGraph graph invoked inside parent nodes (two uses in parallel, and a
# ABOUTME: Send fan-out), both stopping at interrupts; resume one by interrupt id; names and state.
import sqlite3
import sys
import tempfile
from operator import add
from pathlib import Path
from typing import Annotated, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.config import get_config
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send, interrupt

RUNS: list[str] = []  # every child node execution, to see what reruns on resume


class Child(TypedDict, total=False):
    name: str
    count: int
    answer: str


def child_graph():
    def work(state: Child) -> Child:
        meta = get_config()["metadata"]
        RUNS.append(f"work {state['name']} ns={meta.get('langgraph_checkpoint_ns')}")
        return {"count": state.get("count", 0) + 1}

    def ask(state: Child) -> Child:
        RUNS.append(f"ask {state['name']}")
        answer = interrupt({"message": f"gate of {state['name']}"})
        return {"answer": answer}

    def after(state: Child) -> Child:
        RUNS.append(f"after {state['name']} answer={state['answer']}")
        return {}

    g = StateGraph(Child)
    g.add_node("work", work)
    g.add_node("ask", ask)
    g.add_node("after", after)
    g.add_edge(START, "work")
    g.add_edge("work", "ask")
    g.add_edge("ask", "after")
    g.add_edge("after", END)
    return g.compile()  # no checkpointer: inherits the parent's when invoked inside a node


class Parent(TypedDict, total=False):
    results: Annotated[list[str], add]
    items: list[str]


def parent_graph(saver, fan_out: bool):
    child = child_graph()

    def use(name: str):
        def node(state: Parent) -> Parent:
            out = child.invoke({"name": name})
            return {"results": [f"{name}: count={out['count']} answer={out['answer']}"]}

        return node

    def item_node(item: dict) -> Parent:
        out = child.invoke({"name": item["name"]})
        return {"results": [f"{item['name']}: count={out['count']} answer={out['answer']}"]}

    g = StateGraph(Parent)
    if fan_out:
        g.add_node("start", lambda s: {})
        g.add_node("repo", item_node)
        g.add_edge(START, "start")
        g.add_conditional_edges(
            "start", lambda s: [Send("repo", {"name": n}) for n in s["items"]], ["repo"]
        )
        g.add_edge("repo", END)
    else:
        g.add_node("commons", use("commons"))
        g.add_node("admin", use("admin"))
        g.add_edge(START, "commons")
        g.add_edge(START, "admin")
        g.add_edge("commons", END)
        g.add_edge("admin", END)
    return g.compile(checkpointer=saver)


def show(graph, config, label):
    snap = graph.get_state(config, subgraphs=True)
    ints = [(i.id[:8], i.value) for t in snap.tasks for i in t.interrupts]
    print(f"  [{label}] next={snap.next} interrupts={ints}")
    for t in snap.tasks:
        if t.state is not None:
            print(f"    task {t.name} child state={dict(t.state.values)} child next={t.state.next}")
    return snap


def drive(graph, inp, config):
    for ns, ev in graph.stream(inp, config, stream_mode="tasks", subgraphs=True):
        if "input" in ev:
            print(f"  start ns={ns!r} name={ev['name']}")
        else:
            print(f"  end   ns={ns!r} name={ev['name']} interrupts={len(ev['interrupts'])}")


def scenario(fan_out: bool) -> None:
    print(f"\n===== {'Send fan-out' if fan_out else 'two named uses in parallel'}")
    db = Path(tempfile.mkdtemp()) / "cp.db"
    saver = SqliteSaver(sqlite3.connect(db, check_same_thread=False))
    graph = parent_graph(saver, fan_out)
    config = {"configurable": {"thread_id": "t1"}}
    RUNS.clear()
    drive(graph, {"items": ["c", "a"]} if fan_out else {}, config)
    snap = show(graph, config, "after first stream")
    print("  runs:", RUNS)

    first = snap.tasks[0].interrupts[0]
    print(f"\n  resume only {first.value} by id")
    RUNS.clear()
    drive(graph, Command(resume={first.id: "yes-1"}), config)
    snap = show(graph, config, "after first answer")
    print("  runs:", RUNS)

    rest = [i for t in snap.tasks for i in t.interrupts]
    print(f"\n  resume the other: {[i.value for i in rest]}")
    RUNS.clear()
    drive(graph, Command(resume={i.id: "yes-2" for i in rest}), config)
    snap = show(graph, config, "end")
    print("  runs:", RUNS)
    print("  results:", snap.values.get("results"))

    print("\n  checkpoint namespaces stored:")
    rows = sqlite3.connect(db).execute(
        "select distinct checkpoint_ns from checkpoints order by 1"
    ).fetchall()
    for (ns,) in rows:
        print(f"    {ns!r}")


if __name__ == "__main__":
    import langgraph

    print("langgraph", getattr(langgraph, "__version__", "?"), sys.version.split()[0])
    scenario(fan_out=False)
    scenario(fan_out=True)
