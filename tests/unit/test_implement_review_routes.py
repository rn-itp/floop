# ABOUTME: Unit tests for the implement-review routing functions: blocked, approve, the round
# ABOUTME: limit, a human reject resetting the limit, and the outcome shown on the review page.
import pytest
from langgraph.graph import END

from ..flow_support import flow_module

pytestmark = pytest.mark.unit

routes = flow_module("routes")


def test_blocked_implementer_goes_straight_to_the_gate():
    assert routes.after_implement({"blocked": "Which date format?"}) == "compact"
    assert routes.after_implement({"blocked": None}) == "verify"


def test_approve_goes_to_the_gate():
    assert routes.after_review({"verdict": "approve", "rounds_since_reset": 1}, 3) == "compact"


def test_revise_loops_until_the_round_limit():
    assert routes.after_review({"verdict": "revise", "rounds_since_reset": 2}, 3) == "implement"
    assert routes.after_review({"verdict": "revise", "rounds_since_reset": 3}, 3) == "compact"


def test_human_answers():
    assert routes.after_human({"decision": "approve"}) == "finish"
    assert routes.after_human({"decision": "reject"}) == "implement"
    assert routes.after_human({"decision": "abort"}) == END


def test_reject_resets_the_round_limit():
    state = {"round": 3, "rounds_since_reset": 3}
    assert routes.on_human_answer(state, {"decision": "reject", "note": "add a test"}) == {
        "decision": "reject",
        "note": "add a test",
        "rounds_since_reset": 0,
    }
    after_two_more = {"verdict": "revise", "rounds_since_reset": 2}
    assert routes.after_review(after_two_more, 3) == "implement"


def test_approve_and_abort_keep_the_counter():
    state = {"rounds_since_reset": 2}
    assert routes.on_human_answer(state, {"decision": "approve", "note": ""}) == {
        "decision": "approve",
        "note": "",
    }


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ({"blocked": "q?", "verdict": None, "rounds_since_reset": 1}, "blocked"),
        ({"blocked": None, "verdict": "approve", "rounds_since_reset": 3}, "approved"),
        ({"blocked": None, "verdict": "revise", "rounds_since_reset": 3}, "round limit reached"),
    ],
)
def test_outcome(state, expected):
    assert routes.outcome(state) == expected


@pytest.mark.parametrize(
    ("session_id", "compacted", "prompt"),
    [
        (None, False, "prompts/implementer.md"),
        ("s-1", False, "prompts/implementer_resume.md"),
        ("s-1", True, "prompts/implementer.md"),
    ],
)
def test_implementer_prompt_is_full_for_a_new_or_compacted_session(session_id, compacted, prompt):
    assert routes.implementer_prompt(session_id, compacted) == prompt
