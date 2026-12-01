# ABOUTME: Unit tests for file_open.open_command: which program opens which file, whether the
# ABOUTME: terminal is needed, and how an artifact is kept read-only.
from pathlib import Path

import pytest

from floop.file_open import gate_files, open_command

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "name",
    ["a.md", "a.mdx", "a.txt", "a.patch", "a.diff", "a.log", "a.json", "a.jsonl", "a.toml"]
    + ["a.yaml", "a.yml", "a.py", "a.sh", "NOTES", "PLAN.MD", "x.JSON"],
)
def test_text_goes_to_the_editor_with_the_terminal(name):
    cmd = open_command(Path("/r") / name, "open", ["vim"])
    assert cmd.suspend
    assert cmd.argv == ["vim", "-R", f"/r/{name}"]
    assert not cmd.read_only_copy


@pytest.mark.parametrize("name", ["p.html", "p.HTM", "a.pdf", "a.png", "a.jpg", "a.svg", "a.bin"])
def test_everything_else_goes_to_the_opener(name):
    cmd = open_command(Path("/r") / name, "xdg-open", ["vim"])
    assert cmd.argv == ["xdg-open", f"/r/{name}"]
    assert not cmd.suspend and not cmd.read_only_copy


@pytest.mark.parametrize("editor", ["vi", "vim", "nvim", "view"])
def test_the_vi_family_gets_read_only(editor):
    cmd = open_command(Path("/r/a.md"), "open", [f"/usr/bin/{editor}"])
    assert cmd.argv == [f"/usr/bin/{editor}", "-R", "/r/a.md"]


def test_another_editor_opens_a_read_only_copy():
    cmd = open_command(Path("/r/a.md"), "open", ["nano"])
    assert cmd.argv == ["nano", "/r/a.md"]
    assert cmd.suspend and cmd.read_only_copy


def test_an_editor_with_arguments_keeps_them():
    cmd = open_command(Path("/r/a.md"), "open", ["code", "--wait"])
    assert cmd.argv == ["code", "--wait", "/r/a.md"]
    assert cmd.read_only_copy


def test_gate_files_lists_pages_first_keeping_the_rest_in_order():
    payload = {"artifacts": {"diff": "a/x.patch", "plan": "a/plan.HTML", "log": "a/y.log"}}
    files = gate_files(payload, Path("/run"))
    assert files == [
        ("plan: a/plan.HTML", Path("/run/a/plan.HTML")),
        ("diff: a/x.patch", Path("/run/a/x.patch")),
        ("log: a/y.log", Path("/run/a/y.log")),
    ]


def test_gate_files_without_artifacts_is_empty():
    assert gate_files({"message": "m"}, Path("/run")) == []
