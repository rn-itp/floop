# ABOUTME: Locates the factory home (FLOOP_HOME or ~/.floop) and loads its
# ABOUTME: config.toml. Security-relevant settings only ever come from this file.
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_COMMAND_TIMEOUT_MIN = 10
DEFAULT_COMPACT_ABOVE_TOKENS = 150_000
DEFAULT_COMPACT_BEFORE_GATE_ABOVE_TOKENS = 50_000
# Executors this version can run, weakest isolation first (min_executor compares positions).
AVAILABLE_EXECUTORS = ("local", "sbx")
MOUNTS = ("readwrite", "readonly")


class ConfigError(Exception):
    """The factory config is missing or invalid."""


@dataclass(frozen=True)
class IsolationProfile:
    executor: str
    mount: str = "readwrite"
    """readonly: the workspace is mounted read-only (sbx only)."""


@dataclass(frozen=True)
class ProjectSettings:
    template: str | None = None
    """sbx: the template image this project's sandboxes are created from (None: the stock
    claude image, which has Python and uv)."""
    env: dict[str, str] = field(default_factory=dict)
    """Environment variables every command run for this project gets (not FLOOP_*: the
    factory's)."""
    mounts_readonly: tuple[Path, ...] = ()
    """sbx: paths outside the project, mounted read-only at the same path (`~` expanded)."""
    add_dirs: tuple[Path, ...] = ()
    """Folders every agent call gets as `--add-dir` (absolute, `~` expanded)."""
    hidden: tuple[Path, ...] = ()
    """sbx: paths masked by an empty read-only mount: relative to the project, or absolute inside
    one of mounts_readonly."""


@dataclass(frozen=True)
class Config:
    home: Path
    flow_paths: list[Path]
    opener: str | None
    isolation: dict[str, IsolationProfile] = field(default_factory=dict)
    model_override: str | None = None
    """When set, every agent call uses this model instead of its profile's (tests use Haiku)."""
    command_timeout_min: float = DEFAULT_COMMAND_TIMEOUT_MIN
    """Default timeout for commands run through an executor (not for agent calls)."""
    compact_above_tokens: int = DEFAULT_COMPACT_ABOVE_TOKENS
    """compact="auto" compacts a session after a call whose context is at least this big."""
    compact_before_gate_above_tokens: int = DEFAULT_COMPACT_BEFORE_GATE_ABOVE_TOKENS
    """compact_before_gate() compacts a session whose context is at least this big."""
    min_executor: str = "local"
    """Isolation profiles that resolve to a weaker executor than this are refused."""
    allow_any_shell_on_local: bool = False
    """Let a profile allow every shell command (`Bash`) on the local executor, i.e. on this
    machine. For debugging and tests; in a sandbox the sandbox is the boundary."""
    host_tools: tuple[str, ...] = ()
    """Bare command names a flow may run on the host through ctx.host_tool (trusted tools
    like gh, never project code). Default: none."""
    projects: dict[Path, ProjectSettings] = field(default_factory=dict)
    """Per-project settings, keyed by the project's absolute path."""

    def settings_for(self, workspace: Path) -> ProjectSettings:
        """The [project."<path>"] table for a workspace (the same folder), else the defaults."""
        for path, settings in self.projects.items():
            if _same_folder(path, workspace):
                return settings
        return ProjectSettings()

    def template_for(self, workspace: Path) -> str | None:
        """The sbx template for a workspace: its [project."<path>"] table's, else None."""
        return self.settings_for(workspace).template

    def add_dirs_for(self, workspace: Path) -> tuple[Path, ...]:
        """The `--add-dir` folders of a workspace's agent calls, else ()."""
        return self.settings_for(workspace).add_dirs

    def env_for(self, workspace: Path) -> dict[str, str]:
        """The environment variables for a workspace's commands, else {}."""
        return dict(self.settings_for(workspace).env)


def _same_folder(a: Path, b: Path) -> bool:
    # samefile also matches a key whose letter case differs on a case-insensitive disk (macOS).
    if a.exists() and b.exists():
        return os.path.samefile(a, b)
    return a.resolve() == b.resolve()


def factory_home() -> Path:
    env = os.environ.get("FLOOP_HOME")
    return Path(env) if env else Path.home() / ".floop"


def load_config(home: Path) -> Config:
    path = home / "config.toml"
    if not path.is_file():
        raise ConfigError(f"no config file at {path}")
    try:
        data = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} is not valid TOML: {exc}") from exc

    raw_paths = data.get("flow_paths", [])
    if not isinstance(raw_paths, list) or not all(isinstance(p, str) for p in raw_paths):
        raise ConfigError(f"{path}: flow_paths must be a list of strings")
    flow_paths = [_resolve(home, p) for p in raw_paths]
    for flow_path in flow_paths:
        if not flow_path.is_dir():
            raise ConfigError(f"{path}: flow path {flow_path} does not exist")

    opener = data.get("opener")
    if opener is not None and not isinstance(opener, str):
        raise ConfigError(f"{path}: opener must be a string")
    model_override = data.get("model_override")
    if model_override is not None and not isinstance(model_override, str):
        raise ConfigError(f"{path}: model_override must be a string")
    timeout = data.get("command_timeout_min", DEFAULT_COMMAND_TIMEOUT_MIN)
    if isinstance(timeout, bool) or not isinstance(timeout, int | float) or timeout <= 0:
        raise ConfigError(f"{path}: command_timeout_min must be a number of minutes above 0")
    thresholds = {
        key: _positive_int(path, data, key, default)
        for key, default in (
            ("compact_above_tokens", DEFAULT_COMPACT_ABOVE_TOKENS),
            ("compact_before_gate_above_tokens", DEFAULT_COMPACT_BEFORE_GATE_ABOVE_TOKENS),
        )
    }
    min_executor = data.get("min_executor", "local")
    if min_executor not in AVAILABLE_EXECUTORS:
        raise ConfigError(f"{path}: min_executor must be one of: {', '.join(AVAILABLE_EXECUTORS)}")
    isolation = _isolation_profiles(path, data.get("isolation", {}))
    projects = _projects(path, data.get("project", {}), home)
    any_shell = data.get("allow_any_shell_on_local", False)
    if not isinstance(any_shell, bool):
        raise ConfigError(f"{path}: allow_any_shell_on_local must be true or false")
    host_tools = _host_tools(path, data.get("host_tools", []))
    return Config(
        home=home,
        flow_paths=flow_paths,
        opener=opener,
        isolation=isolation,
        model_override=model_override,
        command_timeout_min=timeout,
        min_executor=min_executor,
        projects=projects,
        allow_any_shell_on_local=any_shell,
        host_tools=host_tools,
        **thresholds,
    )


def _host_tools(path: Path, raw: object) -> tuple[str, ...]:
    if not isinstance(raw, list) or not all(isinstance(n, str) for n in raw):
        raise ConfigError(f"{path}: host_tools must be a list of command names (strings)")
    for name in raw:
        if not name or "/" in name or "\\" in name:
            raise ConfigError(
                f"{path}: host_tools entry {name!r} must be a bare command name (no /), like gh"
            )
    return tuple(raw)


def _positive_int(path: Path, data: dict, key: str, default: int) -> int:
    value = data.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ConfigError(f"{path}: {key} must be a whole number above 0")
    return value


def _isolation_profiles(path: Path, raw: object) -> dict[str, IsolationProfile]:
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: isolation must be a table of profiles")
    profiles = {}
    for name, table in raw.items():
        where = f"{path}: [isolation.{name}]"
        if not isinstance(table, dict):
            raise ConfigError(f"{where} must be a table")
        if "template" in table:
            raise ConfigError(
                f'{where}: template is set per project: [project."<path>"] template = "..."'
            )
        unknown = sorted(set(table) - {"executor", "mount"})
        if unknown:
            raise ConfigError(f"{where} has unknown keys: {', '.join(unknown)}")
        executor = table.get("executor")
        if not isinstance(executor, str):
            raise ConfigError(f'{where} needs executor = "<name>"')
        if executor not in AVAILABLE_EXECUTORS:
            raise ConfigError(
                f"{where}: executor {executor!r} is not available "
                f"(available: {', '.join(AVAILABLE_EXECUTORS)})"
            )
        mount = table.get("mount", "readwrite")
        if mount not in MOUNTS:
            raise ConfigError(f"{where}: mount must be one of: {', '.join(MOUNTS)}")
        # local can make nothing read-only; never silently drop isolation.
        if mount == "readonly" and executor != "sbx":
            raise ConfigError(f'{where}: mount = "readonly" needs executor = "sbx"')
        profiles[name] = IsolationProfile(executor=executor, mount=mount)
    return profiles


def _projects(path: Path, raw: object, home: Path) -> dict[Path, ProjectSettings]:
    if not isinstance(raw, dict):
        raise ConfigError(f'{path}: project must be a table of [project."<path>"] tables')
    projects = {}
    for key, table in raw.items():
        where = f'{path}: [project."{key}"]'
        project = Path(key).expanduser()
        if not project.is_absolute():
            raise ConfigError(f"{where}: the project path must be absolute (or start with ~)")
        if not isinstance(table, dict):
            raise ConfigError(f"{where} must be a table")
        unknown = sorted(set(table) - {"template", "env", "mounts_readonly", "add_dirs", "hidden"})
        if unknown:
            raise ConfigError(f"{where} has unknown keys: {', '.join(unknown)}")
        template = table.get("template")
        if template is not None and not isinstance(template, str):
            raise ConfigError(f"{where}: template must be a string")
        same = next((p for p in projects if _same_folder(p, project)), None)
        if same is not None:
            raise ConfigError(f'{where} is the same folder as [project."{same}"]')
        env = _project_env(where, table.get("env", {}))
        mounts = _mounts_readonly(where, table.get("mounts_readonly", []), project, home)
        add_dirs = _add_dirs(where, table.get("add_dirs", []), project, mounts)
        hidden = _hidden(where, table.get("hidden", []), mounts)
        projects[project] = ProjectSettings(
            template=template,
            env=env,
            mounts_readonly=mounts,
            add_dirs=add_dirs,
            hidden=hidden,
        )
    return projects


def _absolute_paths(where: str, key: str, raw: object) -> list[Path]:
    """A list of absolute or `~` path strings, `~` expanded; never `/`, `$HOME` or above."""
    if not isinstance(raw, list) or not all(isinstance(p, str) and p for p in raw):
        raise ConfigError(f"{where}: {key} must be a list of paths (strings)")
    paths = []
    for text in raw:
        path = Path(text).expanduser()
        if not path.is_absolute():
            raise ConfigError(f"{where}: {key} entry {text!r} must be absolute (or start with ~)")
        if ".." in path.parts:
            raise ConfigError(f"{where}: {key} entry {text!r} must not contain ..")
        # The home folder or anything above it (/, /Users) would expose every file of the user.
        if Path.home().resolve().is_relative_to(path.resolve()):
            raise ConfigError(f"{where}: {key} entry {text!r} exposes too much (home or above)")
        paths.append(path)
    return paths


def _mounts_readonly(where: str, raw: object, project: Path, home: Path) -> tuple[Path, ...]:
    paths = _absolute_paths(where, "mounts_readonly", raw)
    floop_home = home.resolve()
    workspace = project.resolve()
    for path in paths:
        real = path.resolve()
        if real.is_relative_to(floop_home) or floop_home.is_relative_to(real):
            raise ConfigError(f"{where}: mounts_readonly entry {path} is or touches the floop home")
        if real.is_relative_to(workspace) or workspace.is_relative_to(real):
            raise ConfigError(
                f"{where}: mounts_readonly entry {path} contains the project or is inside it "
                "(inside belongs to the workspace)"
            )
    return tuple(paths)


def _add_dirs(where: str, raw: object, project: Path, mounts: tuple[Path, ...]) -> tuple[Path, ...]:
    paths = _absolute_paths(where, "add_dirs", raw)
    workspace = project.resolve()
    for path in paths:
        real = path.resolve()
        # In a sandbox an added folder only shows what is mounted: it must be, or contain, one.
        if not workspace.is_relative_to(real) and not any(
            m.resolve().is_relative_to(real) for m in mounts
        ):
            raise ConfigError(
                f"{where}: add_dirs entry {path} must be the project, a folder above it, or "
                "contain a mounts_readonly path (otherwise it adds nothing)"
            )
    return tuple(paths)


def _hidden(where: str, raw: object, mounts: tuple[Path, ...]) -> tuple[Path, ...]:
    if not isinstance(raw, list) or not all(isinstance(p, str) for p in raw):
        raise ConfigError(f"{where}: hidden must be a list of paths (strings)")
    paths = []
    for text in raw:
        path = Path(text).expanduser()
        if ".." in path.parts or not path.parts or path == Path("."):
            raise ConfigError(f"{where}: hidden entry {text!r} must be a path inside the project")
        if path.is_absolute() and not any(path.is_relative_to(m) for m in mounts):
            raise ConfigError(
                f"{where}: hidden entry {text!r} is absolute but not inside a mounts_readonly path"
            )
        paths.append(path)
    return tuple(paths)


_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _project_env(where: str, raw: object) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: env must be a table of strings")
    for key, value in raw.items():
        if not _ENV_NAME.fullmatch(key):
            raise ConfigError(f"{where}: env key {key!r} is not a valid variable name")
        if key.startswith("FLOOP_"):
            raise ConfigError(f"{where}: env key {key} is refused: FLOOP_* names are the factory's")
        if not isinstance(value, str):
            raise ConfigError(f"{where}: env {key} must be a string")
    return dict(raw)


def _resolve(home: Path, raw: str) -> Path:
    path = Path(raw).expanduser()
    return path if path.is_absolute() else home / path
