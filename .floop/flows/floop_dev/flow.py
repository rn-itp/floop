# ABOUTME: floop-dev: from a floop GitHub issue to a draft PR. A planner plans, a plan reviewer and
# ABOUTME: a human check the plan, an implement/review loop changes the code, a human approves it.
import json
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field, RootModel, field_validator

from floop.agents.runner import Session
from floop.context import FlowContext
from floop.executor import ExecutorError
from floop.gate import gate
from floop.git import host_fetch, host_push, run_git

from . import github, naming, routes, steps
from . import ledger as ledger_rules
from .render import render_plan_review, render_review
from .schemas import (
    ImplementerOutput,
    PlannerOutput,
    PlanReviewOutput,
    PrDescription,
    ReviewerOutput,
)

READWRITE = "workspace-readwrite"
DIFF_LIMIT = 60_000
TEST_LIMIT = 20_000


class Args(BaseModel):
    """Work on a floop GitHub issue: plan, review, implement, then open a draft PR."""

    issue: int = Field(gt=0, description="The GitHub issue number")
    description: str = Field(
        "", description="Starting thoughts for the planner: free text, or @file"
    )
    project: Path = Field(Path("."), validate_default=True, description="The floop repository")
    test_cmd: str = Field(
        "just test && just lint", description="Command that runs the project's tests"
    )
    test_timeout_min: float = Field(
        30, gt=0, description="Minutes the test command may run before the step fails"
    )
    base: str = Field("main", description="Branch to start from; the PR targets it")
    max_rounds: int = Field(3, ge=1, description="Review rounds before asking the human")

    @field_validator("project")
    @classmethod
    def absolute(cls, path: Path) -> Path:
        # Stored absolute, so `resume` from another folder finds the same repository.
        return path.expanduser().resolve()


class Approve(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve"]


class Iterate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["iterate"]
    note: str  # required: what to change


class Abort(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["abort"]
    note: str = ""  # optional: why the run stops (the TUI gate tab shows it)


Decision = Annotated[Approve | Iterate | Abort, Field(discriminator="decision")]


class HumanPlan(RootModel[Decision]):
    pass


class HumanCheck(RootModel[Decision]):
    pass


class State(TypedDict, total=False):
    project: str
    worktree: str
    branch: str
    base_sha: str
    issue: str
    issue_title: str
    description: str | None
    plan_round: int
    planner_session: str | None
    plan: dict[str, Any]
    plan_mdx: str
    plan_page: str
    plan_errors: str
    plan_check_tries: int
    plan_verdict: str
    plan_review_rounds: int
    plan_review: str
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
    squashed: str | None
    conflicts: list[str]
    pr_description: str
    pr_url: str
    commented: bool
    worktree_removed: bool


def build(ctx: FlowContext) -> StateGraph:
    args = ctx.args if isinstance(ctx.args, Args) else None

    def key() -> str:
        return naming.key(args.issue)

    def read(rel: str) -> str:
        return ctx.artifact_path(rel).read_text()

    def executor(state: State):
        # Deterministic steps share the implementer's sandbox, which mounts the whole project
        # (a worktree needs the project's .git).
        return ctx.executor(READWRITE, Path(state["project"]))

    def host(argv: list[str], stdin: str | None = None) -> str:
        done = ctx.host_tool(argv, args.project, stdin=stdin)
        if done.returncode != 0:
            raise RuntimeError(f"{argv[0]} failed ({done.returncode}): {done.stderr.strip()}")
        return done.stdout

    # ---- setup and the issue ---------------------------------------------------------------
    def setup(state: State) -> State:
        project = args.project
        worktree = project / ".worktrees" / ctx.run_id
        branch = naming.branch(key(), ctx.run_id)
        base_sha = steps.create_worktree(
            ctx.executor(READWRITE, project), project, worktree, branch, args.base
        )
        return {
            "project": str(project),
            "worktree": str(worktree),
            "branch": branch,
            "base_sha": base_sha,
            "plan_round": 0,
            "planner_session": None,
            "plan_check_tries": 0,
            "plan_review_rounds": 0,
            "round": 0,
            "rounds_since_reset": 0,
            "implementer_session": None,
            "ledger": [],
            "conflicts": [],
            "assumptions": [],
            "note": "",
        }

    def read_issue(state: State) -> State:
        view = host(github.issue_view_argv(args.issue))
        text = github.description_text(args.description)
        return {
            "issue": ctx.write_artifact("issue.md", github.issue_markdown(view)),
            "issue_title": github.issue_title(view),
            "description": ctx.write_artifact("description.md", text) if text else None,
        }

    # ---- planner, plan review and the plan gate --------------------------------------------
    def planner(state: State) -> State:
        round_ = state["plan_round"] + 1
        session_id = state["planner_session"]
        compacted = session_id is not None and ctx.agent.was_compacted(session_id)
        prompt = routes.prompt_for("planner", session_id, compacted)
        inputs = {
            "key": key(),
            "worktree": state["worktree"],
            "note": state["note"] or "None.",
        }
        if prompt == "prompts/planner.md":
            inputs |= {
                "issue": read(state["issue"]),
                "description": read(state["description"]) if state["description"] else "None.",
            }
        result = ctx.agent.run(
            "planner",
            prompt,
            inputs,
            Path(state["worktree"]),
            Session.new() if session_id is None else Session.resume(session_id),
            PlannerOutput,
            round=round_,
            compact="auto",
            workspace=Path(state["project"]),
        )
        out: PlannerOutput = result.output
        return {
            "plan_round": round_,
            "planner_session": result.session_id,
            "plan": out.model_dump(exclude={"plan_mdx"}),
            "plan_mdx": ctx.write_artifact(f"plan-r{round_}.mdx", out.plan_mdx),
            "note": "",
        }

    def plan_check(state: State) -> State:
        """`vplan check` on the host; errors go back to the planner (routes.after_plan_check)."""
        try:
            done = ctx.host_tool(
                ["vplan", "check", str(ctx.artifact_path(state["plan_mdx"]))], args.project
            )
        except ExecutorError:  # vplan is not a host tool here, or not installed
            return {"plan_errors": ""}
        if done.returncode == 0:
            return {"plan_errors": ""}
        errors = (done.stdout + done.stderr).strip()
        note = (
            "Your plan_mdx failed `vplan check`. Fix these errors and keep the rest of the plan:\n"
            + errors
        )
        return {
            "plan_errors": errors,
            "plan_check_tries": state["plan_check_tries"] + 1,
            "note": note,
        }

    def plan_review(state: State) -> State:
        rounds = state["plan_review_rounds"] + 1
        result = ctx.agent.run(
            "plan_reviewer",
            "prompts/plan_reviewer.md",
            {
                "key": key(),
                "worktree": state["worktree"],
                "issue": read(state["issue"]),
                "description": read(state["description"]) if state["description"] else "None.",
                "plan": read(state["plan_mdx"]),
            },
            Path(state["worktree"]),
            Session.new(),
            PlanReviewOutput,
            round=state["plan_round"],
            workspace=Path(state["project"]),
        )
        out = result.output.model_dump()
        page = render_plan_review(key(), state["plan_round"], out)
        findings = "\n".join(f"- [{f['severity']}] {f['text']}" for f in out["findings"])
        return {
            "plan_verdict": out["verdict"],
            "plan_review_rounds": rounds,
            "plan_check_tries": 0,
            "plan_review": ctx.write_artifact(f"plan-review-r{state['plan_round']}.md", page),
            "note": f"The plan reviewer asks for changes:\n{findings}"
            if out["verdict"] == "revise"
            else "",
        }

    def plan_render(state: State) -> State:
        # vplan renders the page; without it the gate shows the plain plan .mdx.
        argv = ["vplan", "render", "--stdout", str(ctx.artifact_path(state["plan_mdx"]))]
        try:
            done = ctx.host_tool(argv, args.project)
        except ExecutorError:  # vplan is not a host tool here, or not installed
            return {"plan_page": state["plan_mdx"], "note": ""}
        if done.returncode == 0 and done.stdout.strip():
            html = ctx.write_artifact(f"plan-r{state['plan_round']}.html", done.stdout)
            return {"plan_page": html, "note": ""}
        return {"plan_page": state["plan_mdx"], "note": ""}

    def planner_compact(state: State) -> State:
        # The plan gate may be answered hours later, with a cold cache: an iterate then resumes a
        # compacted planner session.
        session = ctx.agent.compact_before_gate(
            "planner",
            state["planner_session"],
            Path(state["worktree"]),
            state["plan_round"],
            workspace=Path(state["project"]),
        )
        return {"planner_session": session}

    def plan_gate(state: State) -> State:
        failed = " The page still fails vplan check." if state.get("plan_errors") else ""
        answer = gate(
            f"{key()} plan round {state['plan_round']}: {state['plan']['title']}. "
            f"Plan reviewer: {state['plan_verdict']}.{failed}",
            {"plan": state["plan_page"], "plan_review": state["plan_review"]},
            HumanPlan,
        )
        return routes.on_plan_answer(answer.root.model_dump())

    # ---- the implement/review loop (a copy of implement-review's) ---------------------------
    def implement(state: State) -> State:
        round_ = state["round"] + 1
        session_id = state["implementer_session"]
        open_findings = ledger_rules.open_findings(state["ledger"])
        inputs = {
            "key": key(),
            "round": str(round_),
            "worktree": state["worktree"],
            "findings": json.dumps(open_findings, indent=2) if open_findings else "None.",
            "note": state["note"] or "None.",
            "test_cmd": args.test_cmd,
        }
        compacted = session_id is not None and ctx.agent.was_compacted(session_id)
        prompt = routes.prompt_for("implementer", session_id, compacted)
        if prompt == "prompts/implementer.md":
            inputs |= {"issue": read(state["issue"]), "plan": read(state["plan_mdx"])}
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
            naming.round_commit(key(), state["round"]),
            state["base_sha"],
        )
        return {"commit": sha}

    def fetch_base() -> None:
        """Bring `origin/<base>` up to date on the host; a failed fetch stops the run."""
        refspec = f"+refs/heads/{args.base}:refs/remotes/origin/{args.base}"
        done = host_fetch(ctx.host_tool, args.project, "origin", refspec)
        if done.returncode != 0:
            raise RuntimeError(f"git fetch failed ({done.returncode}): {done.stderr.strip()}")

    def review(state: State) -> State:
        fetch_base()
        base = steps.current_base(
            executor(state), Path(state["worktree"]), f"origin/{args.base}", state["base_sha"]
        )
        stat, patch = steps.diff_since(executor(state), Path(state["worktree"]), base)
        ctx.write_artifact(f"diff-r{state['round']}.patch", patch)
        diff = patch if len(patch) <= DIFF_LIMIT else patch[:DIFF_LIMIT] + "\n[diff truncated]"
        tests = steps.test_excerpt(read(state["test_artifact"]), TEST_LIMIT)
        result = ctx.agent.run(
            "reviewer",
            "prompts/reviewer.md",
            {
                "key": key(),
                "round": str(state["round"]),
                "worktree": state["worktree"],
                "base_sha": base,
                "issue": read(state["issue"]),
                "plan": read(state["plan_mdx"]),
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

    def implementer_compact(state: State) -> State:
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
        page = render_review({**state, "key": key()})
        return {"review": ctx.write_artifact(f"review-r{state['round']}.md", page)}

    def human_check(state: State) -> State:
        disputes = ledger_rules.count(state["ledger"], "disputed")
        answer = gate(
            f"{key()} round {state['round']}: {routes.outcome(state)}. Open disputes: {disputes}.",
            {"review": state["review"]},
            HumanCheck,
        )
        return routes.on_human_answer(state, answer.root.model_dump())

    # ---- squash, push and the pull request -------------------------------------------------
    def finish(state: State) -> State:
        # An approved blocked round never went through commit; keep its edits on the branch.
        worktree = Path(state["worktree"])
        steps.commit_round(
            executor(state), worktree, naming.round_commit(key(), state["round"]), state["base_sha"]
        )
        message = naming.squash_message(key(), state["issue_title"], state["plan"]["summary"])
        fetch_base()
        sha, conflicts = steps.squash_onto(
            executor(state), worktree, f"origin/{args.base}", message
        )
        if conflicts:
            return {"squashed": None, "conflicts": conflicts} | routes.conflict_update(
                args.base, conflicts
            )
        return {"squashed": sha, "conflicts": []}

    def push(state: State) -> State:
        # From the main checkout's .git: a worktree's .git file is agent-writable.
        done = host_push(ctx.host_tool, Path(state["project"]), "-u", "origin", state["branch"])
        if done.returncode != 0:
            raise RuntimeError(f"git push failed ({done.returncode}): {done.stderr.strip()}")
        return {}

    def pr_write(state: State) -> State:
        # Its own node, before open_pr: a crash after the agent call reruns only this node, and
        # the factory reuses the finished agent call of the same node and round, so the agent is
        # not paid for twice. A crash in open_pr then never runs the agent again.
        rel = ctx.write_artifact("pr-data.md", github.pr_data(state))
        # The agent cannot read artifacts (they live outside the project mount): it gets the text.
        result = ctx.agent.run(
            "pr_writer",
            "prompts/pr_writer.md",
            {"data": read(rel)},
            Path(state["worktree"]),
            Session.new(),
            PrDescription,
            round=state["round"],
            workspace=Path(state["project"]),
        )
        return {
            "pr_description": ctx.write_artifact("pr-description.md", result.output.description),
        }

    def open_pr(state: State) -> State:
        # A crash after `gh pr create` reruns only this node (pr_write is done): it finds the open
        # PR instead of opening a second one.
        url = github.existing_pr_url(host(github.list_argv(state["branch"])))
        if url is None:
            out = host(
                github.create_argv(args.base, state["branch"], state["issue_title"]),
                stdin=github.pr_body(read(state["pr_description"]), args.issue),
            )
            url = out.strip().splitlines()[-1]
        ctx.write_artifact("pull-request.md", f"{url}\n")
        return {"pr_url": url}

    def comment_issue(state: State) -> State:
        # A crash after the post reruns this node: the PR URL is then in the comments, so skip.
        view = host(github.issue_view_argv(args.issue))
        if not github.already_commented(view, state["pr_url"]):
            host(github.comment_argv(args.issue), stdin=github.comment_text(state["pr_url"]))
        return {"commented": True}

    def cleanup(state: State) -> State:
        """The PR is open: drop the worktree, keep the branch. A worktree with changes stays."""
        removed = steps.remove_worktree(
            executor(state), Path(state["project"]), Path(state["worktree"])
        )
        return {"worktree_removed": removed}

    max_rounds = args.max_rounds if args is not None else 3
    graph = StateGraph(State)
    for name, node in [
        ("setup", setup),
        ("read_issue", read_issue),
        ("planner", planner),
        ("plan_check", plan_check),
        ("plan_review", plan_review),
        ("plan_render", plan_render),
        ("planner_compact", planner_compact),
        ("plan_gate", plan_gate),
        ("implement", implement),
        ("verify", verify),
        ("commit", commit),
        ("review", review),
        ("update_ledger", update_ledger),
        ("implementer_compact", implementer_compact),
        ("render", render),
        ("human_check", human_check),
        ("finish", finish),
        ("push", push),
        ("pr_write", pr_write),
        ("open_pr", open_pr),
        ("comment_issue", comment_issue),
        ("cleanup", cleanup),
    ]:
        graph.add_node(name, node)
    graph.add_edge(START, "setup")
    graph.add_edge("setup", "read_issue")
    graph.add_edge("read_issue", "planner")
    graph.add_edge("planner", "plan_check")
    graph.add_conditional_edges("plan_check", routes.after_plan_check, ["planner", "plan_review"])
    graph.add_conditional_edges("plan_review", routes.after_plan_review, ["planner", "plan_render"])
    graph.add_edge("plan_render", "planner_compact")
    graph.add_edge("planner_compact", "plan_gate")
    graph.add_conditional_edges("plan_gate", routes.after_plan_gate, ["planner", "implement", END])
    graph.add_conditional_edges(
        "implement", routes.after_implement, ["implementer_compact", "verify"]
    )
    graph.add_edge("verify", "commit")
    graph.add_edge("commit", "review")
    graph.add_edge("review", "update_ledger")
    graph.add_conditional_edges(
        "update_ledger",
        lambda state: routes.after_review(state, max_rounds),
        ["implementer_compact", "implement"],
    )
    graph.add_edge("implementer_compact", "render")
    graph.add_edge("render", "human_check")
    graph.add_conditional_edges("human_check", routes.after_human, ["implement", "finish", END])
    graph.add_conditional_edges("finish", routes.after_finish, ["push", "implement"])
    graph.add_edge("push", "pr_write")
    graph.add_edge("pr_write", "open_pr")
    graph.add_edge("open_pr", "comment_issue")
    graph.add_edge("comment_issue", "cleanup")
    graph.add_edge("cleanup", END)
    return graph


def alias(args: Args) -> str:
    """The run's name: the key from the issue, so `floop respond floop-23` works."""
    return naming.key(args.issue)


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
