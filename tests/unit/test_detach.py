# ABOUTME: Unit tests for the pure part of --detach: the argv of the background process for a
# ABOUTME: new run, a respond and a resume, and the run.log header line.
import sys
from datetime import datetime

import pytest

from floop.detach import drive_argv, header_line

pytestmark = pytest.mark.unit

BASE = [sys.executable, "-m", "floop.cli", "_drive", "r1"]


def test_start_argv():
    assert drive_argv("r1", start=True) == [*BASE, "--start"]


def test_respond_argv_carries_the_answer_as_json():
    assert drive_argv("r1", answer={"decision": "approve", "note": "ok"}) == [
        *BASE,
        "--answer",
        '{"decision": "approve", "note": "ok"}',
    ]


def test_resume_argv_has_no_flags():
    assert drive_argv("r1") == BASE


def test_a_forced_resume_passes_force():
    assert drive_argv("r1", force=True) == [*BASE, "--force"]


def test_header_line():
    now = datetime(2026, 11, 17, 13, 9, 50)
    assert header_line("respond", 42, now) == "--- 2026-11-17T13:09:50 respond (pid 42)"
