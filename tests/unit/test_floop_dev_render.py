# ABOUTME: Unit tests for the floop-dev page renderer: outcome, test result, diff stat,
# ABOUTME: assumptions per agent and round, and the ledger with disputes first.
import pytest

from ..flow_support import flow_module

pytestmark = pytest.mark.unit

render = flow_module("render", "floop_dev")


def state(**overrides):
    base = {
        "key": "LIB-1",
        "branch": "floop/LIB-1-x",
        "round": 2,
        "rounds_since_reset": 2,
        "blocked": None,
        "verdict": "approve",
        "test_passed": True,
        "test_artifact": "artifacts/test-r2.txt",
        "diff_stat": " Foo.java | 3 ++-\n 1 file changed",
        "summary": "Added the count command.",
        "assumptions": [
            {"agent": "implementer", "round": 1, "items": ["dates are ISO"]},
            {"agent": "reviewer", "round": 1, "items": []},
        ],
        "ledger": [
            {
                "id": "F1",
                "round": 1,
                "severity": "blocking",
                "text": "no test",
                "status": "fixed",
                "argument": "",
                "reason": "",
            },
            {
                "id": "F2",
                "round": 1,
                "severity": "non-blocking",
                "text": "naming",
                "status": "disputed",
                "argument": "matches style",
                "reason": "still unclear",
            },
            {
                "id": "F3",
                "round": 2,
                "severity": "blocking",
                "text": "edge case",
                "status": "open",
                "argument": "",
                "reason": "",
            },
        ],
    }
    return {**base, **overrides}


def test_page_has_outcome_tests_diff_and_summary():
    page = render.render_review(state())
    assert page.startswith("# LIB-1: review after round 2\n")
    assert "**Outcome:** approved" in page
    assert "**Tests:** passed (artifacts/test-r2.txt)" in page
    assert "**Branch:** floop/LIB-1-x" in page
    assert " Foo.java | 3 ++-" in page
    assert "Added the count command." in page


def test_disputes_are_shown_first_then_open():
    page = render.render_review(state())
    assert page.index("F2") < page.index("F3") < page.index("F1")
    assert "**Open disputes:** 1" in page
    assert "matches style" in page and "still unclear" in page


def test_assumptions_listed_per_agent_and_round():
    page = render.render_review(state())
    assert "- implementer, round 1: dates are ISO" in page
    assert "reviewer, round 1" not in page


def test_blocked_page_shows_the_question():
    page = render.render_review(state(blocked="Which date format?", verdict=None))
    assert "**Outcome:** blocked" in page
    assert "Which date format?" in page


def test_failed_tests_and_round_limit():
    page = render.render_review(state(test_passed=False, verdict="revise", rounds_since_reset=3))
    assert "**Outcome:** round limit reached" in page
    assert "**Tests:** FAILED" in page


def test_empty_ledger():
    assert "No findings." in render.render_review(state(ledger=[]))


def test_tests_not_run_when_blocked():
    page = render.render_review(state(blocked="q?", test_passed=None, test_artifact=None))
    assert "**Tests:** not run" in page


def test_findings_sorted_by_number():
    many = [
        {
            "id": f"F{n}",
            "round": 1,
            "severity": "blocking",
            "text": f"t{n}",
            "status": "open",
            "argument": "",
            "reason": "",
        }
        for n in (10, 2, 1)
    ]
    page = render.render_review(state(ledger=many))
    assert page.index("**F1**") < page.index("**F2**") < page.index("**F10**")


def test_blocked_round_has_no_stale_diff():
    page = render.render_review(state(blocked="q?", diff_stat=None))
    assert "Not reviewed this round." in page
    assert "Foo.java" not in page


def test_plan_review_page_lists_the_verdict_and_findings():
    page = render.render_plan_review(
        "floop-7",
        2,
        {"verdict": "revise", "findings": [{"severity": "blocking", "text": "No e2e test."}]},
    )
    assert page.startswith("# floop-7: plan review after plan round 2\n")
    assert "**Verdict:** revise" in page
    assert "- [blocking] No e2e test." in page


def test_plan_review_page_without_findings():
    page = render.render_plan_review("floop-7", 1, {"verdict": "approve", "findings": []})
    assert "No findings." in page
