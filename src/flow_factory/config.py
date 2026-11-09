# ABOUTME: Locates the factory home (FLOW_FACTORY_HOME or ~/.flow-factory) and loads its
# ABOUTME: config.toml. Security-relevant settings only ever come from this file.
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path


class ConfigError(Exception):
    """The factory config is missing or invalid."""


@dataclass(frozen=True)
class Config:
    home: Path
    flow_paths: list[Path]
    opener: str | None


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
    return Config(home=home, flow_paths=flow_paths, opener=opener)


def _resolve(home: Path, raw: str) -> Path:
    path = Path(raw).expanduser()
    return path if path.is_absolute() else home / path
