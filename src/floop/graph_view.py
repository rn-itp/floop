# ABOUTME: Views of a flow's graph: a plain edge list (readable with loops), Mermaid text, and a
# ABOUTME: local HTML page loading the vendored mermaid.js from its folder; nothing leaves the host.
import html
import shutil
import sys
from importlib import resources
from pathlib import Path

from floop.config import Config

MERMAID_JS = "mermaid.min.js"
"""The vendored library's file name, in the package's `vendor/` and next to the pages."""


def edge_list(graph) -> str:
    targets: dict[str, list[str]] = {}
    for edge in graph.edges:
        targets.setdefault(edge.source, []).append(edge.target)
    order: list[str] = []
    queue = ["__start__"]
    while queue:
        node = queue.pop(0)
        if node in order or node not in targets:
            continue
        order.append(node)
        queue.extend(targets[node])
    order += [n for n in targets if n not in order]
    return "\n".join(f"{n} -> {' | '.join(targets[n])}" for n in order)


def mermaid_text(graph) -> str:
    return graph.draw_mermaid()


def html_page(mermaid: str, title: str) -> str:
    """The page; it loads the library from `MERMAID_JS` in its own folder (`write_page`)."""
    return (
        '<!doctype html>\n<html><head><meta charset="utf-8">'
        f"<title>{html.escape(title)}</title></head><body>\n"
        f'<pre class="mermaid">\n{html.escape(mermaid)}\n</pre>\n'
        f'<script src="{MERMAID_JS}"></script>\n'
        "<script>mermaid.initialize({startOnLoad: true});</script>\n"
        "</body></html>\n"
    )


def write_page(page: Path, mermaid: str, title: str) -> None:
    """Write the page, and the vendored library next to it unless a copy of the same size is
    already there (one copy for every page in the folder)."""
    page.parent.mkdir(parents=True, exist_ok=True)
    library = page.parent / MERMAID_JS
    with resources.as_file(resources.files("floop") / "vendor" / MERMAID_JS) as vendored:
        if not library.is_file() or library.stat().st_size != vendored.stat().st_size:
            shutil.copyfile(vendored, library)
    page.write_text(html_page(mermaid, title), encoding="utf-8")


def opener_command(config: Config) -> str:
    if config.opener:
        return config.opener
    if sys.platform == "darwin":
        return "open"
    version = Path("/proc/version")
    if version.is_file() and "microsoft" in version.read_text().lower():
        return "wslview"
    return "xdg-open"
