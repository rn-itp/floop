# ABOUTME: Unit tests for floop-dev routing: vplan errors and plan reviews go back to the planner
# ABOUTME: a limited number of times, the gate answers, and the implement/review loop.
import pytest
from langgraph.graph import END

from ..flow_support import flow_module

pytestmark = pytest.mark.unit

routes = flow_module("routes", "floop_dev")


@pytest.mark.parametrize(
    ("errors", "tries", "nxt"),
    [("", 0, "plan_review"), ("bad tag", 1, "planner"), ("bad tag", 2, "planner"),
     ("bad tag", 3, "plan_review")],
)  # fmt: skip
def test_vplan_errors_go_back_to_the_planner_twice(errors, tries, nxt):
    assert routes.after_plan_check({"plan_errors": errors, "plan_check_tries": tries}) == nxt


@pytest.mark.parametrize(
    ("verdict", "rounds", "nxt"),
    [("approve", 1, "plan_render"), ("revise", 1, "planner"), ("revise", 2, "planner"),
     ("revise", 3, "plan_render")],
)  # fmt: skip
def test_plan_review_sends_the_plan_back_twice(verdict, rounds, nxt):
    state = {"plan_verdict": verdict, "plan_review_rounds": rounds}
    assert routes.after_plan_review(state) == nxt


@pytest.mark.parametrize(
    ("decision", "nxt"), [("approve", "implement"), ("iterate", "planner"), ("abort", END)]
)
def test_after_plan_gate(decision, nxt):
    assert routes.after_plan_gate({"decision": decision}) == nxt


def test_plan_iterate_gives_the_planner_the_note_and_fresh_limits():
    update = routes.on_plan_answer({"decision": "iterate", "note": "smaller"})
    assert update == {
        "decision": "iterate", "note": "smaller", "plan_check_tries": 0, "plan_review_rounds": 0,
    }  # fmt: skip


def test_plan_approve_has_no_note_and_abort_keeps_its_note():
    assert routes.on_plan_answer({"decision": "approve"})["note"] == ""
    assert routes.on_plan_answer({"decision": "abort", "note": "why"})["note"] == "why"


def test_loop_routes():
    assert routes.after_implement({"blocked": "why?"}) == "implementer_compact"
    assert routes.after_implement({"blocked": None}) == "verify"
    assert routes.after_review({"verdict": "approve", "rounds_since_reset": 1}, 3) == (
        "implementer_compact"
    )
    assert routes.after_review({"verdict": "revise", "rounds_since_reset": 3}, 3) == (
        "implementer_compact"
    )
    assert routes.after_review({"verdict": "revise", "rounds_since_reset": 1}, 3) == "implement"


@pytest.mark.parametrize(
    ("decision", "nxt"), [("approve", "finish"), ("iterate", "implement"), ("abort", END)]
)
def test_after_code_gate(decision, nxt):
    assert routes.after_human({"decision": decision}) == nxt


def test_iterate_gives_the_loop_fresh_rounds():
    update = routes.on_human_answer({}, {"decision": "iterate", "note": "n"})
    assert update == {"decision": "iterate", "note": "n", "rounds_since_reset": 0}


def test_human_approve_has_no_note_and_abort_keeps_its_note():
    assert routes.on_human_answer({}, {"decision": "approve"}) == {
        "decision": "approve",
        "note": "",
    }
    assert routes.on_human_answer({}, {"decision": "abort", "note": "why"})["note"] == "why"


@pytest.mark.parametrize(
    ("role", "session", "compacted", "prompt"),
    [("planner", None, False, "prompts/planner.md"),
     ("planner", "s1", True, "prompts/planner.md"),
     ("planner", "s1", False, "prompts/planner_resume.md"),
     ("implementer", "s1", False, "prompts/implementer_resume.md")],
)  # fmt: skip
def test_prompt_for_session(role, session, compacted, prompt):
    assert routes.prompt_for(role, session, compacted) == prompt


def test_finish_with_conflicts_goes_to_the_implementer():
    assert routes.after_finish({"conflicts": ["a.txt"]}) == "implement"
    assert routes.after_finish({"conflicts": []}) == "push"


def test_a_clean_finish_after_a_conflict_loop_goes_to_push():
    state = {"conflicts": ["a.txt"]} | {"squashed": "abc", "conflicts": []}
    assert routes.after_finish(state) == "push"


def test_conflict_update_asks_for_a_merge_and_resets_the_loop():
    update = routes.conflict_update("main", ["a.txt", "b/c.txt"])
    assert "git merge origin/main" in update["note"]
    assert "a.txt" in update["note"] and "b/c.txt" in update["note"]
    assert update["rounds_since_reset"] == 0
    assert update["decision"] == ""
