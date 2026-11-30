# ABOUTME: Unit tests for the pure decisions of `floop delete`: which statuses need --force
# ABOUTME: and which answers confirm, how an age is parsed, which runs an age or ids select.
from pathlib import Path

import pytest

from floop.db import RunRow
from floop.deletion import (
    DeleteRefused,
    is_yes,
    needs_force,
    parse_age,
    pick_by_id,
    sandboxes_to_remove,
    select_older_than,
)
from floop.run_status import StatusRow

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


def row(run_id, status, updated_at):
    return StatusRow(run_id, "toy", status, updated_at, "", "")


ALL = [row(s, s, 0.0) for s in ("done", "failed", "dead", "waiting", "running")]


def test_only_done_runs_are_selected_by_default():
    assert [r.run_id for r in select_older_than(ALL, 100, 10, False)] == ["done"]


def test_include_failed_adds_failed_and_dead_but_never_waiting_or_running():
    picked = select_older_than(ALL, 100, 10, True)
    assert [r.run_id for r in picked] == ["done", "failed", "dead"]


def test_age_boundary_is_strictly_older():
    rows = [row("old", "done", 89.0), row("exact", "done", 90.0), row("new", "done", 95.0)]
    assert [r.run_id for r in select_older_than(rows, 100, 10, False)] == ["old"]


def run(run_id, status):
    return RunRow(run_id, "toy", Path("/f"), "h", "{}", status, None, None, 0.0, 0.0, None)


RUNS = {r.id: r for r in (run("a", "done"), run("b", "waiting"), run("c", "running"))}


def status_of(r):
    return r.status


def test_ids_pick_their_runs_once_in_the_order_given():
    picked = pick_by_id(RUNS, ["b", "a", "b"], status_of, force=False)
    assert [r.id for r in picked] == ["b", "a"]


def test_unknown_ids_refuse_everything_and_name_each():
    with pytest.raises(DeleteRefused, match="no run x; no run y"):
        pick_by_id(RUNS, ["a", "x", "y"], status_of, force=False)


def test_a_running_run_refuses_everything_without_force():
    with pytest.raises(DeleteRefused, match="run c is running; stop it first, or use --force"):
        pick_by_id(RUNS, ["a", "c"], status_of, force=False)
    assert [r.id for r in pick_by_id(RUNS, ["a", "c"], status_of, force=True)] == ["a", "c"]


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
