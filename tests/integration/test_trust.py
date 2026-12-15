# ABOUTME: Integration tests for the trust record (trusted.json in the floop home): real files,
# ABOUTME: trust through symlinks keyed by the real path, and an atomic write.
import json

import pytest

from floop.config import Config
from floop.trust import is_trusted, trust, trusted_projects

pytestmark = pytest.mark.integration


def config_for(tmp_path) -> Config:
    return Config(home=tmp_path / "ff-home", opener=None)


def test_an_unknown_project_is_not_trusted_and_no_file_means_none(tmp_path):
    config = config_for(tmp_path)
    assert trusted_projects(config) == []
    assert not is_trusted(config, tmp_path)


def test_after_trust_the_project_is_trusted_and_only_that_one(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    config = config_for(tmp_path)
    trust(config, tmp_path / "a")
    assert is_trusted(config, tmp_path / "a")
    assert not is_trusted(config, tmp_path / "b")
    assert json.loads((config.home / "trusted.json").read_text()) == {
        "projects": [str((tmp_path / "a").resolve())]
    }


def test_trust_through_a_symlink_then_the_real_path_gives_one_entry(tmp_path):
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "real")
    config = config_for(tmp_path)
    trust(config, tmp_path / "link")
    trust(config, tmp_path / "real")
    assert trusted_projects(config) == [(tmp_path / "real").resolve()]
    assert is_trusted(config, tmp_path / "link")


def test_the_write_leaves_no_temporary_file(tmp_path):
    (tmp_path / "a").mkdir()
    config = config_for(tmp_path)
    trust(config, tmp_path / "a")
    assert [p.name for p in config.home.iterdir()] == ["trusted.json"]
