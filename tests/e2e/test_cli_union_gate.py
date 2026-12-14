# ABOUTME: E2E tests for a union gate schema on the toy-union flow: `respond --set` and the
# ABOUTME: interactive prompt accept the chosen decision's fields and refuse everything else.
import re

import pytest

pytestmark = pytest.mark.e2e


@pytest.fixture
def waiting(ff):
    return re.search(r"^run (\S+)", ff("run", "toy-union").stdout, re.M).group(1)


def test_set_answers_with_the_decision_fields(ff, ff_home, waiting):
    out = ff("respond", waiting, "--set", "decision=reject", "--set", "note=x").stdout
    assert "page-r2.html" in out
    note = ff_home / "runs" / waiting / "artifacts" / "reject-r1.txt"
    assert note.read_text() == "note: x\nhint: none"


def test_set_aborts_without_a_note(ff, waiting):
    assert "done" in ff("respond", waiting, "--set", "decision=abort").stdout


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["note=x"], "set decision (approve/reject/abort)"),
        (["decision=foo"], "decision=foo is not one of approve, reject, abort"),
        (["decision=approve", "note=x"], "field 'note' is not for decision=approve"),
        (["decision=reject"], "note is required for decision=reject"),
        (["decision=reject", "note="], "note is required for decision=reject"),
    ],
)
def test_set_refuses_a_bad_answer_and_the_run_keeps_waiting(ff, waiting, args, message):
    sets = [a for pair in args for a in ("--set", pair)]
    result = ff("respond", waiting, *sets, check=False)
    assert result.returncode == 1
    assert message in result.stderr
    again = ff("respond", waiting, "--set", "decision=approve")
    assert "done" in again.stdout


def test_prompt_asks_again_for_the_note_and_uses_the_hint_default(ff, waiting):
    result = ff("respond", waiting, input="reject\n\nshorter\n\n")
    assert result.stdout.count("note (required): ") == 2
    assert "hint [none]: " in result.stdout
    assert "page-r2.html" in result.stdout


def test_prompt_for_approve_does_not_ask_for_a_note(ff, waiting):
    result = ff("respond", waiting, input="approve\n")
    assert "note" not in result.stdout
    assert "done" in result.stdout
