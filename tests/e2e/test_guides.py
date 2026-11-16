# ABOUTME: E2E check that every `flow-factory` command line in the README and the two guides
# ABOUTME: names a real command and only options its --help lists (no LLM, the CLI as a process).
import pytest

from ..guides import GUIDES, command_lines, split_command

pytestmark = pytest.mark.e2e

REQUIRED = ("list", "run", "status", "show", "respond", "resume", "delete", "graph")
LINES = [(g.name, line) for g in GUIDES for line in command_lines(g.read_text())]


@pytest.mark.parametrize(("guide", "line"), LINES, ids=[f"{g}: {line}" for g, line in LINES])
def test_command_line_is_real(ff, guide, line):
    path, options = split_command(line)
    help_text = ff(*path.split(), "--help").stdout
    missing = [o for o in options if o not in help_text]
    assert not missing, f"{guide}: `{line}` uses options not in `{path} --help`: {missing}"


def test_guides_cover_every_command():
    used = {split_command(line)[0].split()[0] for _, line in LINES}
    assert set(REQUIRED) <= used, f"no example for: {sorted(set(REQUIRED) - used)}"
