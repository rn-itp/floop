# ABOUTME: Integration tests for git through an executor on a real temp repo: repo hooks and
# ABOUTME: fsmonitor never run, failures raise GitError, host_git_config reads only global config.
import subprocess

import pytest

from floop.executor import LocalExecutor
from floop.git import GitError, run_git
from floop.sbx import host_git_config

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


def test_host_git_config_reads_the_global_config_not_the_repos(repo, tmp_path, monkeypatch):
    (tmp_path / "global").write_text("[user]\n\tname = Global Name\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "global"))
    assert host_git_config(repo, "user.name") == "Global Name"
    assert host_git_config(repo, "user.email") is None


@pytest.fixture
def signing_repo(repo):
    """A repo whose config signs everything with a gpg that always fails."""
    gpg = repo.parent / "bad-gpg.sh"
    gpg.write_text("#!/bin/sh\nexit 1\n")
    gpg.chmod(0o755)
    for key, value in (
        ("commit.gpgsign", "true"),
        ("tag.gpgsign", "true"),
        ("gpg.program", str(gpg)),
    ):
        subprocess.run(["git", "-C", str(repo), "config", key, value], check=True)
    return repo


def test_commit_and_tag_are_not_signed_when_the_host_config_signs(signing_repo):
    repo = signing_repo
    (repo / "a.txt").write_text("a")
    run_git(LocalExecutor(), repo, "add", "a.txt")
    run_git(LocalExecutor(), repo, "commit", "-q", "-m", "first")
    run_git(LocalExecutor(), repo, "tag", "-a", "v1", "-m", "v1")
    assert "gpgsig" not in run_git(LocalExecutor(), repo, "cat-file", "-p", "HEAD").stdout
    assert "BEGIN PGP" not in run_git(LocalExecutor(), repo, "cat-file", "-p", "v1").stdout
