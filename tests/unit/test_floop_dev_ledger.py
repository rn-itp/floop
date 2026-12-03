# ABOUTME: Unit tests for the floop-dev findings ledger: new findings, implementer
# ABOUTME: responses, reviewer updates, and which status changes are allowed or ignored.
import pytest

from ..flow_support import flow_module

pytestmark = pytest.mark.unit

ledger = flow_module("ledger", "floop_dev")


def review(ledger_in, findings=(), updates=(), round=1):
    return ledger.apply_review(ledger_in, list(updates), list(findings), round)


def finding(severity="blocking", text="missing test"):
    return {"severity": severity, "text": text}


def test_new_findings_get_ids_and_start_open():
    out = review([], [finding(), finding("non-blocking", "naming")])
    assert [(f["id"], f["status"], f["round"]) for f in out] == [
        ("F1", "open", 1),
        ("F2", "open", 1),
    ]
    assert out[1]["severity"] == "non-blocking" and out[1]["text"] == "naming"


def test_ids_continue_after_existing_findings():
    out = review(review([], [finding()]), [finding()], round=2)
    assert [f["id"] for f in out] == ["F1", "F2"]


def test_input_is_not_modified():
    before = review([], [finding()])
    ledger.apply_responses(before, [{"finding_id": "F1", "status": "fixed"}], 2)
    assert before[0]["status"] == "open"


def test_implementer_fixes_and_rejects_open_findings():
    start = review([], [finding(), finding()])
    out = ledger.apply_responses(
        start,
        [
            {"finding_id": "F1", "status": "fixed", "argument": ""},
            {"finding_id": "F2", "status": "rejected", "argument": "out of scope"},
        ],
        2,
    )
    assert [f["status"] for f in out] == ["fixed", "rejected"]
    assert out[1]["argument"] == "out of scope"


def test_implementer_cannot_touch_frozen_or_unknown_findings():
    start = review([], [finding()])
    start = ledger.apply_responses(
        start, [{"finding_id": "F1", "status": "rejected", "argument": "no"}], 2
    )
    disputed = review(start, updates=[{"finding_id": "F1", "action": "dispute"}], round=2)
    out = ledger.apply_responses(
        disputed,
        [{"finding_id": "F1", "status": "fixed"}, {"finding_id": "F9", "status": "fixed"}],
        3,
    )
    assert [f["status"] for f in out] == ["disputed"]


def rejected_ledger():
    start = review([], [finding()])
    return ledger.apply_responses(
        start, [{"finding_id": "F1", "status": "rejected", "argument": "no"}], 2
    )


def test_reviewer_accepts_a_rejection():
    out = review(rejected_ledger(), updates=[{"finding_id": "F1", "action": "accept"}], round=2)
    assert out[0]["status"] == "accepted"


def test_reviewer_disputes_a_rejection_and_it_is_frozen():
    out = review(
        rejected_ledger(),
        updates=[{"finding_id": "F1", "action": "dispute", "reason": "it is in scope"}],
        round=2,
    )
    assert out[0]["status"] == "disputed" and out[0]["reason"] == "it is in scope"
    again = review(out, updates=[{"finding_id": "F1", "action": "accept"}], round=3)
    assert again[0]["status"] == "disputed"


def test_reviewer_reopens_a_fixed_finding():
    start = review([], [finding()])
    fixed = ledger.apply_responses(start, [{"finding_id": "F1", "status": "fixed"}], 2)
    out = review(fixed, updates=[{"finding_id": "F1", "action": "reopen"}], round=2)
    assert out[0]["status"] == "open"


@pytest.mark.parametrize("action", ["accept", "dispute"])
def test_accept_and_dispute_only_apply_to_rejected(action):
    start = review([], [finding()])
    out = review(start, updates=[{"finding_id": "F1", "action": action}], round=2)
    assert out[0]["status"] == "open"


def test_reopen_only_applies_to_fixed():
    out = review(rejected_ledger(), updates=[{"finding_id": "F1", "action": "reopen"}], round=2)
    assert out[0]["status"] == "rejected"


def test_open_findings_and_counts():
    start = review([], [finding(), finding(), finding()])
    out = ledger.apply_responses(
        start,
        [{"finding_id": "F1", "status": "fixed"}, {"finding_id": "F2", "status": "rejected"}],
        2,
    )
    out = review(out, updates=[{"finding_id": "F2", "action": "dispute"}], round=2)
    assert [f["id"] for f in ledger.open_findings(out)] == ["F3"]
    assert ledger.count(out, "disputed") == 1
