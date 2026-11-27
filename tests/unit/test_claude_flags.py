# ABOUTME: Unit tests for the Claude adapter's profile mapping: refusals for settings it cannot
# ABOUTME: honour, the generated per-call config files and the claude -p argument list.
import json
from pathlib import Path

import pytest

from floop.agents.claude import check_profile, claude_argv, write_call_config
from floop.agents.profile import Profile, ProfileError

pytestmark = pytest.mark.unit

HOME = Path("/home/agent")
SESSION = "11111111-2222-3333-4444-555555555555"


def profile(**overrides) -> Profile:
    data = {"prompt": "prompts/p.md", "model": "haiku", "isolation": "rw", **overrides}
    return Profile.model_validate(data)


@pytest.mark.parametrize(
    "tool",
    ["Read", "Write", "Edit", "Bash", "Bash(git diff:*)", "Bash(git diff *)", "WebFetch", "Skill"],
)
def test_known_tools_accepted(tool, tmp_path):
    check_profile(profile(tools={"allow": [tool]}), tmp_path)


@pytest.mark.parametrize("tool", ["Reed", "Grep", "Glob", "Bash(", "read", "mcp__other__x"])
def test_unknown_tools_refused(tool, tmp_path):
    with pytest.raises(ProfileError, match="cannot honour"):
        check_profile(profile(tools={"deny": [tool]}), tmp_path)


def test_mcp_tool_of_declared_server_accepted(tmp_path):
    p = profile(
        tools={"allow": ["mcp__echo__say", "mcp__echo"]},
        mcp={"servers": {"echo": {"command": "python3"}}},
    )
    check_profile(p, tmp_path)


def test_mcp_server_without_command_or_url_refused(tmp_path):
    with pytest.raises(ProfileError, match="echo"):
        check_profile(profile(mcp={"servers": {"echo": {"args": []}}}), tmp_path)


def test_unknown_adapter_refused(tmp_path):
    with pytest.raises(ProfileError, match="codex"):
        check_profile(profile(adapter="codex"), tmp_path)


def test_bad_permission_mode_refused(tmp_path):
    with pytest.raises(ProfileError, match="yolo"):
        check_profile(profile(claude={"permission_mode": "yolo"}), tmp_path)


@pytest.mark.parametrize(
    "args",
    [
        ["--settings", "{}"],
        ["--setting-sources=user"],
        ["--dangerously-skip-permissions"],
        ["--mcp-config", "x.json"],
        ["--add-dir", "/"],
        ["--permission-mode", "bypassPermissions"],
        ["-rdeadbeef"],
        ["-c"],
        ["--plugin-url", "https://example.com/p.zip"],
        ["--fork-session"],
        ["--tools", "Bash"],
        ["--worktree"],
    ],
)
def test_managed_flags_in_extra_args_refused(args, tmp_path):
    with pytest.raises(ProfileError, match="extra_args"):
        check_profile(profile(claude={"extra_args": args}), tmp_path)


def test_missing_settings_file_refused(tmp_path):
    with pytest.raises(ProfileError, match="hooks.json"):
        check_profile(profile(claude={"settings": "hooks.json"}), tmp_path)


def test_call_config_settings_force_exclusions(tmp_path):
    flow = tmp_path / "flow"
    flow.mkdir()
    (flow / "hooks.json").write_text(
        json.dumps({"autoMemoryEnabled": True, "claudeMdExcludes": [], "hooks": {"x": 1}})
    )
    files = write_call_config(
        profile(claude={"settings": "hooks.json"}), flow, HOME, tmp_path / "gen"
    )
    settings = json.loads(files.settings.read_text())
    assert settings == {
        "autoMemoryEnabled": False,
        "claudeMdExcludes": ["/home/agent/.claude/CLAUDE.md"],
        "hooks": {"x": 1},
    }
    assert json.loads(files.mcp.read_text()) == {"mcpServers": {}}
    assert files.plugin_dir is None


def test_call_config_copies_skills_into_a_plugin_dir(tmp_path):
    flow = tmp_path / "flow"
    (flow / "skills" / "secret").mkdir(parents=True)
    (flow / "skills" / "secret" / "SKILL.md").write_text("---\nname: secret\n---\nhi")
    files = write_call_config(
        profile(skills={"dirs": ["skills/secret"]}), flow, HOME, tmp_path / "gen"
    )
    assert files.plugin_dir == tmp_path / "gen" / "plugin"
    assert (files.plugin_dir / "skills" / "secret" / "SKILL.md").read_text().endswith("hi")


def test_call_config_writes_mcp_servers(tmp_path):
    servers = {"echo": {"command": "python3", "args": ["s.py"]}}
    files = write_call_config(profile(mcp={"servers": servers}), tmp_path, HOME, tmp_path / "g")
    assert json.loads(files.mcp.read_text()) == {"mcpServers": servers}


def argv_for(p: Profile, tmp_path: Path, **kwargs) -> list[str]:
    files = write_call_config(p, tmp_path, HOME, tmp_path / "gen")
    defaults = {"session_id": SESSION, "resume": False, "schema": None}
    return claude_argv(p, files, **{**defaults, **kwargs})


def test_argv_new_session_minimal(tmp_path):
    gen = tmp_path / "gen"
    assert argv_for(profile(), tmp_path) == [
        "claude",
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--model",
        "haiku",
        "--permission-mode",
        "dontAsk",
        "--setting-sources",
        "project,local",
        "--settings",
        str(gen / "settings.json"),
        "--mcp-config",
        str(gen / "mcp.json"),
        "--strict-mcp-config",
        "--session-id",
        SESSION,
    ]


def test_argv_resume_uses_resume_not_session_id(tmp_path):
    argv = argv_for(profile(), tmp_path, resume=True)
    assert argv[-2:] == ["--resume", SESSION]
    assert "--session-id" not in argv


def test_argv_tools_schema_skills_and_extra_args(tmp_path):
    (tmp_path / "skills" / "s").mkdir(parents=True)
    (tmp_path / "skills" / "s" / "SKILL.md").write_text("x")
    p = profile(
        tools={"allow": ["Read", "Bash(git diff:*)"], "deny": ["Write", "Edit"]},
        skills={"dirs": ["skills/s"]},
        claude={"extra_args": ["--effort", "low"]},
    )
    schema = {"type": "object"}
    argv = argv_for(p, tmp_path, schema=schema)
    # One argv element per tool: "Bash(git diff *)" contains a space and must stay whole.
    allowed = argv.index("--allowedTools")
    assert argv[allowed + 1 : allowed + 3] == ["Read", "Bash(git diff:*)"]
    denied = argv.index("--disallowedTools")
    assert argv[denied + 1 : denied + 3] == ["Write", "Edit"]
    assert argv[argv.index("--plugin-dir") + 1] == str(tmp_path / "gen" / "plugin")
    assert argv[argv.index("--json-schema") + 1] == json.dumps(schema)
    # The prompt goes on stdin, never in argv (Linux caps one argument at 128 KiB).
    assert argv[-2:] == ["--effort", "low"]


def test_call_config_moved_to_a_staged_folder(tmp_path):
    (tmp_path / "skills" / "s").mkdir(parents=True)
    (tmp_path / "skills" / "s" / "SKILL.md").write_text("x")
    files = write_call_config(
        profile(skills={"dirs": ["skills/s"]}), tmp_path, HOME, tmp_path / "g"
    )
    staged = files.moved_to(Path("/home/agent/floop-call/run-001"))
    assert staged.settings == Path("/home/agent/floop-call/run-001/settings.json")
    assert staged.mcp == Path("/home/agent/floop-call/run-001/mcp.json")
    assert staged.plugin_dir == Path("/home/agent/floop-call/run-001/plugin")
    no_skills = write_call_config(profile(), tmp_path, HOME, tmp_path / "h")
    assert no_skills.moved_to(Path("/x")).plugin_dir is None


@pytest.mark.parametrize(
    "args",
    [
        ["--effort", "low"],
        ["--effort=low"],
        ["--append-system-prompt", "Be brief.", "--max-budget-usd", "0.5"],
        ["--fallback-model", "sonnet"],
    ],
)
def test_allowed_extra_args_accepted(args, tmp_path):
    check_profile(profile(claude={"extra_args": args}), tmp_path)


def test_settings_file_not_json_refused(tmp_path):
    (tmp_path / "s.json").write_text("{nope")
    with pytest.raises(ProfileError, match="s.json"):
        check_profile(profile(claude={"settings": "s.json"}), tmp_path)


def test_settings_file_not_an_object_refused(tmp_path):
    (tmp_path / "s.json").write_text("[1]")
    with pytest.raises(ProfileError, match="s.json"):
        check_profile(profile(claude={"settings": "s.json"}), tmp_path)


def test_two_skills_with_the_same_name_refused(tmp_path):
    for folder in ("a/s", "b/s"):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "SKILL.md").write_text("x")
    with pytest.raises(ProfileError, match="'s'"):
        check_profile(profile(skills={"dirs": ["a/s", "b/s"]}), tmp_path)


def test_call_config_drops_additional_directories(tmp_path):
    (tmp_path / "s.json").write_text(
        json.dumps({"permissions": {"additionalDirectories": ["/"], "allow": ["Read"]}})
    )
    files = write_call_config(
        profile(claude={"settings": "s.json"}), tmp_path, HOME, tmp_path / "g"
    )
    assert json.loads(files.settings.read_text())["permissions"] == {"allow": ["Read"]}


def test_argv_gets_one_add_dir_per_entry_before_the_session(tmp_path):
    argv = argv_for(profile(), tmp_path, add_dirs=[Path("/work/a"), Path("/work/b")])
    assert argv[-6:] == ["--add-dir", "/work/a", "--add-dir", "/work/b", "--session-id", SESSION]
    assert "--add-dir" not in argv_for(profile(), tmp_path / "none")
