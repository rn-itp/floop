# ABOUTME: Claude Code adapter mapping: refuses profile settings it cannot honour, writes the
# ABOUTME: generated per-call config files and builds the `claude -p` argument list.
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flow_factory.agents.profile import Profile, ProfileError

# Built-in tools a profile may name. Claude Code silently ignores names it does not know, so
# anything else is refused. (Claude Code 2.1.319 has no Grep or Glob tool.)
CLAUDE_TOOLS = (
    "Bash",
    "Edit",
    "NotebookEdit",
    "Read",
    "Skill",
    "Task",
    "WebFetch",
    "WebSearch",
    "Write",
)
PERMISSION_MODES = ("acceptEdits", "auto", "bypassPermissions", "manual", "dontAsk", "plan")
# Flags the adapter sets itself. A profile's extra_args may not override them: they carry the
# isolation of the user's ~/.claude, the tool lists, the session and the output format.
MANAGED_FLAGS = (
    "-p",
    "--print",
    "--output-format",
    "--model",
    "--permission-mode",
    "--setting-sources",
    "--settings",
    "--mcp-config",
    "--strict-mcp-config",
    "--allowedTools",
    "--allowed-tools",
    "--disallowedTools",
    "--disallowed-tools",
    "--plugin-dir",
    "--session-id",
    "--resume",
    "-r",
    "--continue",
    "-c",
    "--json-schema",
    "--add-dir",
    "--dangerously-skip-permissions",
    "--allow-dangerously-skip-permissions",
)
_TOOL = re.compile(r"^(?P<name>[A-Za-z]+)(\(.+\))?$")


@dataclass(frozen=True)
class CallConfig:
    settings: Path
    mcp: Path
    plugin_dir: Path | None


def check_profile(profile: Profile, flow_dir: Path) -> None:
    """Raise ProfileError listing every setting this adapter cannot honour."""
    problems = []
    if profile.adapter != "claude":
        problems.append(f"adapter {profile.adapter!r} is not available (only 'claude')")
    for tool in [*profile.tools.allow, *profile.tools.deny]:
        if not _known_tool(tool, profile):
            problems.append(f"tool {tool!r} is not a Claude Code tool")
    if profile.claude.permission_mode not in PERMISSION_MODES:
        problems.append(
            f"permission_mode {profile.claude.permission_mode!r} is not one of "
            f"{', '.join(PERMISSION_MODES)}"
        )
    for arg in profile.claude.extra_args:
        if arg.split("=", 1)[0] in MANAGED_FLAGS:
            problems.append(f"extra_args may not set {arg.split('=', 1)[0]} (the adapter sets it)")
    for name, server in profile.mcp.servers.items():
        if "command" not in server and "url" not in server:
            problems.append(f"mcp server {name!r} needs a command or a url")
    if profile.claude.settings and not (flow_dir / profile.claude.settings).is_file():
        problems.append(f"settings file {profile.claude.settings} does not exist")
    if problems:
        raise ProfileError("the claude adapter cannot honour this profile: " + "; ".join(problems))


def _known_tool(tool: str, profile: Profile) -> bool:
    if tool.startswith("mcp__"):
        return tool.split("__")[1] in profile.mcp.servers
    match = _TOOL.match(tool)
    return match is not None and match["name"] in CLAUDE_TOOLS


def write_call_config(profile: Profile, flow_dir: Path, agent_home: Path, dest: Path) -> CallConfig:
    """Write the generated settings, MCP config and skills plugin for one call into `dest`."""
    dest.mkdir(parents=True)
    settings: dict[str, Any] = {}
    if profile.claude.settings:
        settings = json.loads((flow_dir / profile.claude.settings).read_text())
    # Ours win: a flow may add settings but never load the user's CLAUDE.md or memory.
    settings["claudeMdExcludes"] = [str(agent_home / ".claude" / "CLAUDE.md")]
    settings["autoMemoryEnabled"] = False
    settings_path = dest / "settings.json"
    settings_path.write_text(json.dumps(settings, indent=2, sort_keys=True))
    mcp_path = dest / "mcp.json"
    mcp_path.write_text(json.dumps({"mcpServers": profile.mcp.servers}, indent=2))
    plugin_dir = None
    if profile.skills.dirs:
        plugin_dir = dest / "plugin"
        for skill in profile.skills.dirs:
            source = flow_dir / skill
            shutil.copytree(source, plugin_dir / "skills" / source.name)
    return CallConfig(settings=settings_path, mcp=mcp_path, plugin_dir=plugin_dir)


def claude_argv(
    profile: Profile,
    files: CallConfig,
    prompt: str,
    session_id: str,
    resume: bool,
    schema: dict[str, Any] | None,
) -> list[str]:
    argv = [
        "claude",
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--model",
        profile.model,
        "--permission-mode",
        profile.claude.permission_mode,
        "--setting-sources",
        "project,local",
        "--settings",
        str(files.settings),
        "--mcp-config",
        str(files.mcp),
        "--strict-mcp-config",
    ]
    if profile.tools.allow:
        argv += ["--allowedTools", *profile.tools.allow]
    if profile.tools.deny:
        argv += ["--disallowedTools", *profile.tools.deny]
    if files.plugin_dir is not None:
        argv += ["--plugin-dir", str(files.plugin_dir)]
    if schema is not None:
        argv += ["--json-schema", json.dumps(schema)]
    argv += ["--resume", session_id] if resume else ["--session-id", session_id]
    # The prompt goes last, after "--": it may start with "-" (markdown frontmatter), and the
    # variadic tool-list flags must not swallow it.
    return [*argv, *profile.claude.extra_args, "--", prompt]
