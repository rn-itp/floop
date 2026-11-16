# ABOUTME: Helpers for the guide tests: find `flow-factory` command lines in markdown, split them
# ABOUTME: into command path and options, and extract the config example from docs/setup.md.
import re
import shlex

from .conftest import REPO

SETUP = REPO / "docs" / "setup.md"
GUIDES = [REPO / "README.md", SETUP, REPO / "docs" / "usage.md"]

_FENCE = re.compile(r"^```[\w-]*\n(.*?)^```", re.DOTALL | re.MULTILINE)
_COMMAND = re.compile(r"^(?:uv run )?(flow-factory\b(?![-\w]).*)$")


def _fenced_blocks(markdown: str) -> list[str]:
    return _FENCE.findall(markdown)


def _strip_comment(line: str) -> str:
    """Drop a trailing `# comment` (a `#` outside quotes that starts a word)."""
    quote = ""
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1].isspace()):
            return line[:i].rstrip()
    return line.rstrip()


def command_lines(markdown: str) -> list[str]:
    """The `flow-factory ...` commands in fenced blocks, continuations joined, comments and a
    leading `uv run` removed."""
    found = []
    for block in _fenced_blocks(markdown):
        joined = re.sub(r"\\\n\s*", "", block)
        for raw in joined.splitlines():
            match = _COMMAND.match(_strip_comment(raw.strip()))
            if match:
                found.append(match.group(1).strip())
    return found


def split_command(line: str) -> tuple[str, list[str]]:
    """(`delete`, ["--yes"]) or (`run implement-review`, [...]): the command path and the
    names of the --options in a `flow-factory` line."""
    tokens = shlex.split(line)[1:]
    path = tokens[:1]
    if path == ["run"] and len(tokens) > 1 and re.fullmatch(r"[a-z][\w-]*", tokens[1]):
        path = tokens[:2]
    options = [t.split("=", 1)[0] for t in tokens[len(path) :] if t.startswith("--")]
    return " ".join(path), options


def config_example(markdown: str) -> str:
    """The first ```toml block of the guide, with `# key = value` lines uncommented (optional
    keys the example shows as comments)."""
    block = re.search(r"^```toml\n(.*?)^```", markdown, re.DOTALL | re.MULTILINE)
    assert block, "no toml block"
    lines = [re.sub(r"^# ([a-z_]+ = )", r"\1", line) for line in block.group(1).splitlines()]
    return "\n".join(lines) + "\n"
