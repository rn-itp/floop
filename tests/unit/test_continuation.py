# ABOUTME: Unit tests for which session an agent call continues after an interruption: the
# ABOUTME: newest interrupted call with real work, skipping continuations that never got going.
from types import SimpleNamespace

import pytest

from flow_factory.agents.runner import session_to_continue

pytestmark = pytest.mark.unit


def call(status, session="s1", last_event="Bash: mvn test"):
    return SimpleNamespace(status=status, session_id=session, last_event=last_event)


def test_nothing_to_continue_without_calls():
    assert session_to_continue([]) is None


def test_newest_done_call_means_start_normally():
    assert session_to_continue([call("interrupted"), call("done")]) is None


def test_failed_call_means_start_normally():
    assert session_to_continue([call("failed")]) is None


def test_interrupted_call_with_work_is_continued():
    assert session_to_continue([call("done", "s0"), call("interrupted", "s1")]) == "s1"


@pytest.mark.parametrize("last_event", [None, "started"])
def test_interrupted_call_without_work_starts_over(last_event):
    assert session_to_continue([call("interrupted", last_event=last_event)]) is None


def test_continuation_killed_before_any_event_still_continues_the_original():
    rows = [call("interrupted", "s1"), call("interrupted", "s1", last_event=None)]
    assert session_to_continue(rows) == "s1"


def test_stops_at_the_last_finished_call():
    rows = [call("interrupted", "old"), call("done", "s0"), call("interrupted", last_event=None)]
    assert session_to_continue(rows) is None
