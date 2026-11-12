# ABOUTME: Unit tests for loading the factory config (config.toml in the factory home).
# ABOUTME: Uses real files in a temp dir; errors must name the config file.
from pathlib import Path

import pytest

from flow_factory.config import ConfigError, IsolationProfile, factory_home, load_config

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


def test_isolation_profiles_map_names_to_executors(tmp_path):
    write_config(tmp_path, 'flow_paths = []\n[isolation.workspace-readwrite]\nexecutor = "local"\n')
    config = load_config(tmp_path)
    assert config.isolation == {"workspace-readwrite": IsolationProfile(executor="local")}


def test_no_isolation_profiles_by_default(tmp_path):
    write_config(tmp_path, "flow_paths = []\n")
    assert load_config(tmp_path).isolation == {}


def test_isolation_profile_needs_executor(tmp_path):
    write_config(tmp_path, "flow_paths = []\n[isolation.rw]\n")
    with pytest.raises(ConfigError, match="isolation.rw"):
        load_config(tmp_path)


def test_isolation_profile_unknown_key_refused(tmp_path):
    write_config(tmp_path, 'flow_paths = []\n[isolation.rw]\nexecutor = "local"\nmout = "ro"\n')
    with pytest.raises(ConfigError, match="mout"):
        load_config(tmp_path)


def test_isolation_executor_not_available_refused(tmp_path):
    write_config(tmp_path, 'flow_paths = []\n[isolation.rw]\nexecutor = "sbx"\n')
    with pytest.raises(ConfigError, match="sbx"):
        load_config(tmp_path)


def test_model_override_optional(tmp_path):
    write_config(tmp_path, "flow_paths = []\n")
    assert load_config(tmp_path).model_override is None
    write_config(tmp_path, 'flow_paths = []\nmodel_override = "haiku"\n')
    assert load_config(tmp_path).model_override == "haiku"


def test_model_override_must_be_a_string(tmp_path):
    write_config(tmp_path, "flow_paths = []\nmodel_override = 3\n")
    with pytest.raises(ConfigError, match="model_override"):
        load_config(tmp_path)


def test_command_timeout_defaults_to_ten_minutes(tmp_path):
    write_config(tmp_path, "flow_paths = []\n")
    assert load_config(tmp_path).command_timeout_min == 10
    write_config(tmp_path, "flow_paths = []\ncommand_timeout_min = 2.5\n")
    assert load_config(tmp_path).command_timeout_min == 2.5


@pytest.mark.parametrize("value", ["0", "-1", '"10"', "true"])
def test_command_timeout_must_be_a_positive_number(tmp_path, value):
    write_config(tmp_path, f"flow_paths = []\ncommand_timeout_min = {value}\n")
    with pytest.raises(ConfigError, match="command_timeout_min"):
        load_config(tmp_path)


def test_compaction_thresholds_have_defaults(tmp_path):
    write_config(tmp_path, "flow_paths = []\n")
    config = load_config(tmp_path)
    assert (config.compact_above_tokens, config.compact_before_gate_above_tokens) == (
        150_000,
        50_000,
    )
    write_config(
        tmp_path,
        "flow_paths = []\ncompact_above_tokens = 1000\ncompact_before_gate_above_tokens = 10\n",
    )
    config = load_config(tmp_path)
    assert (config.compact_above_tokens, config.compact_before_gate_above_tokens) == (1000, 10)


@pytest.mark.parametrize("key", ["compact_above_tokens", "compact_before_gate_above_tokens"])
@pytest.mark.parametrize("value", ["0", "1.5", '"x"', "true"])
def test_compaction_thresholds_must_be_positive_integers(tmp_path, key, value):
    write_config(tmp_path, f"flow_paths = []\n{key} = {value}\n")
    with pytest.raises(ConfigError, match=key):
        load_config(tmp_path)
