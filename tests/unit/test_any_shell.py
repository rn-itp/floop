# ABOUTME: Unit tests for spotting a profile that lets its agent run any shell command (refused on
# ABOUTME: the local executor): Bash spellings, permission modes and the profile's settings file.
import json

import pytest

from flow_factory.agents.profile import Profile
from flow_factory.agents.runner import any_shell

pytestmark = pytest.mark.unit


def profile(**overrides) -> Profile:
    data = {"prompt": "p.md", "model": "haiku", "isolation": "rw", **overrides}
    return Profile.model_validate(data)


@pytest.mark.parametrize("tool", ["Bash", "Bash(*)", "Bash(:*)", "Bash( * )", "Bash(**)", "Bash()"])
def test_unrestricted_bash_spellings(tool, tmp_path):
    assert any_shell(profile(tools={"allow": ["Read", tool]}), tmp_path)


@pytest.mark.parametrize("tool", ["Read", "Bash(git diff:*)", "Bash(mvn:*)"])
def test_narrow_tools_are_not_any_shell(tool, tmp_path):
    assert not any_shell(profile(tools={"allow": [tool]}), tmp_path)


@pytest.mark.parametrize("mode", ["bypassPermissions", "auto"])
def test_permission_modes_that_allow_everything(mode, tmp_path):
    assert any_shell(profile(claude={"permission_mode": mode}), tmp_path)


@pytest.mark.parametrize(
    "settings",
    [
        {"permissions": {"allow": ["Bash"]}},
        {"permissions": {"allow": ["Bash(*)"]}},
        {"permissions": {"defaultMode": "bypassPermissions"}},
    ],
)
def test_profile_settings_file_that_allows_any_shell(settings, tmp_path):
    (tmp_path / "s.json").write_text(json.dumps(settings))
    assert any_shell(profile(claude={"settings": "s.json"}), tmp_path)


def test_profile_settings_file_with_narrow_allows(tmp_path):
    (tmp_path / "s.json").write_text(json.dumps({"permissions": {"allow": ["Bash(ls:*)"]}}))
    assert not any_shell(profile(claude={"settings": "s.json"}), tmp_path)
