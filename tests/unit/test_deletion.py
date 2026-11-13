# ABOUTME: Unit tests for the pure decisions of `flow-factory delete`: which statuses need --force
# ABOUTME: and which answers confirm, how an age is parsed and which runs an age selects.
import pytest

from flow_factory.deletion import is_yes, needs_force, parse_age, select_older_than
from flow_factory.run_status import StatusRow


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
