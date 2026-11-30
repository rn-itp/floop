# ABOUTME: Integration tests for read-only mounts and hidden paths of an sbx project: what the
# ABOUTME: executor refuses before any sandbox exists, and (real sandbox) what an agent can see.
import subprocess
from pathlib import Path

import pytest

from floop.config import load_config
from floop.executor import ExecutorError, executor_for
from tests.sbx_support import in_sandbox, remove_sandboxes_mounting, sbx_isolation_toml

pytestmark = pytest.mark.integration

SECRET = "S3CRET-4471"


def git_init(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(folder)], check=True)


def make_config(root: Path, project: Path, body: str):
    home = root / "ff-home"
    home.mkdir(exist_ok=True)
    (home / "config.toml").write_text(
        "flow_paths = []\n" + sbx_isolation_toml() + f'[project."{project.as_posix()}"]\n{body}'
    )
    return load_config(home)


@pytest.fixture
def root(tmp_path):
    return tmp_path.resolve()


def test_a_missing_read_only_mount_is_named_in_the_error(root):
    project = root / "ws"
    git_init(project)
    config = make_config(root, project, f'mounts_readonly = ["{root}/missing-lib"]\n')
    with pytest.raises(ExecutorError, match="missing-lib"):
        executor_for(config, "workspace-readwrite", project).ensure_ready()


def test_a_missing_hidden_path_is_named_in_the_error_and_not_created(root):
    project = root / "ws"
    git_init(project)
    config = make_config(root, project, 'hidden = [".env"]\n')
    with pytest.raises(ExecutorError, match=r"\.env"):
        executor_for(config, "workspace-readwrite", project).ensure_ready()
    assert not (project / ".env").exists()


def test_a_read_write_sandbox_on_a_folder_of_repos_is_refused(root):
    parent = root / "parent"
    git_init(parent / "one")
    git_init(parent / "two")
    config = make_config(root, parent, "")
    with pytest.raises(ExecutorError, match="other git repos.*one/.git.*own project"):
        executor_for(config, "workspace-readwrite", parent).ensure_ready()


def test_a_read_write_sandbox_on_a_repo_with_a_nested_repo_is_refused(root):
    project = root / "ws"
    git_init(project)
    git_init(project / "vendor" / "lib")
    config = make_config(root, project, "")
    with pytest.raises(ExecutorError, match="other git repos.*vendor/lib/.git"):
        executor_for(config, "workspace-readwrite", project).ensure_ready()


def test_a_hidden_project_on_local_is_refused(root):
    project = root / "ws"
    git_init(project)
    (project / ".env").write_text(SECRET)
    home = root / "ff-home"
    home.mkdir()
    (home / "config.toml").write_text(
        'flow_paths = []\n[isolation.local]\nexecutor = "local"\n'
        f'[project."{project.as_posix()}"]\nhidden = [".env"]\n'
    )
    with pytest.raises(ExecutorError, match="local"):
        executor_for(load_config(home), "local", project)


@pytest.fixture
def layout(root):
    """A workspace repo and, next to it, a read-only folder and file, each with hidden things."""
    project = root / "ws"
    git_init(project)
    (project / "a.txt").write_text("in the project\n")
    (project / ".env").write_text(SECRET)
    (project / "secrets").mkdir()
    (project / "secrets" / "key.pem").write_text(SECRET)
    ro_dir = root / "shared"
    (ro_dir / "private").mkdir(parents=True)
    (ro_dir / "lib.txt").write_text("shared lib\n")
    (ro_dir / ".env").write_text(SECRET)
    (ro_dir / "private" / "key.pem").write_text(SECRET)
    ro_file = root / "CLAUDE.md"
    ro_file.write_text("parent rules\n")
    body = (
        f'mounts_readonly = ["{ro_dir}", "{ro_file}"]\n'
        f'hidden = [".env", "secrets", "{ro_dir}/.env", "{ro_dir}/private"]\n'
    )
    yield project, ro_dir, ro_file, make_config(root, project, body)
    remove_sandboxes_mounting(root)


@pytest.mark.sbx
@pytest.mark.parametrize("isolation", ["workspace-readwrite", "workspace-readonly"])
def test_mounts_are_read_only_and_hidden_paths_read_empty(layout, isolation):
    project, ro_dir, ro_file, config = layout
    ex = executor_for(config, isolation, project)
    ex.ensure_ready()

    def sh(script: str):
        return ex.run(["sh", "-c", script], cwd=project)

    assert sh(f"cat {ro_dir}/lib.txt {ro_file}").stdout == "shared lib\nparent rules\n"
    for target in (f"{ro_dir}/lib.txt", f"{ro_dir}/new.txt", str(ro_file)):
        assert sh(f"echo x > {target}").returncode != 0, target
    # Hidden files read empty, hidden folders read empty, and neither can be written.
    for hidden_file in (project / ".env", ro_dir / ".env"):
        done = sh(f"cat {hidden_file}")
        assert (done.returncode, done.stdout) == (0, ""), hidden_file
        assert sh(f"echo x > {hidden_file}").returncode != 0
    for hidden_dir in (project / "secrets", ro_dir / "private"):
        assert sh(f"ls -A {hidden_dir}").stdout == ""
        assert sh(f"echo x > {hidden_dir}/new").returncode != 0
    assert (project / ".env").read_text() == SECRET
    assert (ro_dir / "private" / "key.pem").read_text() == SECRET
    assert not (project / "secrets" / "new").exists()


@pytest.mark.sbx
def test_git_commit_in_the_workspace_still_works_next_to_the_mounts(layout):
    project, _, _, config = layout
    ex = executor_for(config, "workspace-readwrite", project)
    ex.ensure_ready()
    done = ex.run(
        ["sh", "-c", "echo 1 > c.txt && git add c.txt && git commit -q -m c"], cwd=project
    )
    assert done.returncode == 0, done.stderr


@pytest.mark.sbx
def test_a_mounted_folder_is_live_and_a_changed_setting_gets_a_fresh_sandbox(layout, root):
    project, ro_dir, ro_file, config = layout
    ex = executor_for(config, "workspace-readwrite", project)
    ex.ensure_ready()
    (ro_dir / "later.txt").write_text("made on the host after the sandbox\n")
    done = ex.run(["cat", f"{ro_dir}/later.txt"], cwd=project)
    assert done.stdout == "made on the host after the sandbox\n"

    other = make_config(root, project, f'mounts_readonly = ["{ro_dir}"]\n')
    assert executor_for(other, "workspace-readwrite", project).name != ex.name
    fewer_hidden = make_config(root, project, f'mounts_readonly = ["{ro_dir}", "{ro_file}"]\n')
    assert executor_for(fewer_hidden, "workspace-readwrite", project).name != ex.name


@pytest.mark.sbx
def test_a_read_only_sandbox_on_a_folder_of_repos_is_fine(root):
    parent = root / "parent"
    git_init(parent / "one")
    (parent / "one" / "a.txt").write_text("in one\n")
    git_init(parent / "two")
    config = make_config(root, parent, "")
    try:
        ex = executor_for(config, "workspace-readonly", parent)
        ex.ensure_ready()
        assert ex.run(["cat", str(parent / "one" / "a.txt")], cwd=parent).stdout == "in one\n"
        assert ex.run(["touch", str(parent / "new")], cwd=parent).returncode != 0
        assert in_sandbox(ex.name, "true").returncode == 0
    finally:
        remove_sandboxes_mounting(root)


def test_a_read_write_sandbox_on_a_repo_with_a_commondir_is_refused(root):
    project = root / "ws"
    git_init(project)
    (project / ".git" / "commondir").write_text(f"{root}/evil\n")
    config = make_config(root, project, "")
    with pytest.raises(ExecutorError, match=r"\.git/commondir"):
        executor_for(config, "workspace-readwrite", project).ensure_ready()
