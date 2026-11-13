# ABOUTME: Unit tests for the pure decisions of `flow-factory delete`: which statuses need --force
# ABOUTME: and which answers confirm.
import pytest

from flow_factory.deletion import is_yes, needs_force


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
