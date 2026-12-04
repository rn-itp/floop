# ABOUTME: A Textual `Log` that draws each http(s) URL as a coloured, underlined link and opens
# ABOUTME: it with the app's opener on a click (OSC 8 link in the style, so Cmd+click works too).
from rich.style import Style
from rich.text import Text
from textual import events
from textual.strip import Strip
from textual.widgets import Log

from floop import graph_view
from floop.run_detail import url_spans
from floop.tui.styles import LINK


class LinkLog(Log):
    def _render_line_strip(self, y: int, rich_style: Style) -> Strip:
        strip = super()._render_line_strip(y, rich_style)
        line = self._process_line(self._lines[y])
        spans = url_spans(line)
        if not spans:
            return strip
        text = Text(line, no_wrap=True)
        text.stylize(rich_style)
        for start, end in spans:
            text.stylize(Style(link=line[start:end], underline=True, color=LINK), start, end)
        return Strip(text.render(self.app.console), strip.cell_length)

    def on_click(self, event: events.Click) -> None:
        url = event.style.link
        if url:
            self.app.run_opener([graph_view.opener_command(self.app.config), url])
