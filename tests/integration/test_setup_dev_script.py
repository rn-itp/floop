# ABOUTME: Integration tests for scripts/setup-dev.sh (`just setup-dev`) on a temp FLOOP_HOME: it
# ABOUTME: checks a contributor's config for the floop-dev flow and prints fixes, never writing it.
import os
import subprocess
from pathlib import Path

import pytest

from ..conftest import DEV, EXAMPLES, REPO, flow_paths_toml

pytestmark = pytest.mark.integration

SCRIPT = REPO / "scripts" / "setup-dev.sh"
SBX = '[isolation.workspace-readwrite]\nexecutor = "sbx"\n'
TEMPLATE = f'[project."{REPO.as_posix()}"]\ntemplate = "floop-python:latest"\n'


def setup_dev(home: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "FLOOP_HOME": str(home)}
    return subprocess.run([str(SCRIPT)], capture_output=True, text=True, env=env, timeout=120)


def write_config(tmp_path: Path, text: str) -> Path:
    home = tmp_path / "floop-home"
    home.mkdir()
    (home / "config.toml").write_text(text)
    return home


def test_a_full_contributor_config_passes_the_config_checks(tmp_path):
    home = write_config(
        tmp_path,
        flow_paths_toml(EXAMPLES, DEV) + 'host_tools = ["gh", "git", "vplan"]\n' + SBX + TEMPLATE,
    )
    out = setup_dev(home).stdout
    assert f"ok       {DEV} is on flow_paths" in out
    assert "ok       host_tools: gh, git" in out
    assert "ok       host_tools: vplan" in out
    assert "ok       sbx template for this repo: floop-python:latest" in out
    # Tools and logins depend on this machine; the config section must be clean.
    assert "MISSING" not in out.split("==> tools and logins")[0]


def test_missing_settings_are_reported_with_fixes_and_the_config_is_left_alone(tmp_path):
    text = flow_paths_toml(EXAMPLES) + SBX
    home = write_config(tmp_path, text)
    done = setup_dev(home)
    assert done.returncode != 0
    assert f"MISSING  {DEV} on flow_paths" in done.stdout
    assert f'"{DEV.as_posix()}"' in done.stdout  # the fix names the folder to add
    assert "MISSING  host_tools: gh, git" in done.stdout
    assert "optional vplan in host_tools" in done.stdout
    assert "MISSING  sbx template for this repo" in done.stdout
    assert "just sbx-template python" in done.stdout
    assert (home / "config.toml").read_text() == text


def test_no_template_needed_when_the_repo_runs_without_sbx(tmp_path):
    home = write_config(tmp_path, flow_paths_toml(DEV))
    assert "ok       no sbx for workspace-readwrite: no template needed" in setup_dev(home).stdout


def test_without_a_config_it_points_at_just_setup(tmp_path):
    done = setup_dev(tmp_path / "floop-home")
    assert done.returncode != 0
    assert "run `just setup` first" in done.stdout
