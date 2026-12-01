# ABOUTME: The logo as a Textual widget: static with chosen eyes, or animated with the logo frames
# ABOUTME: driven by one timer that is stopped when the widget unmounts.
from textual.timer import Timer
from textual.widgets import Static

from floop import logo
from floop.logo import Eye, Size


class LogoView(Static):
    def __init__(
        self,
        logo_size: Size,
        *,
        animated: bool = False,
        eyes: tuple[Eye, Eye] = logo.STATIC_EYES,
        id: str | None = None,
    ) -> None:
        super().__init__(id=id)
        self.logo_size = logo_size
        self.animated = animated
        self.eyes = eyes
        self.frame = 0
        self.timer: Timer | None = None
        rows = logo.logo_rows(logo_size)
        self.styles.width = len(rows[0])
        self.styles.height = len(rows)

    def on_mount(self) -> None:
        if self.animated:
            self.show_frame()
        else:
            self.set_eyes(*self.eyes)

    def on_unmount(self) -> None:
        if self.timer is not None:
            self.timer.stop()
            self.timer = None

    def set_eyes(self, left: Eye, right: Eye) -> None:
        self.eyes = (left, right)
        self.update(logo.logo_text(self.logo_size, left, right))

    def rows(self) -> list[str]:
        """The rows shown now, as plain text."""
        return logo.logo_rows(self.logo_size, *self.eyes)

    def show_frame(self) -> None:
        left, right, ms = logo.FRAMES[self.frame]
        self.set_eyes(left, right)
        self.frame = (self.frame + 1) % len(logo.FRAMES)
        self.timer = self.set_timer(ms / 1000, self.show_frame)
