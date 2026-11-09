# ABOUTME: Unit tests for the flow folder hash used to detect a flow that changed while a run
# ABOUTME: was paused. Real files in a temp dir.
import pytest

from flow_factory.flow_hash import flow_hash

pytestmark = pytest.mark.unit


@pytest.fixture
def flow_dir(tmp_path):
    d = tmp_path / "flow"
    d.mkdir()
    (d / "flow.py").write_text("x = 1\n")
    (d / "prompts").mkdir()
    (d / "prompts" / "a.md").write_text("hello\n")
    return d


def test_same_content_same_hash(flow_dir):
    assert flow_hash(flow_dir) == flow_hash(flow_dir)


def test_changed_byte_changes_hash(flow_dir):
    before = flow_hash(flow_dir)
    (flow_dir / "flow.py").write_text("x = 2\n")
    assert flow_hash(flow_dir) != before


def test_added_file_changes_hash(flow_dir):
    before = flow_hash(flow_dir)
    (flow_dir / "extra.py").write_text("")
    assert flow_hash(flow_dir) != before


def test_renamed_file_changes_hash(flow_dir):
    before = flow_hash(flow_dir)
    (flow_dir / "prompts" / "a.md").rename(flow_dir / "prompts" / "b.md")
    assert flow_hash(flow_dir) != before


def test_pycache_ignored(flow_dir):
    before = flow_hash(flow_dir)
    (flow_dir / "__pycache__").mkdir()
    (flow_dir / "__pycache__" / "flow.cpython-312.pyc").write_bytes(b"\x00")
    (flow_dir / "stray.pyc").write_bytes(b"\x00")
    assert flow_hash(flow_dir) == before
