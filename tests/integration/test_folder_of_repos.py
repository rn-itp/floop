# ABOUTME: Integration test for is_folder_of_repos on real `git init` repos: a folder whose
# ABOUTME: children are repos is a folder of repos, unless it is a repo itself.
import subprocess

import pytest

from floop.sbx import is_folder_of_repos

pytestmark = pytest.mark.integration


def test_folder_of_repos(tmp_path):
    parent = tmp_path / "parent"
    (parent / "plain").mkdir(parents=True)
    assert not is_folder_of_repos(parent)
    subprocess.run(["git", "init", "-q", str(parent / "repo")], check=True)
    assert is_folder_of_repos(parent)
    # A repo of its own: its children are not the concern.
    subprocess.run(["git", "init", "-q", str(parent)], check=True)
    assert not is_folder_of_repos(parent)
