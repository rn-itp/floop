# ABOUTME: Unit tests for agent profiles (agents/<role>.toml in a flow folder) and prompt
# ABOUTME: rendering: required keys, defaults, unknown keys refused, missing files, inputs.
from pathlib import Path

import pytest

from floop.agents.profile import ProfileError, load_profile, render_prompt

pytestmark = pytest.mark.unit

MINIMAL = 'prompt = "prompts/echo.md"\nmodel = "haiku"\nisolation = "rw"\n'


def flow_dir(tmp_path: Path, profile: str, role: str = "echo") -> Path:
    (tmp_path / "agents").mkdir(parents=True, exist_ok=True)
    (tmp_path / "prompts").mkdir(exist_ok=True)
    (tmp_path / "prompts" / "echo.md").write_text("Say $word.")
    (tmp_path / "agents" / f"{role}.toml").write_text(profile)
    return tmp_path


def test_minimal_profile_has_defaults(tmp_path):
    profile = load_profile(flow_dir(tmp_path, MINIMAL), "echo")
    assert profile.adapter == "claude"
    assert profile.model == "haiku"
    assert profile.isolation == "rw"
    assert profile.tools.allow == [] and profile.tools.deny == []
    assert profile.mcp.servers == {}
    assert profile.skills.dirs == []
    assert profile.claude.permission_mode == "dontAsk"
    assert profile.claude.settings == ""
    assert profile.claude.extra_args == []


def test_full_profile(tmp_path):
    text = MINIMAL + (
        '[tools]\nallow = ["Read", "Bash(git diff:*)"]\ndeny = ["Write"]\n'
        '[mcp]\nservers = { echo = { command = "python3", args = ["s.py"] } }\n'
        '[skills]\ndirs = ["skills/one"]\n'
        '[claude]\npermission_mode = "plan"\nextra_args = ["--effort", "low"]\n'
    )
    folder = flow_dir(tmp_path, text)
    (folder / "skills" / "one").mkdir(parents=True)
    (folder / "skills" / "one" / "SKILL.md").write_text("x")
    profile = load_profile(folder, "echo")
    assert profile.tools.allow == ["Read", "Bash(git diff:*)"]
    assert profile.mcp.servers == {"echo": {"command": "python3", "args": ["s.py"]}}
    assert profile.skills.dirs == ["skills/one"]
    assert profile.claude.permission_mode == "plan"


def test_missing_profile_file_names_it(tmp_path):
    with pytest.raises(ProfileError, match="nobody.toml"):
        load_profile(flow_dir(tmp_path, MINIMAL), "nobody")


def test_unknown_key_refused(tmp_path):
    with pytest.raises(ProfileError, match="tols"):
        load_profile(flow_dir(tmp_path, MINIMAL + "[tols]\nallow = []\n"), "echo")


def test_unknown_nested_key_refused(tmp_path):
    with pytest.raises(ProfileError, match="permision_mode"):
        load_profile(flow_dir(tmp_path, MINIMAL + '[claude]\npermision_mode = "x"\n'), "echo")


def test_missing_required_key_refused(tmp_path):
    with pytest.raises(ProfileError, match="isolation"):
        load_profile(flow_dir(tmp_path, 'prompt = "prompts/echo.md"\nmodel = "haiku"\n'), "echo")


def test_invalid_toml_refused(tmp_path):
    with pytest.raises(ProfileError, match="echo.toml"):
        load_profile(flow_dir(tmp_path, "prompt = "), "echo")


def test_missing_prompt_file_refused(tmp_path):
    text = MINIMAL.replace("prompts/echo.md", "prompts/nope.md")
    with pytest.raises(ProfileError, match="nope.md"):
        load_profile(flow_dir(tmp_path, text), "echo")


def test_skill_dir_without_skill_md_refused(tmp_path):
    folder = flow_dir(tmp_path, MINIMAL + '[skills]\ndirs = ["skills/empty"]\n')
    (folder / "skills" / "empty").mkdir(parents=True)
    with pytest.raises(ProfileError, match="skills/empty"):
        load_profile(folder, "echo")


@pytest.mark.parametrize("link", ["key", "refs/key", "refs"])
def test_a_symlink_inside_a_skill_folder_is_refused(tmp_path, link):
    secret = tmp_path / "outside"
    secret.mkdir()
    (secret / "id_ed25519").write_text("secret")
    folder = flow_dir(tmp_path / "flow", MINIMAL + '[skills]\ndirs = ["skills/one"]\n')
    skill = folder / "skills" / "one"
    (skill / "refs").mkdir(parents=True)
    (skill / "SKILL.md").write_text("x")
    if link == "refs":
        (skill / "refs").rmdir()
        (skill / "refs").symlink_to(secret)
    else:
        (skill / link).symlink_to(secret / "id_ed25519")
    with pytest.raises(
        ProfileError,
        match=rf"echo.toml: skill folder skills/one holds a "
        rf"symbolic link: {link}",
    ):
        load_profile(folder, "echo")


def test_render_prompt_substitutes_inputs():
    assert render_prompt("Say $word, not ${other}. Cost: $$5", {"word": "a", "other": "b"}) == (
        "Say a, not b. Cost: $5"
    )


def test_render_prompt_missing_input_refused():
    with pytest.raises(ProfileError, match="word"):
        render_prompt("Say $word.", {})


def test_render_prompt_unused_input_refused():
    with pytest.raises(ProfileError, match="wrd"):
        render_prompt("Say $word.", {"word": "a", "wrd": "b"})


@pytest.mark.parametrize("prompt", ["/etc/hosts", "../outside.md", "prompts/../../outside.md"])
def test_prompt_outside_flow_folder_refused(tmp_path, prompt):
    folder = tmp_path / "flow"
    (tmp_path / "outside.md").write_text("x")
    text = MINIMAL.replace("prompts/echo.md", prompt)
    with pytest.raises(ProfileError, match="outside the flow folder"):
        load_profile(flow_dir(folder, text), "echo")


@pytest.mark.parametrize(
    "field", ['[claude]\nsettings = "../s.json"\n', '[skills]\ndirs = ["../sk"]\n']
)
def test_settings_and_skills_outside_flow_folder_refused(tmp_path, field):
    folder = tmp_path / "flow"
    (tmp_path / "s.json").write_text("{}")
    (tmp_path / "sk").mkdir()
    (tmp_path / "sk" / "SKILL.md").write_text("x")
    with pytest.raises(ProfileError, match="outside the flow folder"):
        load_profile(flow_dir(folder, MINIMAL + field), "echo")


def test_render_prompt_bare_dollar_is_a_profile_error():
    with pytest.raises(ProfileError, match=r"\$\$"):
        render_prompt("Costs $5, run $(git status).", {})


def test_resume_and_compact_prompts_default_empty_and_load(tmp_path):
    assert load_profile(flow_dir(tmp_path, MINIMAL), "echo").resume_prompt == ""
    (tmp_path / "prompts" / "r.md").write_text("again")
    (tmp_path / "prompts" / "c.md").write_text("after")
    text = MINIMAL + 'resume_prompt = "prompts/r.md"\ncompact_prompt = "prompts/c.md"\n'
    profile = load_profile(flow_dir(tmp_path, text), "echo")
    assert (profile.resume_prompt, profile.compact_prompt) == ("prompts/r.md", "prompts/c.md")


@pytest.mark.parametrize("key", ["resume_prompt", "compact_prompt"])
def test_follow_up_prompt_files_must_exist_and_stay_inside(tmp_path, key):
    extra = 'resume_prompt = "prompts/r.md"\n' if key == "compact_prompt" else ""
    (tmp_path / "prompts").mkdir(exist_ok=True)
    (tmp_path / "prompts" / "r.md").write_text("x")
    with pytest.raises(ProfileError, match=f"{key} file prompts/nope.md does not exist"):
        load_profile(flow_dir(tmp_path, MINIMAL + extra + f'{key} = "prompts/nope.md"\n'), "echo")
    with pytest.raises(ProfileError, match="outside the flow folder"):
        load_profile(flow_dir(tmp_path, MINIMAL + extra + f'{key} = "../x.md"\n'), "echo")


def test_compact_prompt_without_resume_prompt_refused(tmp_path):
    (tmp_path / "prompts").mkdir(exist_ok=True)
    (tmp_path / "prompts" / "c.md").write_text("after")
    text = MINIMAL + 'compact_prompt = "prompts/c.md"\n'
    with pytest.raises(ProfileError, match="compact_prompt needs resume_prompt"):
        load_profile(flow_dir(tmp_path, text), "echo")


def test_render_prompt_allow_unused():
    assert render_prompt("Say $word.", {"word": "a", "extra": "b"}, allow_unused=True) == "Say a."
    with pytest.raises(ProfileError, match="not given"):
        render_prompt("Say $word.", {}, allow_unused=True)
