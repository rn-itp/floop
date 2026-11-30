# ABOUTME: Trusted host tools: runs a command listed in config.toml's host_tools on the host (never
# ABOUTME: project code), resolved from absolute PATH entries outside the projects, git hooks off.
import os
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path

from floop.command_log import HOST, CommandLog
from floop.config import Config
from floop.executor import Completed, ExecutorError, run_captured
from floop.git import GIT_SAFETY


def check_allowed(host_tools: Sequence[str], argv: Sequence[str]) -> None:
    """Refuse an argv whose command is not exactly one of the listed host tools."""
    if not argv or argv[0] not in host_tools:
        name = argv[0] if argv else "(empty command)"
        listed = ", ".join(host_tools) or "none"
        raise ExecutorError(
            f"`{name}` is not a host tool; host_tools in config.toml lists: {listed}"
        )


def safe_path(path: str, untrusted: Sequence[Path] = ()) -> str:
    """PATH without relative entries (`.`, empty, `bin`) and without entries inside an
    `untrusted` folder (the cwd, the projects; direnv or mise add `<repo>/bin`): a file an agent
    wrote into a project is never a tool."""
    folders = [u.resolve() for u in untrusted]

    def trusted(entry: str) -> bool:
        if not entry or not os.path.isabs(entry):
            return False
        resolved = Path(entry).resolve()
        return not any(resolved.is_relative_to(folder) for folder in folders)

    return os.pathsep.join(p for p in path.split(os.pathsep) if trusted(p))


def host_env(base: Mapping[str, str], extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """The host environment plus the caller's `extra`, plus git safety nothing can override:
    GIT_CONFIG_COUNT/KEY_n/VALUE_n set core.hooksPath and core.fsmonitor for every git the tool
    starts."""
    env = {**base, **(extra or {})}
    for key in [k for k in env if k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))]:
        del env[key]
    env["GIT_CONFIG_COUNT"] = str(len(GIT_SAFETY))
    for i, (key, value) in enumerate(GIT_SAFETY):
        env[f"GIT_CONFIG_KEY_{i}"] = key
        env[f"GIT_CONFIG_VALUE_{i}"] = value
    return env


def untrusted_folders(cwd: Path, projects: Sequence[Path], home: Path) -> list[Path]:
    """Folders whose PATH entries are skipped: the projects, and `cwd` unless it is `$HOME` or
    above (`/` as cwd would otherwise drop every entry)."""
    if home.is_relative_to(cwd):
        return list(projects)
    return [*projects, cwd]


def resolve(name: str, path: str, untrusted: Sequence[Path] = ()) -> str:
    found = shutil.which(name, path=safe_path(path, untrusted))
    if found is None:
        raise ExecutorError(f"host tool `{name}` was not found on PATH")
    return found


def run_host_tool(
    config: Config,
    commands: CommandLog | None,
    argv: Sequence[str],
    cwd: Path,
    stdin: str | None = None,
    env: Mapping[str, str] | None = None,
    timeout: float | None = None,
) -> Completed:
    check_allowed(config.host_tools, argv)
    if not cwd.is_absolute() or not cwd.is_dir():
        raise ExecutorError(f"host tool cwd {cwd} must be an existing absolute folder")
    untrusted = untrusted_folders(cwd.resolve(), list(config.projects), Path.home().resolve())
    program = resolve(argv[0], os.environ.get("PATH", os.defpath), untrusted)
    limit = config.command_timeout_min * 60 if timeout is None else timeout
    record = commands.start(argv, cwd, HOST) if commands is not None else None
    return run_captured(
        [program, *argv[1:]],
        cwd,
        host_env(os.environ, env),
        stdin,
        limit,
        argv[0],
        record=record,
    )
