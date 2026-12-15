# ABOUTME: floop-dev's findings ledger (copied from implement-review): pure functions over finding
# ABOUTME: dicts (open -> fixed | rejected -> accepted | disputed). Disputed, accepted are frozen.
from typing import Any

Ledger = list[dict[str, Any]]

# (current status, reviewer action) -> new status. Anything else is ignored.
REVIEW_TRANSITIONS = {
    ("rejected", "accept"): "accepted",
    ("rejected", "dispute"): "disputed",
    ("fixed", "reopen"): "open",
}


def apply_responses(ledger: Ledger, responses: list[dict[str, Any]], round: int) -> Ledger:
    """The implementer answers open findings: fixed, or rejected with an argument."""
    out = [dict(f) for f in ledger]
    by_id = {f["id"]: f for f in out}
    for response in responses:
        target = by_id.get(response["finding_id"])
        if target is None or target["status"] != "open":
            continue
        target["status"] = response["status"]
        target["argument"] = response.get("argument", "")
        target["updated_round"] = round
    return out


def apply_review(
    ledger: Ledger, updates: list[dict[str, Any]], findings: list[dict[str, Any]], round: int
) -> Ledger:
    """The reviewer settles rejections, reopens unfixed fixes, and adds new findings."""
    out = [dict(f) for f in ledger]
    by_id = {f["id"]: f for f in out}
    for update in updates:
        target = by_id.get(update["finding_id"])
        if target is None:
            continue
        new_status = REVIEW_TRANSITIONS.get((target["status"], update["action"]))
        if new_status is None:
            continue
        target["status"] = new_status
        target["reason"] = update.get("reason", "")
        target["updated_round"] = round
    next_number = 1 + max((int(f["id"][1:]) for f in out), default=0)
    for offset, new in enumerate(findings):
        out.append(
            {
                "id": f"F{next_number + offset}",
                "round": round,
                "severity": new["severity"],
                "text": new["text"],
                "status": "open",
                "argument": "",
                "reason": "",
                "updated_round": round,
            }
        )
    return out


def open_findings(ledger: Ledger) -> Ledger:
    return [f for f in ledger if f["status"] == "open"]


def count(ledger: Ledger, status: str) -> int:
    return sum(1 for f in ledger if f["status"] == status)
