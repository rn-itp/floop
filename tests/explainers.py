# ABOUTME: Helpers for the explainer tests: the HTML pages in docs/explainers, the `floop`
# ABOUTME: commands they show, what they would load from the network, and their links to each other.
import html as html_lib
import re

from .conftest import REPO

EXPLAINERS = sorted((REPO / "docs" / "explainers").glob("*.html"))
EXAMPLE_FLOWS = REPO / "docs" / "examples" / "flows"
COMMANDS = {
    "list",
    "run",
    "status",
    "show",
    "respond",
    "resume",
    "graph",
    "delete",
    "tui",
    "sleep",
    "wake",
}

_SCRIPT = re.compile(r"<script\b[^>]*>(.*?)</script>", re.DOTALL)
_MARKUP = re.compile(r"</?(?:a|b|i|br|code|li|ul|span)\b[^>]*>")
_PIN = re.compile(r'<span class="pin"[^>]*>.*?</span>', re.DOTALL)
_COMMAND = re.compile(r"floop\s+([a-z][\w-]*)")
_REMOTE = [
    re.compile(r"""\bsrc\s*=\s*["']?(?:https?:)?//""", re.IGNORECASE),
    re.compile(r"""<link\b[^>]*\bhref\s*=\s*["']?(?:https?:)?//""", re.IGNORECASE),
    re.compile(r"""url\(\s*["']?(?:https?:)?//""", re.IGNORECASE),
    re.compile(r"""@import\s+["'](?:https?:)?//""", re.IGNORECASE),
]
_SHOWN = re.compile(
    r'<pre class="code"[^>]*\bdata-(file|from)="([^"]+)"[^>]*>(.*?)</pre>', re.DOTALL
)
_HREF = re.compile(r"""\bhref\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


def html_command_lines(page: str) -> list[str]:
    """The `floop <command> …` lines a page shows: in <pre> blocks, <code> elements, prose
    and script strings. Callout pins, shell and JS line continuations and comments are dropped."""
    scripts = "\n".join(_SCRIPT.findall(page))
    scripts = scripts.replace("\\\\\\n", " ")  # a shell `\` continuation inside a JS string
    scripts = scripts.replace("\\n", "\n")  # a newline inside a JS string
    # markup inside JS strings (innerHTML); a bare `<run>` there is a placeholder, not a tag
    scripts = html_lib.unescape(_MARKUP.sub("", scripts.replace("</code>", "\n")))
    markup = re.sub(r"\\\n\s*", "", _SCRIPT.sub("", _PIN.sub("", page)))  # `\` continuations
    markup = html_lib.unescape(re.sub(r"<[^>]+>", "", markup.replace("</code>", "\n")))
    found = []
    for line in [*markup.splitlines(), *scripts.splitlines()]:
        match = next((m for m in _COMMAND.finditer(line) if m.group(1) in COMMANDS), None)
        if match is None:
            continue
        command = re.split(r"\s#", line[match.start() :].split("'")[0])[0]
        command = " ".join(command.split()).rstrip(" .,;])")
        if command.count('"') % 2 and command.endswith('"'):
            command = command[:-1]  # the end of the JS string the command sits in
        found.append(command)
    return found


def remote_loads(page: str) -> list[str]:
    """Anything the page would fetch from another host: script/img sources, stylesheets, CSS
    url() and @import. Links the reader clicks are not loads."""
    return [m.group(0) for pattern in _REMOTE for m in pattern.finditer(page)]


def local_links(page: str) -> list[str]:
    """The page's links to other local files, without their #fragment."""
    links = []
    for target in _HREF.findall(page):
        if target.startswith("#") or re.match(r"^[a-z]+:|^//", target):
            continue
        links.append(target.split("#", 1)[0])
    return links


def shown_code(page: str) -> list[tuple[str, str, str]]:
    """The example code a page shows: (`file` or `from`, the path under docs/examples/flows,
    the text). `file` blocks show a whole file, `from` blocks a piece of one."""
    return [(kind, path, html_lib.unescape(text)) for kind, path, text in _SHOWN.findall(page)]
