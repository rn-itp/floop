# ABOUTME: Integration test for nested_git_dirs on real `git init` repos: repos in a folder of
# ABOUTME: repos and repos nested inside a repo are found; the workspace's own .git is not.
import subprocess

import pytest

from floop.sbx import nested_git_dirs

pytestmark = pytest.mark.integration


def test_nested_repos_on_real_git_init(tmp_path):
    parent = tmp_path / "parent"
    (parent / "plain").mkdir(parents=True)
    assert nested_git_dirs(parent) == []
    subprocess.run(["git", "init", "-q", str(parent / "repo")], check=True)
    assert nested_git_dirs(parent) == [parent / "repo" / ".git"]
    # A repo of its own still has the nested repo: its hooks and config are not protected.
    subprocess.run(["git", "init", "-q", str(parent)], check=True)
    assert nested_git_dirs(parent) == [parent / "repo" / ".git"]
