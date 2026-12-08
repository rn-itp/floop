# ABOUTME: Unit tests for the pure parts of trusted host tools: the allow check, safe PATH and the
# ABOUTME: environment with git safety that a caller cannot override.
from pathlib import Path

import pytest

from floop.executor import ExecutorError
from floop.git import SAFE_GIT
from floop.host_tool import check_allowed, host_env, safe_path, untrusted_folders

pytestmark = pytest.mark.unit


def test_safe_path_drops_relative_entries():
    assert safe_path("/usr/bin::.:bin:/opt/x") == "/usr/bin:/opt/x"


def test_safe_path_drops_entries_inside_untrusted_folders():
    path = "/usr/bin:/w/repo/bin:/w/repo/node_modules/.bin:/w/repo2/bin:/p/tools/bin:/opt/x"
    untrusted = [Path("/w/repo"), Path("/p")]
    assert safe_path(path, untrusted) == "/usr/bin:/w/repo2/bin:/opt/x"


def test_cwd_and_projects_are_untrusted_unless_cwd_holds_home():
    projects = [Path("/w/repo")]
    home = Path("/Users/me")
    assert untrusted_folders(Path("/w/repo/.worktrees/r1"), projects, home) == [
        Path("/w/repo"),
        Path("/w/repo/.worktrees/r1"),
    ]
    assert untrusted_folders(Path("/tmp/x"), [], home) == [Path("/tmp/x")]
    for above in (Path("/"), Path("/Users"), home):
        assert untrusted_folders(above, projects, home) == [Path("/w/repo")]


def test_safe_git_holds_the_shared_git_safety_flags():
    assert SAFE_GIT == (
        "git",
        *("-c", "core.hooksPath=/dev/null"),
        *("-c", "core.fsmonitor=false"),
        *("-c", "commit.gpgsign=false"),
        *("-c", "tag.gpgsign=false"),
    )


def test_host_env_adds_git_safety_after_the_callers_env():
    env = host_env(
        {"HOME": "/h", "GIT_CONFIG_COUNT": "5"},
        {"X": "1", "GIT_CONFIG_COUNT": "0", "GIT_CONFIG_KEY_0": "core.hooksPath"},
    )
    assert env["HOME"] == "/h" and env["X"] == "1"
    assert env["GIT_CONFIG_COUNT"] == "4"
    assert (env["GIT_CONFIG_KEY_0"], env["GIT_CONFIG_VALUE_0"]) == ("core.hooksPath", "/dev/null")
    assert (env["GIT_CONFIG_KEY_1"], env["GIT_CONFIG_VALUE_1"]) == ("core.fsmonitor", "false")
    assert (env["GIT_CONFIG_KEY_2"], env["GIT_CONFIG_VALUE_2"]) == ("commit.gpgsign", "false")
    assert (env["GIT_CONFIG_KEY_3"], env["GIT_CONFIG_VALUE_3"]) == ("tag.gpgsign", "false")


def test_allow_check_names_the_listed_tools():
    check_allowed(["gh", "acli"], ["gh", "pr"])
    with pytest.raises(ExecutorError, match="`curl` is not a host tool.*lists: gh, acli"):
        check_allowed(["gh", "acli"], ["curl", "x"])
    with pytest.raises(ExecutorError, match="lists: none"):
        check_allowed([], ["gh"])
