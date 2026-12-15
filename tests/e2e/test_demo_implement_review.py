# ABOUTME: implement-review on a fresh copy of the demo Java project, in Docker Sandboxes on Haiku:
# ABOUTME: to the human check, back to the implementer with a note, then approved.
import subprocess

import pytest

from ..conftest import EXAMPLES, REPO, only_flows
from ..sbx_support import (
    project_template_toml,
    remove_sandboxes_mounting,
    sandboxes_mounting,
    sbx_isolation_toml,
)
from .cli_support import run_id_of

pytestmark = [pytest.mark.e2e, pytest.mark.demo, pytest.mark.sbx]

PLAN = """# LIB-1: count a member's active loans

Add a CLI command `count <memberId>` to `LibraryCli` that prints `COUNT <n>`, where `<n>` is the
number of active loans of that member (`COUNT 0` when there are none).

- Add an end-to-end test in `LibraryCliEndToEndTest` that drives the new command.
- Update the ABOUTME comment of `LibraryCli` to list the new command.
"""
NOTE = "Also print ERROR unknown member <id> for count on a member that does not exist."


def git(repo, *args) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def in_sbx(ff_home, tmp_path):
    """Every isolation profile runs in sbx; min_executor refuses anything weaker."""
    only_flows(ff_home, EXAMPLES)
    (ff_home / "config.toml").write_text(
        'opener = "true"\n'
        'model_override = "haiku"\n'
        + sbx_isolation_toml()
        # The demo is a Java project: its sandboxes come from the Java template.
        + project_template_toml(tmp_path / "floop-demo")
    )
    yield
    remove_sandboxes_mounting(tmp_path)


def test_demo_project_review_loop(ff, ff_home, tmp_path, in_sbx):
    project = tmp_path / "floop-demo"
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
        "--test-cmd",
        "mvn -B -q test",
        "--max-rounds",
        "1",
        timeout=900,
    )
    run_id = run_id_of(first)
    artifacts = ff_home / "runs" / run_id / "artifacts"
    assert "gate: LIB-1 round 1:" in first.stdout
    assert (artifacts / "review-r1.md").exists()
    # The implementer (readwrite) and the reviewer (readonly) each had their own sandbox.
    names = sandboxes_mounting(tmp_path)
    assert len(names) == 2 and any(n.endswith("-workspace-readonly") for n in names)
    # Maven ran inside the sandbox: every JVM there reports the sbx proxy settings.
    assert "proxyHost=gateway.docker.internal" in (artifacts / "test-r1.txt").read_text()

    second = ff("respond", run_id, "--set", "decision=reject", "--set", f"note={NOTE}", timeout=900)
    assert "gate: LIB-1 round 2:" in second.stdout
    assert (artifacts / "review-r2.md").exists()
    prompts = sorted((ff_home / "runs" / run_id / "calls").glob("*-implement-r2.prompt.md"))
    assert prompts and NOTE in prompts[0].read_text()
    # Round 2 resumes the implementer's session: the short follow-up, not the full task.
    assert prompts[0].read_text().startswith("Round 2 for ticket LIB-1.")

    branch = git(project / ".worktrees" / run_id, "branch", "--show-current").strip()
    done = ff("respond", run_id, "--set", "decision=approve", timeout=120)
    assert f"run {run_id} done" in done.stdout
    assert not (project / ".worktrees" / run_id).exists()
    assert (
        git(project, "log", "--format=%s", f"main..{branch}").splitlines()[-1] == "LIB-1: round 1"
    )
