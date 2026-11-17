# ABOUTME: Spike 23: does LangGraph's checkpoint history say which node, round and parallel branch
# ABOUTME: wrote which state update? Reads a floop run's thread, then a Send fan-out graph.
import operator
import sqlite3
import sys
from pathlib import Path
from typing import Annotated, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send


def short(value, limit=60):
    text = repr(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def dump_history(graph, thread_id):
    """Oldest first: each checkpoint, then the tasks that ran from it and what each returned."""
    config = {"configurable": {"thread_id": thread_id}}
    history = list(graph.get_state_history(config))[::-1]
    for snap in history:
        meta = snap.metadata or {}
        print(
            f"step {meta.get('step'):>3} source={meta.get('source'):<6} "
            f"keys={sorted(meta)} next={snap.next}"
        )
        for task in snap.tasks:
            print(
                f"      task {task.name:<14} id={task.id[:8]} path={task.path} "
                f"interrupts={len(task.interrupts)} error={task.error is not None}"
            )
            print(f"           result={short(task.result, 110)}")


def dump_writes(db_path, thread_id):
    conn = sqlite3.connect(db_path)
    rows = conn.execute(
        "SELECT checkpoint_id, task_id, task_path, channel FROM writes WHERE thread_id = ? "
        "ORDER BY checkpoint_id, task_id, idx",
        (thread_id,),
    ).fetchall()
    print(f"writes table: {len(rows)} rows; first 12:")
    for cp, task, path, channel in rows[:12]:
        print(f"  cp …{cp[-6:]} task {task[:8]} path={path!r:<40} channel={channel}")


def floop_run(home, run_id):
    """The graph of a real floop run, rebuilt the way `floop show` does (no args needed to read)."""
    sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
    from floop import db, engine
    from floop.config import load_config
    from floop.discovery import load_flow

    config = load_config(Path(home))
    run = db.get_run(db.open_db(engine.db_path(config)), run_id)
    spec = load_flow(run.flow, run.flow_dir)
    graph, conn = engine.build_graph(config, spec, None, None)
    print(f"== real run {run_id} ({run.flow})")
    dump_history(graph, run_id)
    dump_writes(engine.db_path(config), run_id)
    conn.close()


class FanState(TypedDict, total=False):
    repos: list[str]
    done: Annotated[list[str], operator.add]


def fan_out_graph(db_path):
    """Milestone 7's shape: one node copied per repo with Send, then a join."""

    def plan(state):
        return {"repos": ["console", "agents", "api"]}

    def per_repo(state):
        return {"done": [f"{state['repo']} ok"]}

    def join(state):
        return {}

    g = StateGraph(FanState)
    g.add_node("plan", plan)
    g.add_node("implement_repo", per_repo)
    g.add_node("join", join)
    g.add_edge(START, "plan")
    g.add_conditional_edges(
        "plan", lambda s: [Send("implement_repo", {"repo": r}) for r in s["repos"]]
    )
    g.add_edge("implement_repo", "join")
    g.add_edge("join", END)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    compiled = g.compile(checkpointer=SqliteSaver(conn))
    compiled.invoke({}, {"configurable": {"thread_id": "fan"}})
    print("== Send fan-out (implement_repo x3)")
    dump_history(compiled, "fan")
    dump_writes(db_path, "fan")


class LoopState(TypedDict, total=False):
    n: int
    answer: str


def task_ids_graph(db_path):
    """Do the ids in stream_mode="tasks" events match the history's task ids, across a gate
    resume (new process in floop) and a node that fails and is resumed?"""
    from langgraph.types import Command, interrupt

    failed_once = []
    streamed = []

    def work(state):
        from langgraph.config import get_config

        streamed.append(("in node", get_config()["metadata"]["langgraph_checkpoint_ns"], ""))
        if state.get("n", 0) == 1 and not failed_once:
            failed_once.append(True)
            raise RuntimeError("boom")
        return {"n": state.get("n", 0) + 1}

    def gate(state):
        return {"answer": interrupt("ok?")}

    g = StateGraph(LoopState)
    g.add_node("work", work)
    g.add_node("gate", gate)
    g.add_edge(START, "work")
    g.add_conditional_edges("work", lambda s: "work" if s["n"] < 3 else "gate")
    g.add_edge("gate", END)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    compiled = g.compile(checkpointer=SqliteSaver(conn))
    config = {"configurable": {"thread_id": "ids"}}

    def drive(graph_input):
        try:
            for ev in compiled.stream(graph_input, config, stream_mode="tasks"):
                kind = "start" if "input" in ev else ("interrupt" if ev["interrupts"] else "end")
                if kind != "start" and ev["error"] is not None:
                    kind = "error"
                streamed.append((ev["name"], ev["id"][:8], kind))
        except RuntimeError as exc:
            streamed.append(("-", "-", f"raised {exc}"))

    drive({})  # work, work fails
    drive(None)  # resume: work again, work, gate waits
    drive(Command(resume="yes"))  # answer the gate
    print("== task ids: stream events (name, id, kind)")
    for row in streamed:
        print(f"  {row}")
    print("== task ids: history")
    dump_history(compiled, "ids")


if __name__ == "__main__":
    if sys.argv[1] == "--ids":
        task_ids_graph(sys.argv[2])
        sys.exit(0)
    home, run_id, scratch = sys.argv[1:4]
    floop_run(home, run_id)
    fan_out_graph(str(Path(scratch) / "fan.db"))
    task_ids_graph(str(Path(scratch) / "ids.db"))
