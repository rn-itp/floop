# ABOUTME: Unit tests for the pid-reuse guard of kill_leftover_agent: a live pid is only our agent
# ABOUTME: when it is a claude group leader that started around the call's start.
import pytest

from floop.agents.runner import is_leftover_agent

pytestmark = pytest.mark.unit

T = 1_000_000.0


def test_a_claude_leader_started_with_the_call_is_ours():
    assert is_leftover_agent("claude -p --model haiku", True, T + 1, T)


def test_ps_rounding_allows_a_start_slightly_before_the_call():
    assert is_leftover_agent("claude -p", True, T - 2, T)
    assert not is_leftover_agent("claude -p", True, T - 3, T)


def test_a_claude_started_long_after_the_call_is_not_ours():
    assert is_leftover_agent("claude -p", True, T + 30, T)
    assert not is_leftover_agent("claude", True, T + 31, T)
    assert not is_leftover_agent("claude", True, T + 3600, T)


def test_other_commands_and_non_leaders_are_not_ours():
    assert not is_leftover_agent("vim notes.md", True, T + 1, T)
    assert not is_leftover_agent("claude -p", False, T + 1, T)
