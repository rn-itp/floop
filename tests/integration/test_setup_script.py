# ABOUTME: Integration tests for scripts/setup.sh (`just setup`) on a temp FLOOP_HOME: no config
# ABOUTME: prints the agent guidance and writes nothing; a config goes through floop's loader.
import os
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "setup.sh"
GUIDANCE = REPO / "docs" / "setup-agent.md"


def setup(home: Path) -> subprocess.CompletedProcess:
    # FLOOP_SETUP_SKIP_SMOKE: the smoke run needs a full setup (sbx); the config check does not.
    env = {**os.environ, "FLOOP_HOME": str(home), "FLOOP_SETUP_SKIP_SMOKE": "1"}
    return subprocess.run([str(SCRIPT)], capture_output=True, text=True, env=env, timeout=120)


def test_without_a_config_it_prints_the_guidance_writes_nothing_and_fails(tmp_path):
    home = tmp_path / "floop-home"
    done = setup(home)
    assert done.returncode != 0
    first_line = GUIDANCE.read_text().splitlines()[0]
    assert first_line in done.stdout
    assert not (home / "config.toml").exists()


def test_a_valid_config_passes_the_config_check(tmp_path):
    home = tmp_path / "floop-home"
    home.mkdir()
    (home / "config.toml").write_text("")
    done = setup(home)
    assert f"config: {home / 'config.toml'} is valid" in done.stdout
    assert "smoke check skipped (FLOOP_SETUP_SKIP_SMOKE)" in done.stdout


def test_without_a_toy_flow_the_smoke_hint_says_how_to_link_it(tmp_path):
    home = tmp_path / "floop-home"
    home.mkdir()
    (home / "config.toml").write_text("")
    env = {**os.environ, "FLOOP_HOME": str(home)}
    done = subprocess.run([str(SCRIPT)], capture_output=True, text=True, env=env, timeout=120)
    assert "toy run skipped" in done.stdout
    assert f"ln -s {REPO}/flows/examples/toy {home}/flows/toy" in done.stdout


def test_an_invalid_config_is_reported_with_the_loaders_message(tmp_path):
    home = tmp_path / "floop-home"
    home.mkdir()
    (home / "config.toml").write_text('min_executor = "docker"\n')
    done = setup(home)
    assert done.returncode != 0
    assert "min_executor must be one of: local, sbx" in done.stdout
    assert (home / "config.toml").read_text() == 'min_executor = "docker"\n'
