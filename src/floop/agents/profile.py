# ABOUTME: Agent role profiles (agents/<role>.toml in a flow folder) as a strict pydantic model,
# ABOUTME: plus rendering a role's prompt template with the call's inputs.
import os
import string
import tomllib
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class ProfileError(Exception):
    """A role profile is invalid, or the adapter cannot honour one of its settings."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Tools(_Strict):
    allow: list[str] = Field(default_factory=list)
    deny: list[str] = Field(default_factory=list)


class Mcp(_Strict):
    servers: dict[str, dict[str, Any]] = Field(default_factory=dict)


class Skills(_Strict):
    dirs: list[str] = Field(default_factory=list)


class ClaudeOptions(_Strict):
    permission_mode: str = "dontAsk"
    settings: str = ""
    extra_args: list[str] = Field(default_factory=list)


class Profile(_Strict):
    adapter: str = "claude"
    prompt: str
    resume_prompt: str = ""
    compact_prompt: str = ""
    model: str
    isolation: str
    tools: Tools = Field(default_factory=Tools)
    mcp: Mcp = Field(default_factory=Mcp)
    skills: Skills = Field(default_factory=Skills)
    claude: ClaudeOptions = Field(default_factory=ClaudeOptions)


def profile_path(flow_dir: Path, role: str) -> Path:
    return flow_dir / "agents" / f"{role}.toml"


def load_profile(flow_dir: Path, role: str) -> Profile:
    path = profile_path(flow_dir, role)
    if not path.is_file():
        raise ProfileError(f"no profile for role {role!r} at {path}")
    try:
        profile = Profile.model_validate(tomllib.loads(path.read_text()))
    except tomllib.TOMLDecodeError as exc:
        raise ProfileError(f"{path} is not valid TOML: {exc}") from exc
    except ValidationError as exc:
        raise ProfileError(f"{path} is invalid:\n{exc}") from exc
    # Files a profile names are read on the host and handed to the agent, so they must stay
    # inside the flow folder (no absolute paths, no `..` out of it).
    named = [profile.prompt, profile.resume_prompt, profile.compact_prompt]
    for rel in [*named, profile.claude.settings, *profile.skills.dirs]:
        if rel and not (flow_dir / rel).resolve().is_relative_to(flow_dir.resolve()):
            raise ProfileError(f"{path}: {rel} is outside the flow folder")
    for key, rel in (
        ("prompt", profile.prompt),
        ("resume_prompt", profile.resume_prompt),
        ("compact_prompt", profile.compact_prompt),
    ):
        if rel and not (flow_dir / rel).is_file():
            raise ProfileError(f"{path}: {key} file {rel} does not exist")
    if profile.compact_prompt and not profile.resume_prompt:
        raise ProfileError(
            f"{path}: compact_prompt needs resume_prompt (only a resumed role has a call "
            "after a compact)"
        )
    for skill in profile.skills.dirs:
        if not (flow_dir / skill / "SKILL.md").is_file():
            raise ProfileError(f"{path}: skill folder {skill} has no SKILL.md")
        # A skill folder is copied for the agent, and a copy follows links to any host file.
        link = _first_symlink(flow_dir / skill)
        if link is not None:
            raise ProfileError(f"{path}: skill folder {skill} holds a symbolic link: {link}")
    return profile


def _first_symlink(folder: Path) -> str | None:
    """The first symlink below `folder` (relative to it), without following any."""
    for root, dirs, files in os.walk(folder):
        for name in sorted(dirs + files):
            entry = Path(root) / name
            if entry.is_symlink():
                return entry.relative_to(folder).as_posix()
    return None


def render_prompt(template: str, inputs: dict[str, str], allow_unused: bool = False) -> str:
    """Fill `$name` / `${name}` placeholders. Missing and unused inputs are both errors
    (unused ones are allowed with `allow_unused`, for a short follow-up prompt)."""
    tmpl = string.Template(template)
    if not tmpl.is_valid():
        raise ProfileError(
            "prompt has a `$` that is not a placeholder; write a literal `$` as `$$`"
        )
    names = set(tmpl.get_identifiers())
    missing = sorted(names - set(inputs))
    if missing:
        raise ProfileError(f"prompt needs inputs that were not given: {', '.join(missing)}")
    unused = sorted(set(inputs) - names)
    if unused and not allow_unused:
        raise ProfileError(f"inputs not used by the prompt: {', '.join(unused)}")
    return tmpl.substitute(inputs)
