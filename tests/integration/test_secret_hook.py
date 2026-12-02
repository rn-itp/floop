# ABOUTME: Integration tests for scripts/git-hooks/pre-commit on a temp git repo: a staged secret
# ABOUTME: stops the commit, a clean change goes through. Needs gitleaks on PATH.
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("gitleaks") is None, reason="gitleaks is not installed"),
]

HOOKS = Path(__file__).resolve().parents[2] / "scripts" / "git-hooks"
# Joined at run time (a call, not `+`, which Python folds when it compiles), so neither this file
# nor its .pyc holds a token-shaped string for `just secrets` to find.
FAKE_TOKEN = "".join(["ghp_", "Zq7Lm2Xv9Rt4Kp8Wn3Yb6Hc1Jd5Fs0Ga", "Te4U"])


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    argv = ["git", "-c", f"core.hooksPath={HOOKS}", "-c", "core.fsmonitor=false", *args]
    return subprocess.run(argv, cwd=repo, capture_output=True, text=True, timeout=60)


def new_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    assert git(repo, "init", "-q").returncode == 0
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "user.name", "Test")
    return repo


def test_a_staged_secret_stops_the_commit(tmp_path):
    repo = new_repo(tmp_path)
    (repo / "settings.py").write_text(f'GITHUB_TOKEN = "{FAKE_TOKEN}"\n')
    git(repo, "add", "settings.py")
    done = git(repo, "commit", "-q", "-m", "add settings")
    assert done.returncode != 0
    assert "leaks found" in done.stdout + done.stderr
    assert git(repo, "rev-parse", "--verify", "-q", "HEAD").returncode != 0


def test_a_clean_change_is_committed(tmp_path):
    repo = new_repo(tmp_path)
    (repo / "notes.md").write_text("Nothing secret here.\n")
    git(repo, "add", "notes.md")
    done = git(repo, "commit", "-q", "-m", "add notes")
    assert done.returncode == 0, done.stderr
