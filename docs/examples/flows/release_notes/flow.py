# ABOUTME: release-notes flow: reads a project's git log, has an agent draft release notes,
# ABOUTME: and loops on a human gate until the notes are approved.
from pathlib import Path
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from floop.agents.runner import Session
from floop.context import FlowContext
from floop.gate import gate
from floop.git import run_git

from .render import render_page
from .routes import after_check

ISOLATION = "workspace-readonly"  # an isolation name config.toml defines


class Args(BaseModel):
    """Draft release notes from a project's git history, then ask a human."""

    project: Path = Field(description="The git repository to read")
    since: str = Field("HEAD~10", description="Git revision the notes start after")
    audience: Literal["users", "developers"] = Field("users", description="Who reads the notes")


class Notes(BaseModel):
    title: str
    bullets: list[str]


class Check(BaseModel):
    decision: Literal["approve", "revise"]
    note: str = ""


class State(TypedDict, total=False):
    round: int
    log: str
    authors: list[str]
    notes: dict
    session: str
    page: str
    decision: str
    note: str


def build(ctx: FlowContext) -> StateGraph:
    args = ctx.args if isinstance(ctx.args, Args) else None

    def collect(state: State) -> State:
        ex = ctx.executor(ISOLATION, args.project)
        done = run_git(ex, args.project, "log", "--oneline", f"{args.since}..HEAD")
        rel = ctx.write_artifact("log.txt", done.stdout)
        return {"round": 0, "log": rel}

    def authors(state: State) -> State:
        ex = ctx.executor(ISOLATION, args.project)
        done = run_git(ex, args.project, "log", "--format=%an", f"{args.since}..HEAD")
        return {"authors": sorted(set(done.stdout.split("\n")) - {""})}

    def draft(state: State) -> State:
        current = state["round"] + 1
        if current == 1:
            log = ctx.artifact_path(state["log"]).read_text()
            inputs = {"log": log, "audience": args.audience}
            result = ctx.agent.run(
                "writer",
                "prompts/writer.md",
                inputs,
                args.project,
                Session.new(),
                Notes,
                round=current,
            )
        else:
            result = ctx.agent.run(
                "writer",
                "prompts/writer_revise.md",
                {"note": state["note"]},
                args.project,
                Session.resume(state["session"]),
                Notes,
                round=current,
            )
        return {"round": current, "notes": result.output.model_dump(), "session": result.session_id}

    def render(state: State) -> State:
        page = render_page(state["notes"], state["authors"])
        return {"page": ctx.write_artifact(f"notes-r{state['round']}.md", page)}

    def check(state: State) -> State:
        answer = gate(f"Release notes, round {state['round']}.", {"notes": state["page"]}, Check)
        return {"decision": answer.decision, "note": answer.note}

    graph = StateGraph(State)
    graph.add_node("collect", collect)
    graph.add_node("authors", authors)
    graph.add_node("draft", draft)
    graph.add_node("render", render)
    graph.add_node("check", check)
    graph.add_edge(START, "collect")
    graph.add_edge("collect", "authors")
    graph.add_edge("collect", "draft")
    graph.add_edge("authors", "render")
    graph.add_edge("draft", "render")
    graph.add_edge("render", "check")
    graph.add_conditional_edges("check", after_check, ["draft", END])
    return graph
