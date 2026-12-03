# ABOUTME: implement-review: an implementer agent works through a plan in a git worktree, the flow
# ABOUTME: tests and commits each round, a reviewer agent reviews it, and a human approves it.
import json
from pathlib import Path
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field, field_validator

from floop.agents.runner import Session
from floop.context import FlowContext
from floop.gate import gate
from floop.git import run_git

from . import ledger as ledger_rules
from . import routes, steps
from .render import render_review
from .schemas import ImplementerOutput, ReviewerOutput

READWRITE = "workspace-readwrite"
DIFF_LIMIT = 60_000
TEST_LIMIT = 20_000


class Args(BaseModel):
    """Implement a plan in a git worktree, review it in a loop, then ask a human."""

    project: Path = Field(description="The git repository to change")
    plan: Path = Field(description="The plan file (plan.mdx)")
    key: str = Field(
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$",
        description="Ticket key, used in the branch name and commit messages",
    )
    test_cmd: str = Field(
        description="Command that runs the project's tests, e.g. 'mvn -B -q test'"
    )
    test_timeout_min: float = Field(
        15, gt=0, description="Minutes the test command may run before the step fails"
    )
    base: str = Field("main", description="Branch or commit to start from")
    max_rounds: int = Field(3, ge=1, description="Review rounds before asking the human")

    @field_validator("project", "plan")
    @classmethod
    def absolute(cls, path: Path) -> Path:
        # Stored absolute, so `resume` from another folder finds the same files.
        return path.expanduser().resolve()


class HumanCheck(BaseModel):
    decision: Literal["approve", "reject", "abort"]
    note: str = ""


class State(TypedDict, total=False):
    project: str
    worktree: str
    branch: str
    base_sha: str
    plan: str
    round: int
    rounds_since_reset: int
    implementer_session: str | None
    summary: str
    blocked: str | None
    test_passed: bool | None
    test_artifact: str | None
    commit: str | None
    diff_stat: str | None
    review_output: dict[str, Any]
    verdict: str | None
    ledger: list[dict[str, Any]]
    assumptions: list[dict[str, Any]]
    note: str
    review: str
    decision: str
    worktree_removed: bool


def build(ctx: FlowContext) -> StateGraph:
    args = ctx.args if isinstance(ctx.args, Args) else None

    def read(rel: str) -> str:
        return ctx.artifact_path(rel).read_text()

    def executor(state: State):
        # Deterministic steps share the implementer's sandbox, which mounts the whole project
        # (a worktree needs the project's .git).
        return ctx.executor(READWRITE, Path(state["project"]))

    def setup(state: State) -> State:
        project = args.project.resolve()
        worktree = project / ".worktrees" / ctx.run_id
        branch = f"floop/{args.key}-{ctx.run_id.removeprefix('implement-review-')}"
        base_sha = steps.create_worktree(
            ctx.executor(READWRITE, project), project, worktree, branch, args.base
        )
        plan = ctx.write_artifact("plan.mdx", args.plan.read_text())
        return {
            "project": str(project),
            "worktree": str(worktree),
            "branch": branch,
            "base_sha": base_sha,
            "plan": plan,
            "round": 0,
            "rounds_since_reset": 0,
            "implementer_session": None,
            "ledger": [],
            "assumptions": [],
            "note": "",
        }

    def implement(state: State) -> State:
        round_ = state["round"] + 1
        session_id = state["implementer_session"]
        open_findings = ledger_rules.open_findings(state["ledger"])
        inputs = {
            "key": args.key,
            "round": str(round_),
            "worktree": state["worktree"],
            "findings": json.dumps(open_findings, indent=2) if open_findings else "None.",
            "note": state["note"] or "None.",
            "test_cmd": args.test_cmd,
        }
        # The first call and the first after a compact carry the whole task; the others a short
        # follow-up (the resumed session still has the task and the plan).
        if session_id is None or ctx.agent.was_compacted(session_id):
            prompt = "prompts/implementer.md"
            inputs["plan"] = read(state["plan"])
        else:
            prompt = "prompts/implementer_resume.md"
        result = ctx.agent.run(
            "implementer",
            prompt,
            inputs,
            Path(state["worktree"]),
            Session.new() if session_id is None else Session.resume(session_id),
            ImplementerOutput,
            round=round_,
            compact="auto",
            workspace=Path(state["project"]),
        )
        out: ImplementerOutput = result.output
        return {
            "round": round_,
            "rounds_since_reset": state["rounds_since_reset"] + 1,
            "implementer_session": result.session_id,
            "summary": out.summary,
            "blocked": out.blocked,
            "ledger": ledger_rules.apply_responses(
                state["ledger"], [r.model_dump() for r in out.responses], round_
            ),
            "assumptions": [
                *state["assumptions"],
                {"agent": "implementer", "round": round_, "items": out.assumptions},
            ],
            "note": "",
            "verdict": None,
            "test_passed": None,
            "test_artifact": None,
            "diff_stat": None,
        }

    def verify(state: State) -> State:
        passed, output = steps.run_tests(
            executor(state),
            Path(state["worktree"]),
            args.test_cmd,
            timeout_s=args.test_timeout_min * 60,
        )
        rel = ctx.write_artifact(f"test-r{state['round']}.txt", output)
        return {"test_passed": passed, "test_artifact": rel}

    def commit(state: State) -> State:
        sha = steps.commit_round(
            executor(state),
            Path(state["worktree"]),
            f"{args.key}: round {state['round']}",
            state["base_sha"],
        )
        return {"commit": sha}

    def review(state: State) -> State:
        stat, patch = steps.diff_since(executor(state), Path(state["worktree"]), state["base_sha"])
        ctx.write_artifact(f"diff-r{state['round']}.patch", patch)
        diff = patch if len(patch) <= DIFF_LIMIT else patch[:DIFF_LIMIT] + "\n[diff truncated]"
        tests = steps.test_excerpt(read(state["test_artifact"]), TEST_LIMIT)
        result = ctx.agent.run(
            "reviewer",
            "prompts/reviewer.md",
            {
                "key": args.key,
                "round": str(state["round"]),
                "worktree": state["worktree"],
                "base_sha": state["base_sha"],
                "plan": read(state["plan"]),
                "diff": diff or "(no changes)",
                "test_cmd": args.test_cmd,
                "tests": ("passed" if state["test_passed"] else "FAILED") + f"\n\n{tests}",
                "ledger": json.dumps(state["ledger"], indent=2) if state["ledger"] else "Empty.",
            },
            Path(state["worktree"]),
            Session.new(),
            ReviewerOutput,
            round=state["round"],
            workspace=Path(state["project"]),
        )
        return {"diff_stat": stat, "review_output": result.output.model_dump()}

    def update_ledger(state: State) -> State:
        out = state["review_output"]
        return {
            "verdict": out["verdict"],
            "ledger": ledger_rules.apply_review(
                state["ledger"], out["ledger_updates"], out["findings"], state["round"]
            ),
            "assumptions": [
                *state["assumptions"],
                {"agent": "reviewer", "round": state["round"], "items": out["assumptions"]},
            ],
        }

    def compact(state: State) -> State:
        # The human may answer hours later, when the prompt cache is cold: a big implementer
        # session is compacted now, and the next round resumes the compacted one.
        session = ctx.agent.compact_before_gate(
            "implementer",
            state["implementer_session"],
            Path(state["worktree"]),
            state["round"],
            workspace=Path(state["project"]),
        )
        return {"implementer_session": session}

    def render(state: State) -> State:
        page = render_review({**state, "key": args.key})
        return {"review": ctx.write_artifact(f"review-r{state['round']}.md", page)}

    def human_check(state: State) -> State:
        disputes = ledger_rules.count(state["ledger"], "disputed")
        answer = gate(
            f"{args.key} round {state['round']}: {routes.outcome(state)}. "
            f"Open disputes: {disputes}.",
            {"review": state["review"]},
            HumanCheck,
        )
        return routes.on_human_answer(state, answer.model_dump())

    def finish(state: State) -> State:
        # An approved blocked round never went through commit; keep its edits on the branch.
        steps.commit_round(
            executor(state),
            Path(state["worktree"]),
            f"{args.key}: round {state['round']}",
            state["base_sha"],
        )
        removed = steps.remove_worktree(
            executor(state), Path(state["project"]), Path(state["worktree"])
        )
        return {"worktree_removed": removed}

    max_rounds = args.max_rounds if args is not None else 3
    graph = StateGraph(State)
    for name, node in [
        ("setup", setup),
        ("implement", implement),
        ("verify", verify),
        ("commit", commit),
        ("review", review),
        ("update_ledger", update_ledger),
        ("compact", compact),
        ("render", render),
        ("human_check", human_check),
        ("finish", finish),
    ]:
        graph.add_node(name, node)
    graph.add_edge(START, "setup")
    graph.add_edge("setup", "implement")
    graph.add_conditional_edges("implement", routes.after_implement, ["compact", "verify"])
    graph.add_edge("verify", "commit")
    graph.add_edge("commit", "review")
    graph.add_edge("review", "update_ledger")
    graph.add_conditional_edges(
        "update_ledger",
        lambda state: routes.after_review(state, max_rounds),
        ["compact", "implement"],
    )
    graph.add_edge("compact", "render")
    graph.add_edge("render", "human_check")
    graph.add_conditional_edges("human_check", routes.after_human, ["implement", "finish", END])
    graph.add_edge("finish", END)
    return graph


def alias(args: Args) -> str:
    """The run's name: the ticket key, so `floop show ff-11` works."""
    return args.key.lower()


def delete(ctx: FlowContext, state: dict[str, Any]) -> None:
    """Cleanup hook for `floop delete`: drop the run's worktree and its uncommitted edits.
    The branch stays: committed rounds may hold work worth keeping."""
    if not state.get("worktree") or not state.get("project"):
        return
    worktree = Path(state["worktree"])
    if not worktree.exists():
        return
    project = Path(state["project"])
    ex = ctx.executor(READWRITE, project)
    # Raises GitError (git's stderr) if the removal fails, e.g. a locked worktree: the factory
    # then deletes nothing, so the worktree is never orphaned.
    run_git(ex, project, "worktree", "remove", "--force", str(worktree))
    run_git(ex, project, "worktree", "prune")
