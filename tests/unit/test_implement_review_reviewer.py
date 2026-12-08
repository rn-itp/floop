# ABOUTME: Unit tests for what the implement-review reviewer is shown: the test output excerpt
# ABOUTME: and the reviewer prompt filled with the flow's inputs and its Tests checklist.
import re

import pytest

from floop.agents.profile import load_profile, render_prompt
from tests.conftest import EXAMPLES

from ..flow_support import flow_module

pytestmark = pytest.mark.unit

steps = flow_module("steps")
PROMPT = (EXAMPLES / "implement_review" / "prompts" / "reviewer.md").read_text()


def test_short_output_is_unchanged():
    assert steps.test_excerpt("abc", 10) == "abc"


def test_output_of_exactly_the_limit_is_unchanged():
    text = "x" * 40
    assert steps.test_excerpt(text, 40) == text


def test_long_output_keeps_head_and_tail_with_the_count_left_out():
    text = "".join(chr(97 + i % 26) for i in range(1000))
    out = steps.test_excerpt(text, 100)
    head, marker, tail = out.split("\n", 2)
    assert head == text[:25]
    assert marker == "[… 900 characters left out …]"
    assert tail == text[-75:]


def test_excerpt_is_the_limit_plus_the_marker_line():
    out = steps.test_excerpt("y" * 5000, 200)
    marker = "[… 4800 characters left out …]"
    assert len(out) == 200 + len(marker) + 2


def test_reviewer_prompt_fills_every_placeholder_and_has_the_checklist():
    inputs = {
        name: f"<{name}>"
        for name in (
            "key",
            "round",
            "worktree",
            "base_sha",
            "plan",
            "diff",
            "tests",
            "test_cmd",
            "ledger",
        )
    }
    inputs["test_cmd"] = "pytest tests/unit"
    text = render_prompt(PROMPT, inputs)
    assert not re.search(r"\$\w+", text)
    assert "The flow ran `pytest tests/unit` in the worktree after this round:" in text
    assert "### Tests checklist" in text


def test_reviewer_can_search_the_code_read_only():
    profile = load_profile(EXAMPLES / "implement_review", "reviewer")
    assert "Bash" in profile.tools.allow
    assert profile.isolation == "workspace-readonly"
    assert {"Edit", "Write"} <= set(profile.tools.deny)


def test_reviewer_prompt_lets_it_search_the_code():
    assert "you may only run" not in PROMPT
    assert "git grep" in PROMPT
