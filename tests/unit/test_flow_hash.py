# ABOUTME: Unit tests for the flow folder hash used to detect a flow that changed while a run
# ABOUTME: was paused. Real files in a temp dir.
import pytest

from floop.flow_hash import flow_hash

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


def test_hidden_files_and_folders_ignored(flow_dir):
    before = flow_hash(flow_dir)
    (flow_dir / ".DS_Store").write_bytes(b"\x00")
    (flow_dir / "prompts" / ".a.md.swp").write_bytes(b"\x00")
    (flow_dir / ".pytest_cache").mkdir()
    (flow_dir / ".pytest_cache" / "README.md").write_text("cache\n")
    assert flow_hash(flow_dir) == before


def test_a_dot_in_a_visible_name_still_counts(flow_dir):
    before = flow_hash(flow_dir)
    (flow_dir / "prompts" / "b.v2.md").write_text("x\n")
    assert flow_hash(flow_dir) != before


def test_a_flow_inside_a_hidden_folder_still_hashes_its_files(tmp_path):
    flow = tmp_path / ".floop" / "flows" / "f"
    flow.mkdir(parents=True)
    (flow / "flow.py").write_text("x = 1\n")
    before = flow_hash(flow)
    (flow / "flow.py").write_text("x = 2\n")
    assert flow_hash(flow) != before
