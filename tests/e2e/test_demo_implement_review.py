# ABOUTME: The milestone 3 check: implement-review on a fresh copy of the demo Java project, on
# ABOUTME: Haiku: to the human check, back to the implementer with a note, then approved.
import subprocess

import pytest

from ..conftest import REPO

pytestmark = pytest.mark.demo

PLAN = """# LIB-1: count a member's active loans

Add a CLI command `count <memberId>` to `LibraryCli` that prints `COUNT <n>`, where `<n>` is the
number of active loans of that member (`COUNT 0` when there are none).

- Add an end-to-end test in `LibraryCliEndToEndTest` that drives the new command.
- Update the ABOUTME comment of `LibraryCli` to list the new command.
"""
NOTE = "Also print ERROR unknown member <id> for count on a member that does not exist."


def run_id_of(result) -> str:
    first = result.stdout.splitlines()[0]
    assert first.startswith("run ")
    return first.split()[1]


def git(repo, *args) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout


def test_demo_project_review_loop(ff, ff_home, tmp_path):
    project = tmp_path / "ff-demo"
    subprocess.run(
        [str(REPO / "scripts" / "demo_reset.sh"), str(project)], check=True, capture_output=True
    )
    plan = tmp_path / "plan.mdx"
    plan.write_text(PLAN)
    artifacts = None

    first = ff(
        "run",
        "implement-review",
        "--project",
        str(project),
        "--plan",
        str(plan),
        "--key",
        "LIB-1",
        "--max-rounds",
        "1",
        timeout=900,
    )
    run_id = run_id_of(first)
    artifacts = ff_home / "runs" / run_id / "artifacts"
    assert "gate: LIB-1 round 1:" in first.stdout
    assert (artifacts / "review-r1.md").exists()

    second = ff("respond", run_id, "--set", "decision=reject", "--set", f"note={NOTE}", timeout=900)
    assert "gate: LIB-1 round 2:" in second.stdout
    assert (artifacts / "review-r2.md").exists()
    prompts = sorted((ff_home / "runs" / run_id / "calls").glob("*-implement-r2.prompt.md"))
    assert prompts and NOTE in prompts[0].read_text()

    branch = git(project / ".worktrees" / run_id, "branch", "--show-current").strip()
    done = ff("respond", run_id, "--set", "decision=approve", timeout=120)
    assert f"run {run_id} done" in done.stdout
    assert not (project / ".worktrees" / run_id).exists()
    assert (
        git(project, "log", "--format=%s", f"main..{branch}").splitlines()[-1] == "LIB-1: round 1"
    )
