# ABOUTME: Unit tests for the guide checks: finding `flow-factory` command lines in markdown, and
# ABOUTME: that the config example in docs/setup.md is accepted by load_config (no drift).
import dataclasses
import tomllib

import pytest

from flow_factory.config import Config, load_config

from ..guides import SETUP, command_lines, config_example, split_command

pytestmark = pytest.mark.unit


def test_finds_commands_only_in_fenced_blocks():
    text = "flow-factory list\n\n```bash\nflow-factory status\nls -l\n```\n\nflow-factory show x\n"
    assert command_lines(text) == ["flow-factory status"]


def test_accepts_uv_run_prefix_and_other_fence_languages():
    text = "```sh\nuv run flow-factory list\n```\n```\nflow-factory graph toy\n```\n"
    assert command_lines(text) == ["flow-factory list", "flow-factory graph toy"]


def test_joins_backslash_continuations():
    text = "```bash\nflow-factory run toy \\\n  --rounds 3 \\\n  --sleep 0\n```\n"
    assert command_lines(text) == ["flow-factory run toy --rounds 3 --sleep 0"]


def test_ignores_comments_but_not_a_hash_inside_quotes():
    text = (
        "```bash\n"
        "flow-factory list   # the flows\n"
        "# flow-factory status\n"
        'flow-factory run toy --x "a #b" # note\n'
        "```\n"
    )
    assert command_lines(text) == ["flow-factory list", 'flow-factory run toy --x "a #b"']


def test_ignores_lines_that_merely_mention_flow_factory():
    text = "```bash\necho flow-factory\nmkdir ~/.flow-factory\nflow-factory-x list\n```\n"
    assert command_lines(text) == []


def test_splits_a_plain_command():
    assert split_command("flow-factory delete --older-than 30d --yes") == (
        "delete",
        ["--older-than", "--yes"],
    )


def test_run_includes_the_flow_in_the_path():
    line = 'flow-factory run implement-review --project ~/p --test-cmd "mvn -B -q test"'
    assert split_command(line) == ("run implement-review", ["--project", "--test-cmd"])


def test_positionals_are_not_part_of_the_path():
    assert split_command("flow-factory respond <run-id> --set decision=approve") == (
        "respond",
        ["--set"],
    )
    assert split_command("flow-factory graph implement-review --open") == ("graph", ["--open"])


def test_option_with_equals_is_reduced_to_its_name():
    assert split_command("flow-factory delete --older-than=30d") == ("delete", ["--older-than"])


def test_run_without_a_flow():
    assert split_command("flow-factory run --help") == ("run", ["--help"])


def test_the_setup_config_example_is_accepted_by_load_config(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "flow-factory" / "flows").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    ff_home = tmp_path / "ff-home"
    ff_home.mkdir()
    (ff_home / "config.toml").write_text(config_example(SETUP.read_text()))
    config = load_config(ff_home)
    assert config.min_executor == "sbx"
    assert config.projects


def test_the_config_example_documents_every_key_config_py_accepts():
    data = tomllib.loads(config_example(SETUP.read_text()))
    top = {f.name for f in dataclasses.fields(Config)} - {"home", "projects", "isolation"}
    assert set(data) == top | {"isolation", "project"}
    assert {k for t in data["isolation"].values() for k in t} == {"executor", "mount"}
    assert {k for t in data["project"].values() for k in t} == {"template", "env"}


def test_config_example_uncomments_optional_keys():
    text = '```toml\n# prose here\n# opener = "open"\nmin_executor = "sbx"\n```\n'
    assert config_example(text) == '# prose here\nopener = "open"\nmin_executor = "sbx"\n'
