# ABOUTME: Unit tests for loading the factory config (config.toml in the factory home).
# ABOUTME: Uses real files in a temp dir; errors must name the config file.
from pathlib import Path

import pytest

from flow_factory.config import ConfigError, factory_home, load_config

pytestmark = pytest.mark.unit


def write_config(home: Path, text: str) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(text)


def test_loads_flow_paths_relative_to_home(tmp_path):
    (tmp_path / "flows").mkdir()
    write_config(tmp_path, 'flow_paths = ["flows"]\n')
    config = load_config(tmp_path)
    assert config.flow_paths == [tmp_path / "flows"]
    assert config.home == tmp_path


def test_expands_tilde(tmp_path):
    write_config(tmp_path, 'flow_paths = ["~"]\n')
    assert load_config(tmp_path).flow_paths == [Path.home()]


def test_missing_file_names_path(tmp_path):
    with pytest.raises(ConfigError, match="config.toml"):
        load_config(tmp_path)


def test_invalid_toml_names_path(tmp_path):
    write_config(tmp_path, "flow_paths = [\n")
    with pytest.raises(ConfigError, match="config.toml"):
        load_config(tmp_path)


def test_flow_paths_must_be_list_of_strings(tmp_path):
    write_config(tmp_path, "flow_paths = 3\n")
    with pytest.raises(ConfigError, match="flow_paths"):
        load_config(tmp_path)


def test_missing_flow_dir_names_it(tmp_path):
    write_config(tmp_path, 'flow_paths = ["nope"]\n')
    with pytest.raises(ConfigError, match="nope"):
        load_config(tmp_path)


def test_opener_optional(tmp_path):
    write_config(tmp_path, "flow_paths = []\n")
    assert load_config(tmp_path).opener is None
    write_config(tmp_path, 'flow_paths = []\nopener = "xdg-open"\n')
    assert load_config(tmp_path).opener == "xdg-open"


def test_home_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv("FLOW_FACTORY_HOME", str(tmp_path))
    assert factory_home() == tmp_path
    monkeypatch.delenv("FLOW_FACTORY_HOME")
    assert factory_home() == Path.home() / ".flow-factory"
