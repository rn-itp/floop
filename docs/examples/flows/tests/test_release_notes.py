# ABOUTME: Tests for the release-notes flow: its pure modules (loaded the way the factory loads
# ABOUTME: them) and one real run through the CLI, with a throwaway factory home and git repo.
import importlib
import os
import subprocess
from pathlib import Path

from langgraph.graph import END

from floop.discovery import load_flow

FLOWS = Path(__file__).parent.parent
load_flow("release-notes", FLOWS / "release_notes")
routes = importlib.import_module("floop_flows.release_notes.routes")
render = importlib.import_module("floop_flows.release_notes.render")


def test_revise_goes_back_to_draft():
    assert routes.after_check({"decision": "revise"}) == "draft"
    assert routes.after_check({"decision": "approve"}) == END


def test_page_lists_bullets_and_authors():
    page = render.render_page({"title": "T", "bullets": ["a"]}, ["Ann"])
    assert page == "# T\n\n- a\n\nThanks to: Ann\n"


def ff(home: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "FLOOP_HOME": str(home)}
    return subprocess.run(["floop", *args], env=env, capture_output=True, text=True)


def test_a_run_drafts_notes_and_stops_at_the_gate(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git = ["git", "-C", str(repo), "-c", "user.name=Ann", "-c", "user.email=a@x"]
    subprocess.run([*git, "init", "-q"], check=True)
    for msg in ["first", "Add login page", "Fix crash on empty cart"]:
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", msg], check=True)
    home = tmp_path / "home"
    (home / "flows").mkdir(parents=True)
    (home / "flows" / "release_notes").symlink_to(FLOWS / "release_notes")
    (home / "config.toml").write_text(
        'model_override = "haiku"\n[isolation.workspace-readonly]\nexecutor = "local"\n'
    )
    started = ff(home, "run", "release-notes", "--project", str(repo), "--since", "HEAD~2")
    assert "gate: Release notes, round 1." in started.stdout, started.stderr
    run_id = started.stdout.split()[1]
    done = ff(home, "respond", run_id, "--set", "decision=approve")
    assert f"run {run_id} done" in done.stdout, done.stderr
