# ABOUTME: Integration tests for protected_git_paths, on real folders: which parts of a
# ABOUTME: workspace's .git a read-write sandbox mounts read-only (no sbx needed).
import subprocess

import pytest

from flow_factory.sbx import protected_git_paths

pytestmark = pytest.mark.integration


def test_repository_gives_hooks_and_config_and_creates_a_missing_hooks_folder(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    hooks = tmp_path / ".git" / "hooks"
    for child in hooks.iterdir():
        child.unlink()
    hooks.rmdir()
    assert protected_git_paths(tmp_path) == [hooks, tmp_path / ".git" / "config"]
    assert hooks.is_dir()
    assert (tmp_path / ".git" / "config").is_file()


def test_plain_folder_gives_nothing(tmp_path):
    assert protected_git_paths(tmp_path) == []
    assert not (tmp_path / ".git").exists()


def test_git_file_of_a_linked_worktree_gives_nothing(tmp_path):
    main = tmp_path / "main"
    subprocess.run(["git", "init", "-q", str(main)], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(main),
            "-c",
            "user.name=a",
            "-c",
            "user.email=a@b",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "x",
        ],
        check=True,
    )
    linked = tmp_path / "linked"
    subprocess.run(["git", "-C", str(main), "worktree", "add", "-q", str(linked)], check=True)
    assert (linked / ".git").is_file()
    assert protected_git_paths(linked) == []
