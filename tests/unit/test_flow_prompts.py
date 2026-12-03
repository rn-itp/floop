# ABOUTME: Unit tests that every prompt file a bundled flow names renders with the inputs the flow
# ABOUTME: gives it, so a misspelled or unused placeholder fails here and not at the agent call.
import pytest

from floop.agents.profile import render_prompt
from tests.conftest import EXAMPLES, REPO, TEST_FLOWS

pytestmark = pytest.mark.unit

PROMPTS = EXAMPLES / "implement_review" / "prompts"
TASK = ["key", "round", "worktree", "findings", "note", "test_cmd"]


def fill(name: str, names: list[str]) -> str:
    return render_prompt((PROMPTS / name).read_text(), {n: f"<{n}>" for n in names})


def test_implementer_prompt_renders_with_the_flows_inputs():
    assert "<plan>" in fill("implementer.md", [*TASK, "plan"])


def test_implementer_follow_up_renders_without_the_plan():
    assert fill("implementer_resume.md", TASK).startswith("Round <round> for ticket <key>.")


def test_reviewer_prompt_renders_with_the_flows_inputs():
    names = "key round worktree base_sha plan diff test_cmd tests ledger".split()
    assert "<diff>" in fill("reviewer.md", names)


def test_release_notes_prompts_render():
    folder = REPO / "docs" / "examples" / "flows" / "release_notes" / "prompts"
    assert render_prompt((folder / "writer.md").read_text(), {"log": "l", "audience": "a"})
    assert render_prompt((folder / "writer_revise.md").read_text(), {"note": "n"})


def test_toy_agent_prompt_renders():
    text = (TEST_FLOWS / "toy_agent" / "prompts" / "echo.md").read_text()
    assert render_prompt(text, {"word": "w"})
