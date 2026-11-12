# ABOUTME: Integration tests for git through an executor on a real temp repo: repo hooks and
# ABOUTME: fsmonitor never run, failures raise GitError with git's message.
import subprocess

import pytest

from flow_factory.executor import LocalExecutor
from flow_factory.git import GitError, run_git

pytestmark = pytest.mark.integration


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "t"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.email", "t@t"], check=True)
    return tmp_path


def test_run_git_returns_output(repo):
    (repo / "a.txt").write_text("a")
    run_git(LocalExecutor(), repo, "add", "a.txt")
    run_git(LocalExecutor(), repo, "commit", "-q", "-m", "first")
    assert run_git(LocalExecutor(), repo, "log", "--format=%s").stdout == "first\n"


def test_repo_hooks_never_run(repo):
    marker = repo.parent / "hook-ran"
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)
    (repo / "a.txt").write_text("a")
    run_git(LocalExecutor(), repo, "add", "a.txt")
    run_git(LocalExecutor(), repo, "commit", "-q", "-m", "first")
    assert not marker.exists()


def test_fsmonitor_from_repo_config_never_runs(repo):
    marker = repo.parent / "fsmonitor-ran"
    script = repo.parent / "fsmonitor.sh"
    script.write_text(f"#!/bin/sh\ntouch {marker}\n")
    script.chmod(0o755)
    subprocess.run(["git", "-C", str(repo), "config", "core.fsmonitor", str(script)], check=True)
    run_git(LocalExecutor(), repo, "status")
    assert not marker.exists()


def test_failure_raises_with_git_message(repo):
    with pytest.raises(GitError, match="nope"):
        run_git(LocalExecutor(), repo, "checkout", "nope")


def test_check_false_returns_failure(repo):
    assert run_git(LocalExecutor(), repo, "checkout", "nope", check=False).returncode != 0
