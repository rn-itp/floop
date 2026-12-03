# ABOUTME: Routing for implement-review: pure functions that read the flow state and name the
# ABOUTME: next node (blocked, approve, round limit, human answers). They never read files.
from typing import Any

from langgraph.graph import END


def after_implement(state: dict[str, Any]) -> str:
    """Blocked → towards the human check (compact, render, gate); otherwise test the work."""
    return "compact" if state.get("blocked") else "verify"


def after_review(state: dict[str, Any], max_rounds: int) -> str:
    if state.get("verdict") == "approve" or state["rounds_since_reset"] >= max_rounds:
        return "compact"
    return "implement"


def after_human(state: dict[str, Any]) -> str:
    return {"approve": "finish", "reject": "implement"}.get(state["decision"], END)


def on_human_answer(state: dict[str, Any], answer: dict[str, Any]) -> dict[str, Any]:
    """State update for a human answer. A reject gives the loop a fresh round limit."""
    update = {"decision": answer["decision"], "note": answer["note"]}
    if answer["decision"] == "reject":
        update["rounds_since_reset"] = 0
    return update


def outcome(state: dict[str, Any]) -> str:
    """Why the run stopped for the human check."""
    if state.get("blocked"):
        return "blocked"
    if state.get("verdict") == "approve":
        return "approved"
    return "round limit reached"


FULL_PROMPT = "prompts/implementer.md"
FOLLOW_UP_PROMPT = "prompts/implementer_resume.md"


def implementer_prompt(session_id: str | None, compacted: bool) -> str:
    """The first call and the first after a compact carry the whole task (with the plan);
    a resumed, uncompacted session gets the short follow-up."""
    return FULL_PROMPT if session_id is None or compacted else FOLLOW_UP_PROMPT
