# ABOUTME: Unit tests for the sbx executor's pure parts: sandbox names, and the argv of
# ABOUTME: `sbx create` / `sbx exec`, and the mounts an existing sandbox must have.
from pathlib import Path

import pytest

from floop.config import IsolationProfile
from floop.sbx import (
    create_argv,
    exec_argv,
    expected_mounts,
    mask_for,
    merged_env,
    nested_git_dirs,
    sandbox_name,
)

pytestmark = pytest.mark.unit

WS = Path("/Users/me/scratch/My Demo")
SCRATCH = Path("/Users/me/.floop/sandboxes/x")


RW = IsolationProfile(executor="sbx")


def test_sandbox_name_is_stable_readable_and_per_profile():
    name = sandbox_name(WS, "workspace-readwrite", RW, None)
    assert name == sandbox_name(WS, "workspace-readwrite", RW, None)
    assert name.startswith("floop-my-demo-")
    assert name.endswith("-workspace-readwrite")
    assert name != sandbox_name(WS, "workspace-readonly", RW, None)
    assert name != sandbox_name(Path("/Users/me/other/My Demo"), "workspace-readwrite", RW, None)


@pytest.mark.parametrize(
    "a, b",
    [("implementer-sandbox-readwrite", "implementer-sandbox-readonly"), ("ws.ro", "ws_ro")],
)
def test_profiles_whose_slugs_collide_get_different_sandboxes(a, b):
    # A reviewer must never end up in the implementer's read-write sandbox.
    assert sandbox_name(WS, a, RW, None) != sandbox_name(WS, b, RW, None)


def test_a_different_template_or_mount_means_a_different_sandbox():
    names = {
        sandbox_name(WS, "p", RW, None),
        sandbox_name(WS, "p", RW, "t:2"),
        sandbox_name(WS, "p", IsolationProfile(executor="sbx", mount="readonly"), None),
    }
    assert len(names) == 3


def test_sandbox_name_only_uses_allowed_characters():
    name = sandbox_name(Path("/x/Ünïcode & spaces!!"), "Weird Profile_1", RW, None)
    assert all(c.isascii() and (c.isalnum() or c == "-") for c in name)
    assert name[0].isalpha()


def test_sandbox_name_changes_with_the_floop_code_it_mounts_read_only():
    base = sandbox_name(WS, "p", RW, None)
    flows = sandbox_name(WS, "p", RW, None, floop_code=[WS / "flows"])
    assert len({base, flows, sandbox_name(WS, "p", RW, None, floop_code=[WS / ".venv"])}) == 3
    # The same path as a mounts_readonly entry is another sandbox.
    assert sandbox_name(WS, "p", RW, None, [WS / "flows"]) != flows
    assert sandbox_name(WS, "p", RW, None, floop_code=()) == base


def test_create_readwrite_mounts_the_workspace_with_skills_off():
    argv = create_argv("floop-a", WS, IsolationProfile(executor="sbx"), SCRATCH, None)
    assert argv == [
        "sbx",
        "create",
        "--no-input",
        "--no-progress",
        "--skills",
        "off",
        "--name",
        "floop-a",
        "claude",
        str(WS),
    ]


def test_create_readonly_uses_a_scratch_primary_and_the_workspace_read_only():
    profile = IsolationProfile(executor="sbx", mount="readonly")
    argv = create_argv("floop-a", WS, profile, SCRATCH, "t:1")
    assert argv[-5:] == ["-t", "t:1", "claude", str(SCRATCH), f"{WS}:ro"]


def test_expected_mounts():
    assert expected_mounts(WS, IsolationProfile(executor="sbx"), SCRATCH) == [f"{WS}:{WS}"]
    readonly = IsolationProfile(executor="sbx", mount="readonly")
    assert expected_mounts(WS, readonly, SCRATCH) == [f"{SCRATCH}:{SCRATCH}", f"{WS}:{WS}:ro"]


def test_exec_argv_tags_the_command_and_passes_cwd_and_env():
    argv = exec_argv("floop-a", ["mvn", "test"], WS / "sub", {"A": "1"}, "tag-1", interactive=False)
    assert argv == [
        "sbx",
        "exec",
        "-w",
        str(WS / "sub"),
        "-e",
        "A=1",
        "-e",
        "FLOOP_TAG=tag-1",
        "floop-a",
        "--",
        "mvn",
        "test",
    ]


def test_exec_argv_interactive_keeps_stdin_open():
    argv = exec_argv("floop-a", ["cat"], WS, None, "t", interactive=True)
    assert argv[argv.index("floop-a") - 1] == "-i"


def test_merged_env_call_wins_over_project_and_the_tag_over_both():
    merged = merged_env({"A": "project", "B": "project"}, {"B": "call", "FLOOP_TAG": "x"}, "tag-1")
    assert merged == {"A": "project", "B": "call", "FLOOP_TAG": "tag-1"}


def test_exec_argv_passes_project_env_under_the_call_env():
    argv = exec_argv(
        "floop-a",
        ["env"],
        WS,
        {"B": "call"},
        "t",
        interactive=False,
        project_env={"A": "p", "B": "p"},
    )
    envs = [argv[i + 1] for i, a in enumerate(argv) if a == "-e"]
    assert envs == ["A=p", "B=call", "FLOOP_TAG=t"]


HOOKS = WS / ".git" / "hooks"
CONFIG = WS / ".git" / "config"


def test_create_readwrite_mounts_protected_git_paths_read_only_after_the_workspace():
    profile = IsolationProfile(executor="sbx")
    argv = create_argv("floop-a", WS, profile, SCRATCH, None, [HOOKS, CONFIG])
    assert argv[-3:] == [str(WS), f"{HOOKS}:ro", f"{CONFIG}:ro"]
    assert create_argv("floop-a", WS, profile, SCRATCH, None, []) == create_argv(
        "floop-a", WS, profile, SCRATCH, None
    )


GIT = WS / ".git"


def test_create_readwrite_pins_the_git_folder_before_its_protected_paths():
    profile = IsolationProfile(executor="sbx")
    argv = create_argv("floop-a", WS, profile, SCRATCH, None, [HOOKS, CONFIG], pinned=[GIT])
    assert argv[-4:] == [str(WS), str(GIT), f"{HOOKS}:ro", f"{CONFIG}:ro"]
    assert expected_mounts(WS, profile, SCRATCH, [HOOKS, CONFIG], pinned=[GIT]) == [
        f"{WS}:{WS}",
        f"{GIT}:{GIT}",
        f"{HOOKS}:{HOOKS}:ro",
        f"{CONFIG}:{CONFIG}:ro",
    ]


def test_create_readonly_ignores_the_pinned_git_folder():
    profile = IsolationProfile(executor="sbx", mount="readonly")
    argv = create_argv("floop-a", WS, profile, SCRATCH, None, pinned=[GIT])
    assert argv[-2:] == [str(SCRATCH), f"{WS}:ro"]
    assert expected_mounts(WS, profile, SCRATCH, pinned=[GIT]) == [
        f"{SCRATCH}:{SCRATCH}",
        f"{WS}:{WS}:ro",
    ]


def test_create_readonly_ignores_protected_git_paths():
    profile = IsolationProfile(executor="sbx", mount="readonly")
    argv = create_argv("floop-a", WS, profile, SCRATCH, None, [HOOKS, CONFIG])
    assert argv[-2:] == [str(SCRATCH), f"{WS}:ro"]


def test_expected_mounts_with_protected_git_paths():
    rw = IsolationProfile(executor="sbx")
    assert expected_mounts(WS, rw, SCRATCH, [HOOKS, CONFIG]) == [
        f"{WS}:{WS}",
        f"{HOOKS}:{HOOKS}:ro",
        f"{CONFIG}:{CONFIG}:ro",
    ]
    readonly = IsolationProfile(executor="sbx", mount="readonly")
    assert expected_mounts(WS, readonly, SCRATCH, [HOOKS, CONFIG]) == [
        f"{SCRATCH}:{SCRATCH}",
        f"{WS}:{WS}:ro",
    ]


M2 = Path("/Users/me/.m2/repository")
CLAUDE_MD = Path("/Users/me/Acme/CLAUDE.md")
MASK = Path("/Users/me/.floop/masks/empty-file")
SECRET = WS / ".env"


def test_create_mounts_extra_read_only_then_masks_last_in_both_modes():
    rw = IsolationProfile(executor="sbx")
    argv = create_argv("floop-a", WS, rw, SCRATCH, None, [HOOKS], [M2, CLAUDE_MD], [(MASK, SECRET)])
    assert argv[-5:] == [
        str(WS),
        f"{HOOKS}:ro",
        f"{M2}:ro",
        f"{CLAUDE_MD}:ro",
        f"{MASK}:{SECRET}:ro",
    ]
    ro = IsolationProfile(executor="sbx", mount="readonly")
    argv = create_argv("floop-a", WS, ro, SCRATCH, None, [HOOKS], [M2], [(MASK, SECRET)])
    assert argv[-4:] == [str(SCRATCH), f"{WS}:ro", f"{M2}:ro", f"{MASK}:{SECRET}:ro"]


def test_expected_mounts_with_extra_and_hidden_in_both_modes():
    rw = IsolationProfile(executor="sbx")
    assert expected_mounts(WS, rw, SCRATCH, [HOOKS], [M2], [(MASK, SECRET)]) == [
        f"{WS}:{WS}",
        f"{HOOKS}:{HOOKS}:ro",
        f"{M2}:{M2}:ro",
        f"{MASK}:{SECRET}:ro",
    ]
    ro = IsolationProfile(executor="sbx", mount="readonly")
    assert expected_mounts(WS, ro, SCRATCH, [], [M2], [(MASK, SECRET)]) == [
        f"{SCRATCH}:{SCRATCH}",
        f"{WS}:{WS}:ro",
        f"{M2}:{M2}:ro",
        f"{MASK}:{SECRET}:ro",
    ]


def test_sandbox_name_changes_with_mounts_readonly_or_hidden_only():
    base = sandbox_name(WS, "p", RW, None)
    with_mount = sandbox_name(WS, "p", RW, None, [M2])
    with_other_mount = sandbox_name(WS, "p", RW, None, [CLAUDE_MD])
    with_hidden = sandbox_name(WS, "p", RW, None, hidden=[SECRET])
    assert len({base, with_mount, with_other_mount, with_hidden}) == 4
    # A path listed as a mount is not the same sandbox as the same path hidden.
    assert sandbox_name(WS, "p", RW, None, [SECRET]) != with_hidden
    assert sandbox_name(WS, "p", RW, None, (), ()) == base


def git_dir(folder: Path) -> None:
    (folder / ".git" / "hooks").mkdir(parents=True)


def test_nested_git_folders_of_a_folder_of_repos(tmp_path):
    parent = tmp_path / "parent"
    (parent / "plain").mkdir(parents=True)
    assert nested_git_dirs(parent) == []
    git_dir(parent / "repo")
    assert nested_git_dirs(parent) == [parent / "repo" / ".git"]


def test_nested_git_folders_inside_a_repo_are_found_up_to_three_levels_down(tmp_path):
    git_dir(tmp_path)
    git_dir(tmp_path / "vendor" / "lib")
    git_dir(tmp_path / "a" / "b" / "c")
    git_dir(tmp_path / "a" / "b" / "c" / "d")
    # The workspace's own .git is not nested; below three levels is not looked at.
    assert nested_git_dirs(tmp_path) == [
        tmp_path / "a" / "b" / "c" / ".git",
        tmp_path / "vendor" / "lib" / ".git",
    ]


def test_a_folder_whose_git_is_a_file_is_not_a_nested_repo(tmp_path):
    (tmp_path / "linked").mkdir()
    (tmp_path / "linked" / ".git").write_text("gitdir: /elsewhere\n")
    (tmp_path / "plain").mkdir()
    (tmp_path / "file.txt").write_text("x")
    assert nested_git_dirs(tmp_path) == []


@pytest.mark.parametrize("skipped", [".worktrees", "node_modules", ".venv", "target", ".git"])
def test_nested_git_walk_skips_big_or_generated_folders(tmp_path, skipped):
    git_dir(tmp_path / skipped / "x")
    assert nested_git_dirs(tmp_path) == []


def test_a_git_file_or_a_symlink_is_not_a_nested_git_folder(tmp_path):
    workspace = tmp_path / "ws"
    (workspace / "linked").mkdir(parents=True)
    (workspace / "linked" / ".git").write_text("gitdir: /elsewhere\n")
    git_dir(tmp_path / "outside")
    # A link is not followed: what it points to is outside the workspace, so not mounted.
    (workspace / "via-link").symlink_to(tmp_path / "outside")
    (workspace / "repo-link").mkdir()
    (workspace / "repo-link" / ".git").symlink_to(tmp_path / "outside" / ".git")
    (workspace / "file.txt").write_text("x")
    assert nested_git_dirs(workspace) == []


def test_masks_are_an_empty_file_or_folder_under_the_floop_home(tmp_path):
    (tmp_path / "secret").write_text("s3cret")
    (tmp_path / "dir").mkdir()
    file_mask = mask_for(tmp_path / "home", tmp_path / "secret")
    dir_mask = mask_for(tmp_path / "home", tmp_path / "dir")
    assert file_mask == tmp_path / "home" / "masks" / "empty-file"
    assert file_mask.is_file() and file_mask.read_text() == ""
    assert dir_mask == tmp_path / "home" / "masks" / "empty-dir"
    assert dir_mask.is_dir() and not any(dir_mask.iterdir())
