# ABOUTME: Routing for floop-dev: pure functions that read the flow state and name the next node
# ABOUTME: (vplan errors, plan reviews, both gates, the implement/review loop). No file reads.
from typing import Any

from langgraph.graph import END

PLAN_CHECK_RETRIES = 2
PLAN_REVIEW_RETRIES = 2


def after_plan_check(state: dict[str, Any]) -> str:
    """A page that fails `vplan check` goes back to the planner twice, then on as it is."""
    if state["plan_errors"] and state["plan_check_tries"] <= PLAN_CHECK_RETRIES:
        return "planner"
    return "plan_review"


def after_plan_review(state: dict[str, Any]) -> str:
    """A plan the reviewer wants revised goes back twice; then the human sees the findings."""
    if state["plan_verdict"] == "revise" and state["plan_review_rounds"] <= PLAN_REVIEW_RETRIES:
        return "planner"
    return "plan_render"


def after_plan_gate(state: dict[str, Any]) -> str:
    return {"approve": "implement", "iterate": "planner"}.get(state["decision"], END)


def on_plan_answer(answer: dict[str, Any]) -> dict[str, Any]:
    """An iterate sends the note to the planner, with fresh retry limits."""
    update = {"decision": answer["decision"], "note": answer.get("note", "")}
    if answer["decision"] == "iterate":
        update |= {"plan_check_tries": 0, "plan_review_rounds": 0}
    return update


def after_implement(state: dict[str, Any]) -> str:
    """Blocked → towards the human check (compact, render, gate); otherwise test the work."""
    return "implementer_compact" if state.get("blocked") else "verify"


def after_review(state: dict[str, Any], max_rounds: int) -> str:
    if state.get("verdict") == "approve" or state["rounds_since_reset"] >= max_rounds:
        return "implementer_compact"
    return "implement"


def after_human(state: dict[str, Any]) -> str:
    return {"approve": "finish", "iterate": "implement"}.get(state["decision"], END)


def on_human_answer(state: dict[str, Any], answer: dict[str, Any]) -> dict[str, Any]:
    """State update for a human answer. An iterate gives the loop a fresh round limit."""
    update = {"decision": answer["decision"], "note": answer.get("note", "")}
    if answer["decision"] == "iterate":
        update["rounds_since_reset"] = 0
    return update


def outcome(state: dict[str, Any]) -> str:
    """Why the run stopped for the human check."""
    if state.get("blocked"):
        return "blocked"
    if state.get("verdict") == "approve":
        return "approved"
    return "round limit reached"


def prompt_for(role: str, session_id: str | None, compacted: bool) -> str:
    """The first call and the first after a compact carry the whole task; a resumed,
    uncompacted session gets the short follow-up."""
    if session_id is None or compacted:
        return f"prompts/{role}.md"
    return f"prompts/{role}_resume.md"


def after_finish(state: dict[str, Any]) -> str:
    """Conflicts with the newest base go back to the implementer; a clean squash goes on."""
    return "implement" if state["conflicts"] else "push"


def conflict_update(base: str, files: list[str]) -> dict[str, Any]:
    """The note for the implementer, a fresh round limit, and no decision left over."""
    note = f"Run `git merge origin/{base}` and resolve the conflicts in: {', '.join(files)}"
    return {"note": note, "rounds_since_reset": 0, "decision": ""}
