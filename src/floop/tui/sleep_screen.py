# ABOUTME: The TUI's sleep / wake screen: starts `floop sleep` or `floop wake` in the background
# ABOUTME: and shows each gathered run's status live, with a progress bar, until all settled.
import os
import sqlite3
import subprocess
import threading
import time

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import ProgressBar, Static

from floop import db, sleep_wake
from floop.gate_form import sleep_argv, wake_argv
from floop.logo import Eye
from floop.overview import status_text
from floop.run_status import run_display_status
from floop.tui.logo_view import LogoView
from floop.tui.styles import STATUS_STYLES

REFRESH_S = 0.5
TITLES = {"sleep": "Going to sleep", "wake": "Waking up"}


class SleepScreen(Screen):
    """Gathers the runs (running ones for a sleep, asleep ones for a wake) and follows them in
    factory.db. The command runs in its own session: leaving the screen or quitting the TUI
    does not stop it (the runs' processes do the stopping anyway)."""

    BINDINGS = [Binding("escape", "app.pop_screen", "Back")]

    def __init__(self, kind: sleep_wake.Kind, run_ids: list[str], one: bool = False) -> None:
        super().__init__(id="sleep")
        self.kind = kind
        self.run_ids = run_ids
        self.one = one
        self.skipped: set[str] = set()
        self.proc: subprocess.Popen | None = None

    def compose(self) -> ComposeResult:
        with Horizontal(id="run-top"):
            yield Static(TITLES[self.kind], id="header")
            yield Static("esc back", id="header-keys")
        with Vertical(id="sleep-body"):
            yield LogoView("full", eyes=self.eyes(settled=False), id="sleep-logo")
            yield Static(id="sleep-runs")
            yield ProgressBar(total=len(self.run_ids), show_eta=False, id="sleep-progress")
            yield Static(id="sleep-end")

    def eyes(self, settled: bool) -> tuple[Eye, Eye]:
        """Open (centre) while runs go to sleep or after they woke; shut once asleep."""
        shut = settled == (self.kind == "sleep")
        return ("shut", "shut") if shut else ("centre", "centre")

    def on_mount(self) -> None:
        conn = self.app.conn
        if self.kind == "wake":
            runs = [db.get_run(conn, run_id) for run_id in self.run_ids]
            # The same rule as `floop wake`, which leaves these runs asleep.
            self.skipped = {r.id for r in runs if r is not None and sleep_wake.flow_changed(r)}
        if self.kind == "wake":
            argv = wake_argv()
        else:
            argv = sleep_argv(self.run_ids[0] if self.one else None)
        self.proc = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={**os.environ, "FLOOP_HOME": str(self.app.config.home)},
            start_new_session=True,
        )
        # Reaps it whenever it ends, also after this screen is gone (it is not stopped then).
        threading.Thread(target=self.proc.wait, daemon=True).start()
        self.refresh_runs()
        self.set_interval(REFRESH_S, self.refresh_runs)

    def refresh_runs(self) -> None:
        try:
            runs = {run_id: db.get_run(self.app.conn, run_id) for run_id in self.run_ids}
        except sqlite3.Error as exc:
            self.app.database_failed(exc)
            return
        self.app.database_ok()
        now = time.time()
        lines = Text()
        settled = 0
        skipped_refs = []
        first_ref = ""
        for run_id in self.run_ids:
            run = runs[run_id]
            status = "deleted" if run is None else run_display_status(run, now)
            ref = run_id if run is None else sleep_wake.ref(run)
            first_ref = first_ref or ref
            skipped = run_id in self.skipped
            if skipped:
                skipped_refs.append(ref)
            if sleep_wake.settled(self.kind, status, skipped):
                settled += 1
            note = "  skipped: its flow changed" if skipped else ""
            flow = "" if run is None else run.flow
            if lines:
                lines.append("\n")
            lines.append(f"{status_text(status):<12}", style=STATUS_STYLES.get(status, ""))
            lines.append(f" {ref:<28} {flow}{note}")
        self.query_one("#sleep-runs", Static).update(lines)
        self.query_one("#sleep-logo", LogoView).set_eyes(*self.eyes(settled == len(self.run_ids)))
        self.query_one("#sleep-progress", ProgressBar).update(progress=settled)
        end = self.query_one("#sleep-end", Static)
        exit_code = None if self.proc is None else self.proc.poll()
        if settled == len(self.run_ids):
            end.update(
                sleep_wake.screen_end(self.kind, skipped_refs, first_ref if self.one else None)
            )
        elif exit_code not in (None, 0):
            end.update(f"floop {self.kind} exited {exit_code}; see floop status")
