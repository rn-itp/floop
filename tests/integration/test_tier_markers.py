# ABOUTME: Integration test for the conftest tier-marker check, on a real pytest run in a
# ABOUTME: subprocess: a test without unit/integration/e2e fails collection; a marked one passes.
import subprocess
import sys

import pytest

from ..conftest import REPO

pytestmark = pytest.mark.integration


def collect(folder, source: str) -> subprocess.CompletedProcess:
    (folder / "test_x.py").write_text(source)
    (folder / "pytest.ini").write_text("[pytest]\nmarkers =\n    unit\n    integration\n    e2e\n")
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "tests.conftest", "-c", str(folder / "pytest.ini")]
        + ["--rootdir", str(folder), "--co", "-q", "-m", "unit", str(folder / "test_x.py")],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_a_test_without_a_tier_marker_fails_collection(tmp_path):
    done = collect(tmp_path, "def test_bare():\n    pass\n")
    assert done.returncode == pytest.ExitCode.USAGE_ERROR
    assert "tests without a tier marker (unit, integration, e2e):" in done.stderr
    assert "test_x.py::test_bare" in done.stderr


def test_a_test_with_a_tier_marker_is_collected(tmp_path):
    marked = "import pytest\n\npytestmark = pytest.mark.unit\n\n\ndef test_marked():\n    pass\n"
    done = collect(tmp_path, marked)
    assert done.returncode == 0, done.stderr
    assert "test_x.py::test_marked" in done.stdout
