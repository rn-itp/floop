# ABOUTME: Integration tests for scripts/demo_reset.sh on a copy of the script with its own demo/:
# ABOUTME: a fresh repo with one baseline commit, and a planted demo/.git is never copied.
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "demo_reset.sh"


@pytest.fixture
def root(tmp_path):
    """A stand-in floop checkout: scripts/demo_reset.sh and a demo/ with one file."""
    root = tmp_path / "floop"
    (root / "scripts").mkdir(parents=True)
    shutil.copy2(SCRIPT, root / "scripts" / "demo_reset.sh")
    (root / "demo" / "src").mkdir(parents=True)
    (root / "demo" / "src" / "App.java").write_text("class App {}\n")
    return root


def reset(root, target):
    return subprocess.run(
        [str(root / "scripts" / "demo_reset.sh"), str(target)], capture_output=True, text=True
    )


def test_the_copy_is_a_fresh_repo_with_a_baseline_commit(root, tmp_path):
    target = tmp_path / "demo-copy"
    done = reset(root, target)
    assert done.returncode == 0, done.stderr
    assert (target / "src" / "App.java").read_text() == "class App {}\n"
    log = subprocess.run(
        ["git", "-C", str(target), "log", "--format=%s"], capture_output=True, text=True
    )
    assert log.stdout == "chore: baseline of the library-loans demo\n"


def test_a_planted_demo_git_folder_is_not_copied_and_its_hooks_never_run(root, tmp_path):
    planted = root / "demo" / ".git"
    subprocess.run(["git", "init", "-q", str(root / "demo")], check=True)
    hook = planted / "hooks" / "post-commit"
    hook.write_text(f"#!/bin/sh\ntouch {tmp_path / 'hook-ran'}\n")
    hook.chmod(0o755)
    (planted / "planted").write_text("x")
    target = tmp_path / "demo-copy"
    done = reset(root, target)
    assert done.returncode == 0, done.stderr
    assert not (tmp_path / "hook-ran").exists()
    assert not (target / ".git" / "planted").exists()
