# ABOUTME: Locates the factory home (FLOW_FACTORY_HOME or ~/.flow-factory) and loads its
# ABOUTME: config.toml. Security-relevant settings only ever come from this file.
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_COMMAND_TIMEOUT_MIN = 10
DEFAULT_COMPACT_ABOVE_TOKENS = 150_000
DEFAULT_COMPACT_BEFORE_GATE_ABOVE_TOKENS = 50_000
# Executors this version can run. sbx and docker come later.
AVAILABLE_EXECUTORS = ("local",)


class ConfigError(Exception):
    """The factory config is missing or invalid."""


@dataclass(frozen=True)
class IsolationProfile:
    executor: str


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


def factory_home() -> Path:
    env = os.environ.get("FLOW_FACTORY_HOME")
    return Path(env) if env else Path.home() / ".flow-factory"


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
    isolation = _isolation_profiles(path, data.get("isolation", {}))
    return Config(
        home=home,
        flow_paths=flow_paths,
        opener=opener,
        isolation=isolation,
        model_override=model_override,
        command_timeout_min=timeout,
        **thresholds,
    )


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
        unknown = sorted(set(table) - {"executor"})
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
        profiles[name] = IsolationProfile(executor=executor)
    return profiles


def _resolve(home: Path, raw: str) -> Path:
    path = Path(raw).expanduser()
    return path if path.is_absolute() else home / path
