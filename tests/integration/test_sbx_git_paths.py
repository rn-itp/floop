# ABOUTME: Integration tests for protected_git_paths, on real folders: which parts of a
# ABOUTME: workspace's .git a read-write sandbox mounts, and the commondir check (no sbx).
import subprocess

import pytest

from floop.executor import ExecutorError, check_no_commondir
from floop.sbx import pinned_git_dir, protected_git_paths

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


def test_a_repository_pins_its_git_folder_and_a_plain_folder_or_git_file_does_not(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path / "repo")], check=True)
    assert pinned_git_dir(tmp_path / "repo") == [tmp_path / "repo" / ".git"]
    (tmp_path / "plain").mkdir()
    assert pinned_git_dir(tmp_path / "plain") == []
    (tmp_path / "linked").mkdir()
    (tmp_path / "linked" / ".git").write_text("gitdir: /elsewhere\n")
    assert pinned_git_dir(tmp_path / "linked") == []


def test_a_commondir_in_a_main_repository_is_refused(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    check_no_commondir(tmp_path)
    # It would point the host's git at another config and hooks.
    (tmp_path / ".git" / "commondir").write_text("/somewhere/else\n")
    with pytest.raises(ExecutorError, match=r"\.git/commondir"):
        check_no_commondir(tmp_path)


def test_no_git_folder_means_no_commondir_to_check(tmp_path):
    check_no_commondir(tmp_path)
    (tmp_path / ".git").write_text("gitdir: /elsewhere\n")
    check_no_commondir(tmp_path)
