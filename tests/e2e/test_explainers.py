# ABOUTME: E2E check that every `floop` command the HTML explainers show names a real command
# ABOUTME: and only options its --help lists (no LLM, the CLI as a process).
from pathlib import Path

import pytest

from ..conftest import DEV, EXAMPLES
from ..explainers import EXAMPLE_FLOWS, EXPLAINERS, html_command_lines
from ..guides import split_command

pytestmark = pytest.mark.e2e


@pytest.fixture
def ff_home(tmp_path: Path) -> Path:
    """The shipped, example and floop-dev flows, so `run <flow> --help` works for all."""
    home = tmp_path / "ff-home"
    home.mkdir()
    paths = ", ".join(f'"{p.as_posix()}"' for p in (EXAMPLES, EXAMPLE_FLOWS, DEV))
    (home / "config.toml").write_text(f"flow_paths = [{paths}]\n")
    return home


LINES = [(p.name, line) for p in EXPLAINERS for line in html_command_lines(p.read_text())]


def test_the_explainers_show_commands():
    assert len(LINES) >= 10


@pytest.mark.parametrize(("page", "line"), LINES, ids=[f"{p}: {line}" for p, line in LINES])
def test_command_is_real(ff, page, line):
    path, options = split_command(line)
    help_text = ff(*path.split(), "--help").stdout
    missing = [o for o in options if o not in help_text]
    assert not missing, f"{page}: `{line}` uses options not in `{path} --help`: {missing}"
