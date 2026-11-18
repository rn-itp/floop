# ABOUTME: E2E test of `floop tui` in a real pseudo-terminal (not the headless driver): ctrl+e in
# ABOUTME: the answer form suspends the TUI, runs $EDITOR on the note, and the answer carries it.
import fcntl
import os
import pty
import select
import struct
import sys
import termios
import time

import pytest

from .test_cli_runs import run_id_of

pytestmark = pytest.mark.e2e


def read_for(fd: int, seconds: float) -> bytes:
    out = b""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        ready, _, _ = select.select([fd], [], [], 0.1)
        if ready:
            try:
                out += os.read(fd, 65536)
            except OSError:
                break
    return out


def test_ctrl_e_writes_the_note_in_the_editor(ff, ff_home, tmp_path):
    run_id = run_id_of(ff("run", "toy", "--rounds", "1", "--alias", "edit-me"))
    editor = tmp_path / "editor.sh"
    editor.write_text('#!/bin/sh\nprintf "line one\\nline two\\n" > "$1"\n')
    editor.chmod(0o755)
    env = {
        **os.environ,
        "FLOOP_HOME": str(ff_home),
        "VISUAL": str(editor),
        "TERM": "xterm-256color",
        "COLUMNS": "130",
        "LINES": "34",
    }
    pid, fd = pty.fork()
    if pid == 0:
        os.execve(sys.executable, [sys.executable, "-m", "floop.cli", "tui"], env)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 34, 130, 0, 0))
    try:
        read_for(fd, 4)  # the overview, cursor on the waiting run
        os.write(fd, b"a")
        read_for(fd, 3)  # the answer form, focus in the note
        os.write(fd, b"\x05")  # ctrl+e
        read_for(fd, 3)
        os.write(fd, b"\r")  # answer
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            read_for(fd, 0.5)
            # check=False: a show that reads the run while the answer lands can find it
            # waiting with its gate already gone, and exits 1.
            if "status   done" in ff("show", run_id, check=False).stdout:
                break
        node = ff("show", run_id, "--node", "human_check").stdout
        assert "line one\\nline two" in node
    finally:
        os.write(fd, b"q")
        read_for(fd, 2)
        try:
            os.kill(pid, 9)
        except ProcessLookupError:
            pass
        os.waitpid(pid, 0)
