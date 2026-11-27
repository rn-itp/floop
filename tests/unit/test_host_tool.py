# ABOUTME: Unit tests for the pure parts of trusted host tools: the allow check, safe PATH and the
# ABOUTME: environment with git safety that a caller cannot override.
import pytest

from floop.executor import ExecutorError
from floop.host_tool import check_allowed, host_env, safe_path

pytestmark = pytest.mark.unit


def test_safe_path_drops_relative_entries():
    assert safe_path("/usr/bin::.:bin:/opt/x") == "/usr/bin:/opt/x"


def test_host_env_adds_git_safety_after_the_callers_env():
    env = host_env(
        {"HOME": "/h", "GIT_CONFIG_COUNT": "5"},
        {"X": "1", "GIT_CONFIG_COUNT": "0", "GIT_CONFIG_KEY_0": "core.hooksPath"},
    )
    assert env["HOME"] == "/h" and env["X"] == "1"
    assert env["GIT_CONFIG_COUNT"] == "2"
    assert (env["GIT_CONFIG_KEY_0"], env["GIT_CONFIG_VALUE_0"]) == ("core.hooksPath", "/dev/null")
    assert (env["GIT_CONFIG_KEY_1"], env["GIT_CONFIG_VALUE_1"]) == ("core.fsmonitor", "false")


def test_host_env_does_not_add_project_env():
    assert "PROJ" not in host_env({}, None)


def test_allow_check_names_the_listed_tools():
    check_allowed(["gh", "acli"], ["gh", "pr"])
    with pytest.raises(ExecutorError, match="`curl` is not a host tool.*lists: gh, acli"):
        check_allowed(["gh", "acli"], ["curl", "x"])
    with pytest.raises(ExecutorError, match="lists: none"):
        check_allowed([], ["gh"])
