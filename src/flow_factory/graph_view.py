# ABOUTME: Views of a flow's graph: a plain edge list (readable with loops), Mermaid text, and a
# ABOUTME: self-contained HTML page with the vendored mermaid.js inlined; nothing leaves the host.
import html
import sys
from importlib import resources
from pathlib import Path

from flow_factory.config import Config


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
    library = resources.files("flow_factory").joinpath("vendor/mermaid.min.js").read_text()
    return (
        '<!doctype html>\n<html><head><meta charset="utf-8">'
        f"<title>{html.escape(title)}</title></head><body>\n"
        f'<pre class="mermaid">\n{html.escape(mermaid)}\n</pre>\n'
        f"<script>{library}</script>\n"
        "<script>mermaid.initialize({startOnLoad: true});</script>\n"
        "</body></html>\n"
    )


def opener_command(config: Config) -> str:
    if config.opener:
        return config.opener
    if sys.platform == "darwin":
        return "open"
    version = Path("/proc/version")
    if version.is_file() and "microsoft" in version.read_text().lower():
        return "wslview"
    return "xdg-open"
