# ABOUTME: Integration tests for write-once artifacts in a run folder: relative paths come back,
# ABOUTME: a second write of the same name fails, and names cannot escape the artifacts dir.
import subprocess
import sys

import pytest

from floop.context import ArtifactExistsError, FlowContext

pytestmark = pytest.mark.integration


def make_ctx(tmp_path):
    return FlowContext(run_id="toy-1", run_dir=tmp_path / "runs" / "toy-1", args=None)


def test_write_returns_relative_path(tmp_path):
    ctx = make_ctx(tmp_path)
    rel = ctx.write_artifact("count-r1.txt", "1")
    assert rel == "artifacts/count-r1.txt"
    assert ctx.artifact_path(rel).read_text() == "1"
    assert ctx.artifact_path(rel) == tmp_path / "runs" / "toy-1" / "artifacts" / "count-r1.txt"


def test_bytes_content(tmp_path):
    ctx = make_ctx(tmp_path)
    rel = ctx.write_artifact("blob.bin", b"\x00\x01")
    assert ctx.artifact_path(rel).read_bytes() == b"\x00\x01"


def test_write_once(tmp_path):
    ctx = make_ctx(tmp_path)
    ctx.write_artifact("a.txt", "1")
    with pytest.raises(ArtifactExistsError):
        ctx.write_artifact("a.txt", "2")
    assert ctx.artifact_path("artifacts/a.txt").read_text() == "1"


@pytest.mark.parametrize("name", ["../x", "a/b", "a\\b", "..", ""])
def test_rejects_unsafe_names(tmp_path, name):
    with pytest.raises(ValueError):
        make_ctx(tmp_path).write_artifact(name, "x")


def test_no_run_context_cannot_write(tmp_path):
    with pytest.raises(ValueError):
        FlowContext(run_id=None, run_dir=None, args=None).write_artifact("a.txt", "x")


def test_identical_repeat_write_is_noop(tmp_path):
    ctx = make_ctx(tmp_path)
    first = ctx.write_artifact("a.txt", "same")
    assert ctx.write_artifact("a.txt", "same") == first
    assert ctx.artifact_path(first).read_text() == "same"


# Writes the same text artifact twice in a run folder given as argv[1].
WRITE_TWICE = """
import sys
from pathlib import Path
from floop.context import FlowContext
ctx = FlowContext(run_id="r", run_dir=Path(sys.argv[1]), args=None)
ctx.write_artifact("a.txt", "café")
ctx.write_artifact("a.txt", "café")
"""


def test_text_is_written_as_utf8_whatever_the_locale(tmp_path):
    # Any use of the locale's encoding is an error here: on a Latin-1 locale the second,
    # identical write was refused.
    result = subprocess.run(
        [sys.executable, "-X", "warn_default_encoding", "-W", "error::EncodingWarning"]
        + ["-c", WRITE_TWICE, str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert (result.returncode, result.stderr) == (0, "")
    assert (tmp_path / "artifacts" / "a.txt").read_bytes() == "café".encode()
