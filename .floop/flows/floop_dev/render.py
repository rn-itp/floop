# ABOUTME: Renders floop-dev pages: the plan review (plan-review-rN.md) and the code review page
# ABOUTME: (review-rN.md): outcome, tests, diff stat, assumptions and the ledger, disputes first.
from typing import Any

from .ledger import count
from .routes import outcome

STATUS_ORDER = {"disputed": 0, "open": 1, "rejected": 2, "fixed": 3, "accepted": 4}


def render_review(state: dict[str, Any]) -> str:
    lines = [f"# {state['key']}: review after round {state['round']}", ""]
    lines.append(f"**Outcome:** {outcome(state)}  ")
    passed = state.get("test_passed")
    tests = "not run" if passed is None else "passed" if passed else "FAILED"
    if state.get("test_artifact"):
        tests += f" ({state['test_artifact']})"
    lines.append(f"**Tests:** {tests}  ")
    lines.append(f"**Open disputes:** {count(state['ledger'], 'disputed')}  ")
    lines.append(f"**Branch:** {state['branch']}")
    if state.get("blocked"):
        lines += ["", "## The implementer is blocked", "", state["blocked"]]
    lines += ["", "## Summary", "", state.get("summary") or "(none)"]
    if state.get("diff_stat") is None:
        lines += ["", "## Diff", "", "Not reviewed this round."]
    else:
        lines += ["", "## Diff", "", "```", state["diff_stat"] or "(no changes)", "```"]
    lines += ["", "## Findings", ""]
    ledger = sorted(state["ledger"], key=lambda f: (STATUS_ORDER[f["status"]], int(f["id"][1:])))
    if not ledger:
        lines.append("No findings.")
    for f in ledger:
        lines.append(
            f"- **{f['id']}** [{f['status']}, {f['severity']}, round {f['round']}] {f['text']}"
        )
        if f.get("argument"):
            lines.append(f"  - implementer: {f['argument']}")
        if f.get("reason"):
            lines.append(f"  - reviewer: {f['reason']}")
    lines += ["", "## Assumptions", ""]
    listed = [a for a in state.get("assumptions", []) if a["items"]]
    if not listed:
        lines.append("None.")
    for entry in listed:
        for item in entry["items"]:
            lines.append(f"- {entry['agent']}, round {entry['round']}: {item}")
    return "\n".join(lines) + "\n"


def render_plan_review(key: str, round_: int, review: dict[str, Any]) -> str:
    """The plan reviewer's last verdict and findings, shown at the plan gate next to the plan."""
    lines = [f"# {key}: plan review after plan round {round_}", ""]
    lines += [f"**Verdict:** {review['verdict']}", "", "## Findings", ""]
    if not review["findings"]:
        lines.append("No findings.")
    for finding in review["findings"]:
        lines.append(f"- [{finding['severity']}] {finding['text']}")
    return "\n".join(lines) + "\n"
