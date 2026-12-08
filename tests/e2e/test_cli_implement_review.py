# ABOUTME: E2E test of the implement-review flow through the CLI on a tiny scratch git repo
# ABOUTME: (Haiku via model_override, one round): run to the human check, then approve.
import subprocess

import pytest

from .cli_support import run_id_of

pytestmark = pytest.mark.e2e

PLAN = "# Plan\n\nCreate a file `hello.txt` in the repository root containing exactly: hello\n"


def git(repo, *args) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def project(tmp_path):
    repo = tmp_path / "project"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.name", "t")
    git(repo, "config", "user.email", "t@t")
    (repo / "README.md").write_text("A scratch repo.\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    return repo


def test_graph_lists_the_loop(ff):
    edges = ff("graph", "implement-review").stdout
    assert "update_ledger -> compact | implement" in edges
    assert "compact -> render" in edges
    assert "human_check -> __end__ | finish | implement" in edges


def test_run_to_human_check_then_approve(ff, ff_home, project, tmp_path, monkeypatch):
    # The host signs every commit with a gpg that fails: floop must still commit.
    gpg = tmp_path / "bad-gpg.sh"
    gpg.write_text("#!/bin/sh\nexit 1\n")
    gpg.chmod(0o755)
    host_config = ff_home / "host.gitconfig"
    host_config.write_text(f"[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = {gpg}\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(host_config))
    plan = tmp_path / "plan.mdx"
    plan.write_text(PLAN)
    result = ff(
        "run",
        "implement-review",
        "--project",
        str(project),
        "--plan",
        str(plan),
        "--key",
        "K-1",
        "--test-cmd",
        "test -f hello.txt",
        "--max-rounds",
        "1",
        timeout=600,
    )
    run_id = run_id_of(result)
    assert "gate: K-1 round 1:" in result.stdout
    page = ff_home / "runs" / run_id / "artifacts" / "review-r1.md"
    assert page.exists()
    assert "# K-1: review after round 1" in page.read_text()

    worktree = project / ".worktrees" / run_id
    branch = git(worktree, "branch", "--show-current").strip()
    assert branch.startswith("floop/K-1-")
    assert git(project, "log", "-1", "--format=%s", branch).strip() == "K-1: round 1"
    assert git(project, "show", f"{branch}:hello.txt").strip() == "hello"

    done = ff("respond", run_id, "--set", "decision=approve", timeout=120)
    assert f"run {run_id} done" in done.stdout
    assert not worktree.exists()
    assert git(project, "branch", "--list", branch).strip()
    assert git(project, "status", "--porcelain") == ""
