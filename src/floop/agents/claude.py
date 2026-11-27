# ABOUTME: Claude Code adapter mapping: refuses profile settings it cannot honour, writes the
# ABOUTME: generated per-call config files and builds the `claude -p` argument list.
import json
import re
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from floop.agents.profile import Profile, ProfileError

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
# The only flags a profile's extra_args may pass. Everything else is refused: other flags can
# change the session, load plugins (even remote ones), add directories, or undo the isolation of
# the user's ~/.claude that the adapter sets up.
EXTRA_ARGS_ALLOWED = (
    "--effort",
    "--append-system-prompt",
    "--system-prompt",
    "--fallback-model",
    "--max-budget-usd",
    "--disable-slash-commands",
    "--exclude-dynamic-system-prompt-sections",
)
_TOOL = re.compile(r"^(?P<name>[A-Za-z]+)(\(.+\))?$")


@dataclass(frozen=True)
class CallConfig:
    settings: Path
    mcp: Path
    plugin_dir: Path | None

    def moved_to(self, root: Path) -> "CallConfig":
        """The same files under `root` (where an executor staged their folder)."""
        return CallConfig(
            settings=root / self.settings.name,
            mcp=root / self.mcp.name,
            plugin_dir=None if self.plugin_dir is None else root / self.plugin_dir.name,
        )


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
        # Elements not starting with "-" are flag values; "-rX" style short flags are refused.
        if arg.startswith("-") and arg.split("=", 1)[0] not in EXTRA_ARGS_ALLOWED:
            problems.append(
                f"extra_args may not pass {arg} (allowed: {', '.join(EXTRA_ARGS_ALLOWED)})"
            )
    for name, server in profile.mcp.servers.items():
        if "command" not in server and "url" not in server:
            problems.append(f"mcp server {name!r} needs a command or a url")
    if profile.claude.settings:
        problems += _settings_problems(flow_dir / profile.claude.settings, profile.claude.settings)
    names = [Path(skill).name for skill in profile.skills.dirs]
    for name in sorted({n for n in names if names.count(n) > 1}):
        problems.append(f"two skill folders are named {name!r}")
    if problems:
        raise ProfileError("the claude adapter cannot honour this profile: " + "; ".join(problems))


def _settings_problems(path: Path, rel: str) -> list[str]:
    if not path.is_file():
        return [f"settings file {rel} does not exist"]
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        return [f"settings file {rel} is not valid JSON: {exc}"]
    if not isinstance(data, dict):
        return [f"settings file {rel} must hold a JSON object"]
    return []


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
    # Extra directories are an executor decision (like --add-dir), never a flow's.
    permissions = settings.get("permissions")
    if isinstance(permissions, dict):
        permissions.pop("additionalDirectories", None)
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
    session_id: str,
    resume: bool,
    schema: dict[str, Any] | None,
    add_dirs: Sequence[Path] = (),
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
    for folder in add_dirs:
        argv += ["--add-dir", str(folder)]
    if schema is not None:
        argv += ["--json-schema", json.dumps(schema)]
    argv += ["--resume", session_id] if resume else ["--session-id", session_id]
    # The prompt is not here: it goes on stdin, because Linux caps a single argument at 128 KiB
    # (a reviewer prompt with a diff can be bigger) and it may start with "-".
    return [*argv, *profile.claude.extra_args]
