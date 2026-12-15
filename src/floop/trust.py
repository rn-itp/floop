# ABOUTME: The record of projects whose flows the user trusts to run on this machine, stored as
# ABOUTME: trusted.json in the floop home (state, not config). Keys are resolved project paths.
import json
import os
import tempfile
from pathlib import Path

from floop.config import Config, same_folder

TRUSTED_FILE = "trusted.json"


def trusted_file(config: Config) -> Path:
    return config.home / TRUSTED_FILE


def trusted_projects(config: Config) -> list[Path]:
    """The trusted projects, as stored. No file means none."""
    path = trusted_file(config)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError:
        return []
    projects = data.get("projects", []) if isinstance(data, dict) else []
    return [Path(p) for p in projects if isinstance(p, str)]


def is_trusted(config: Config, project: Path) -> bool:
    return any(same_folder(p, project) for p in trusted_projects(config))


def trust(config: Config, project: Path) -> None:
    """Trust a project. Atomic: a reader sees the old or the new file, never half of one."""
    if is_trusted(config, project):
        return
    projects = [str(p) for p in trusted_projects(config)] + [str(project.resolve())]
    config.home.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=config.home, prefix=".trusted-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump({"projects": projects}, handle, indent=2)
            handle.write("\n")
        os.replace(tmp, trusted_file(config))
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
