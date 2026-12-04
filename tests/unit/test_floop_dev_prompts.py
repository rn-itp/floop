# ABOUTME: Unit tests that floop-dev's prompts render with the inputs the flow gives each call and
# ABOUTME: carry the writing rule, and that its agent profiles load (plan reviewer on Opus, …).
import pytest

from floop.agents.profile import load_profile, render_prompt
from tests.conftest import DEV

pytestmark = pytest.mark.unit

FLOW = DEV / "floop_dev"
PLANNER = ["key", "worktree", "note"]
IMPLEMENTER = ["key", "round", "worktree", "findings", "note", "test_cmd"]


def fill(name: str, names: list[str]) -> str:
    text = (FLOW / "prompts" / name).read_text()
    return render_prompt(text, {n: f"<{n}>" for n in names})


FIRST_PROMPTS = ["planner.md", "plan_reviewer.md", "implementer.md", "reviewer.md", "pr_writer.md"]
RESUME_PROMPTS = ["planner_resume.md", "implementer_resume.md"]


def words(name: str) -> str:
    return " ".join((FLOW / "prompts" / name).read_text().split())


@pytest.mark.parametrize("name", FIRST_PROMPTS)
def test_first_prompts_carry_the_writing_rule(name):
    text = words(name)
    assert "Write so the human understands it at a glance. Brevity first" in text
    assert "ASD-STE100 Simplified Technical English as a guide" in text


@pytest.mark.parametrize("name", RESUME_PROMPTS)
def test_resume_prompts_keep_the_writing_rules(name):
    assert "the same writing rules" in words(name)


def test_planner_prompts_render():
    assert "<issue>" in fill("planner.md", [*PLANNER, "issue", "description"])
    assert "<note>" in fill("planner_resume.md", PLANNER)


def test_plan_reviewer_prompt_renders():
    page = fill("plan_reviewer.md", ["key", "worktree", "issue", "description", "plan"])
    assert "<plan>" in page


def test_implementer_prompts_render():
    assert "<plan>" in fill("implementer.md", [*IMPLEMENTER, "issue", "plan"])
    assert "<findings>" in fill("implementer_resume.md", IMPLEMENTER)


def test_reviewer_prompt_renders():
    names = "key round worktree base_sha issue plan diff test_cmd tests ledger".split()
    assert "<diff>" in fill("reviewer.md", names)


def test_pr_writer_prompt_renders_and_the_role_has_no_tools():
    assert "<data>" in fill("pr_writer.md", ["data"])
    profile = load_profile(FLOW, "pr_writer")
    assert profile.model == "haiku"
    assert profile.tools.allow == []


@pytest.mark.parametrize(
    "role", ["planner", "plan_reviewer", "implementer", "reviewer", "pr_writer"]
)
def test_profiles_load(role):
    assert load_profile(FLOW, role)


def test_plan_reviewer_runs_on_opus_read_only():
    profile = load_profile(FLOW, "plan_reviewer")
    assert profile.model == "opus"
    assert profile.isolation == "workspace-readonly"


def test_reviewer_can_search_the_code_read_only():
    profile = load_profile(FLOW, "reviewer")
    assert "Bash" in profile.tools.allow
    assert profile.isolation == "workspace-readonly"
