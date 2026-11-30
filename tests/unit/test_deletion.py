# ABOUTME: Unit tests for the pure decisions of `floop delete`: which statuses need --force
# ABOUTME: and which answers confirm, how an age is parsed, which runs an age or ids select.
from pathlib import Path

import pytest

from floop.db import RunRow
from floop.deletion import (
    DeleteRefused,
    check_selectors,
    confirm_question,
    is_yes,
    needs_force,
    parse_age,
    pick_by_id,
    plan_sandboxes,
    sandboxes_to_remove,
    select_older_than,
)

pytestmark = pytest.mark.unit

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("status", ["waiting", "done", "failed", "dead"])
def test_only_a_running_run_needs_force(status):
    assert not needs_force(status)


def test_running_needs_force():
    assert needs_force("running")


@pytest.mark.parametrize("answer", ["y", "Y", "yes", " YES \n"])
def test_yes_answers_confirm(answer):
    assert is_yes(answer)


@pytest.mark.parametrize("answer", ["", "n", "no", "yep", "ye"])
def test_anything_else_aborts(answer):
    assert not is_yes(answer)


@pytest.mark.parametrize(
    "text,seconds", [("30d", 30 * 86400), ("12h", 43200), ("45m", 2700), ("0m", 0)]
)
def test_valid_ages(text, seconds):
    assert parse_age(text) == seconds


@pytest.mark.parametrize("text", ["", "30", "d", "1.5d", "-3d", "3w", "30 d", "d30", "+3d", "3dd"])
def test_invalid_ages_name_the_accepted_forms(text):
    with pytest.raises(ValueError, match="30d, 12h or 45m"):
        parse_age(text)


def run(run_id, status, updated_at=0.0):
    return RunRow(run_id, "toy", Path("/f"), "h", "{}", status, None, None, 0.0, updated_at, None)


def status_of(r):
    return r.status


ALL = [run(s, s) for s in ("done", "failed", "dead", "waiting", "running")]


def test_only_done_runs_are_selected_by_default():
    assert [r.id for r in select_older_than(ALL, status_of, 100, 10, False)] == ["done"]


def test_include_failed_adds_failed_and_dead_but_never_waiting_or_running():
    picked = select_older_than(ALL, status_of, 100, 10, True)
    assert [r.id for r in picked] == ["done", "failed", "dead"]


def test_age_boundary_is_strictly_older():
    runs = [run("old", "done", 89.0), run("exact", "done", 90.0), run("new", "done", 95.0)]
    assert [r.id for r in select_older_than(runs, status_of, 100, 10, False)] == ["old"]


def test_age_selection_uses_the_displayed_status():
    picked = select_older_than([run("r", "running")], lambda r: "dead", 100, 10, True)
    assert [r.id for r in picked] == ["r"]


RUNS = {r.id: r for r in (run("a", "done"), run("b", "waiting"), run("c", "running"))}


def found(*refs):
    """(ref, run) pairs as the CLI resolves them; a ref with no run is unknown."""
    return [(ref, RUNS.get(ref)) for ref in refs]


def test_ids_pick_their_runs_once_in_the_order_given():
    picked = pick_by_id(found("b", "a", "b"), status_of, force=False)
    assert [r.id for r in picked] == ["b", "a"]


def test_an_id_and_an_alias_of_one_run_pick_it_once():
    picked = pick_by_id([("b", RUNS["b"]), ("bee", RUNS["b"])], status_of, force=False)
    assert [r.id for r in picked] == ["b"]


def test_unknown_ids_refuse_everything_and_name_each():
    with pytest.raises(DeleteRefused, match="no run x; no run y"):
        pick_by_id(found("a", "x", "y"), status_of, force=False)


def test_a_running_run_refuses_everything_without_force():
    with pytest.raises(DeleteRefused, match="run c is running; stop it first, or use --force"):
        pick_by_id(found("a", "c"), status_of, force=False)
    assert [r.id for r in pick_by_id(found("a", "c"), status_of, force=True)] == ["a", "c"]


OWNED = ["floop-a", "floop-b", "floop-c"]


def test_unused_owned_sandboxes_are_all_selected_without_deleted_rows():
    assert sandboxes_to_remove(OWNED, [("r1", "floop-a")]) == ["floop-b", "floop-c"]


def test_no_rows_at_all_means_all_owned_are_unused():
    assert sandboxes_to_remove(OWNED, []) == OWNED


def test_a_sandbox_used_by_a_remaining_run_stays():
    assert (
        sandboxes_to_remove(OWNED, [("r1", "floop-a"), ("r2", "floop-b")], [("r3", "floop-a")])
        == []
    )


def test_a_run_delete_selects_only_the_deleted_runs_sandboxes():
    rows = sandboxes_to_remove(OWNED, [("r1", "floop-c")], [("r2", "floop-a"), ("r2", "floop-c")])
    assert rows == ["floop-a"]


def test_an_old_sandbox_without_rows_is_not_touched_by_a_run_delete():
    assert sandboxes_to_remove(OWNED, [], [("r2", "floop-a")]) == ["floop-a"]


def test_names_that_are_not_owned_are_never_selected():
    assert sandboxes_to_remove(["floop-a"], [], [("r", "floop-a"), ("r", "af-agents")]) == [
        "floop-a"
    ]
    assert sandboxes_to_remove([], [], [("r", "floop-a")]) == []


def test_two_deleted_runs_sharing_a_sandbox_select_it_once():
    assert sandboxes_to_remove(["floop-a"], [], [("r1", "floop-a"), ("r2", "floop-a")]) == [
        "floop-a"
    ]


def test_an_empty_deleted_set_selects_nothing():
    assert sandboxes_to_remove(OWNED, [], []) == []


def test_a_run_delete_plans_the_deleted_runs_unused_sandboxes():
    rows = [("r1", "floop-a"), ("r2", "floop-a"), ("r2", "floop-b"), ("r3", "floop-c")]
    plan = plan_sandboxes(OWNED, rows, ["r2"], every_unused=False)
    assert plan.to_remove == ["floop-b"]
    assert plan.candidates == [("r2", "floop-a"), ("r2", "floop-b")]


def test_every_unused_plans_all_unused_sandboxes_and_has_no_candidates():
    plan = plan_sandboxes(OWNED, [("r1", "floop-a"), ("r2", "floop-b")], ["r2"], every_unused=True)
    assert plan.to_remove == ["floop-b", "floop-c"]
    assert plan.candidates is None


def test_after_the_runs_are_gone_the_plan_is_checked_again():
    plan = plan_sandboxes(OWNED, [("r2", "floop-a"), ("r2", "floop-b")], ["r2"], False)
    # A new run started on floop-a meanwhile: only floop-b is still unused.
    assert sandboxes_to_remove(OWNED, [("r9", "floop-a")], plan.candidates) == ["floop-b"]


@pytest.mark.parametrize(
    "runs,sandboxes,question",
    [
        (1, 0, "delete this run? [y/N]"),
        (3, 0, "delete these 3 runs? [y/N]"),
        (2, 1, "delete 2 run(s) and 1 sandbox(es)? [y/N]"),
        (0, 1, "remove this sandbox? [y/N]"),
        (0, 2, "remove these 2 sandboxes? [y/N]"),
    ],
)
def test_the_confirmation_question_names_what_goes(runs, sandboxes, question):
    assert confirm_question(runs, sandboxes) == question


@pytest.mark.parametrize(
    "run_ids,older_than,include_failed,sandboxes,message",
    [
        ([], None, True, False, "--include-failed needs --older-than"),
        (["x"], None, True, False, "--include-failed needs --older-than"),
        (["x"], "30d", False, False, "give run ids or --older-than, not both"),
        (["x"], "30d", False, True, "give run ids or --older-than, not both"),
        ([], None, False, False, "give run ids, --older-than or --sandboxes"),
        ([], "soon", False, False, "30d, 12h or 45m"),
    ],
)
def test_bad_selectors_are_refused(run_ids, older_than, include_failed, sandboxes, message):
    with pytest.raises(ValueError, match=message):
        check_selectors(run_ids, older_than, include_failed, sandboxes)


@pytest.mark.parametrize(
    "run_ids,older_than,sandboxes,age",
    [(["x"], None, False, None), ([], "2h", False, 7200), ([], None, True, None)],
)
def test_good_selectors_give_the_age(run_ids, older_than, sandboxes, age):
    assert check_selectors(run_ids, older_than, False, sandboxes) == age
