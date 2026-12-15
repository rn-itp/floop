# ABOUTME: Unit tests for choosing an executor from an isolation profile name: only the factory
# ABOUTME: config maps names to executors; unknown names, weak executors and bad workspaces fail.
import sys
from pathlib import Path

import pytest

import floop
from floop.config import Config, IsolationProfile, load_config
from floop.context import FlowContext
from floop.executor import (
    ExecutorError,
    LocalExecutor,
    check_workspace,
    code_in_workspace,
    executor_for,
    floop_code,
    resolve_isolation,
)
from floop.trust import trust

pytestmark = pytest.mark.unit


WS = Path("/work/project")


def config_with(min_executor: str = "local", **profiles: str) -> Config:
    return Config(
        home=Path("/ff"),
        opener=None,
        isolation={name: IsolationProfile(executor=ex) for name, ex in profiles.items()},
        min_executor=min_executor,
    )


def test_local_profile_gives_local_executor():
    assert isinstance(executor_for(config_with(rw="local"), "rw", WS), LocalExecutor)


def test_unknown_isolation_name_refused():
    with pytest.raises(ExecutorError, match="'ro'.*rw"):
        executor_for(config_with(rw="local"), "ro", WS)


def test_flow_context_executor_uses_config():
    ctx = FlowContext(None, None, None, config=config_with(rw="local"))
    assert isinstance(ctx.executor("rw", WS), LocalExecutor)
    with pytest.raises(ExecutorError, match="ro"):
        ctx.executor("ro", WS)


def test_flow_context_executor_needs_a_run():
    with pytest.raises(ValueError, match="during a run"):
        FlowContext(None, None, None).executor("rw", WS)


def test_executor_gets_the_configured_command_timeout():
    config = config_with(rw="local")
    config = Config(**{**config.__dict__, "command_timeout_min": 2})
    assert executor_for(config, "rw", WS).default_timeout_s == 120


def test_local_executor_is_bound_to_the_workspace():
    assert executor_for(config_with(rw="local"), "rw", WS).workspace == WS


def test_profile_below_min_executor_refused():
    config = config_with(min_executor="sbx", rw="local")
    with pytest.raises(ExecutorError, match="'rw'.*local.*below min_executor = \"sbx\""):
        resolve_isolation(config, "rw")
    with pytest.raises(ExecutorError, match="below min_executor"):
        executor_for(config, "rw", WS)


def test_profile_at_min_executor_allowed():
    config = config_with(min_executor="sbx", ro="sbx")
    assert resolve_isolation(config, "ro").executor == "sbx"


@pytest.mark.parametrize("workspace", ["/", str(Path.home()), "/floop/..", str(Path.home().parent)])
def test_workspace_that_exposes_too_much_refused(workspace):
    with pytest.raises(ExecutorError, match="workspace"):
        check_workspace(config_with(), Path(workspace))


def test_workspace_containing_the_factory_home_refused():
    config = Config(home=Path("/work/project/.ff"), opener=None)
    with pytest.raises(ExecutorError, match="factory home"):
        check_workspace(config, WS)


@pytest.mark.parametrize("workspace", ["/ff/runs", "/ff/runs/r-1/artifacts"])
def test_workspace_inside_the_factory_home_refused(workspace):
    # Other runs' artifacts and call configs live there.
    with pytest.raises(ExecutorError, match="inside the factory home"):
        check_workspace(config_with(), Path(workspace))


def test_workspace_must_be_absolute():
    with pytest.raises(ExecutorError, match="absolute"):
        check_workspace(config_with(), Path("project"))


def test_ordinary_workspace_allowed():
    check_workspace(config_with(), WS)


def test_local_executor_gets_the_projects_add_dirs(tmp_path):
    (tmp_path / "ff").mkdir()
    (tmp_path / "ff" / "config.toml").write_text(
        f'[isolation.rw]\nexecutor = "local"\n'
        f'[project."{tmp_path}/ws"]\nadd_dirs = ["{tmp_path}"]\n'
    )
    config = load_config(tmp_path / "ff")
    executor = executor_for(config, "rw", tmp_path / "ws")
    assert executor.add_dirs == (tmp_path,)
    assert executor_for(config, "rw", tmp_path / "other").add_dirs == ()


def test_local_executor_refuses_a_project_with_hidden_paths(tmp_path):
    (tmp_path / "ff").mkdir()
    (tmp_path / "ff" / "config.toml").write_text(
        f'[isolation.rw]\nexecutor = "local"\n[project."{tmp_path}/ws"]\nhidden = [".env"]\n'
    )
    config = load_config(tmp_path / "ff")
    with pytest.raises(ExecutorError, match="hidden.*local"):
        executor_for(config, "rw", tmp_path / "ws")


def test_floop_code_lists_every_floop_folder_the_general_flows_the_package_and_the_prefix(
    tmp_path,
):
    home = tmp_path / "ff"
    (home / "flows" / "g").mkdir(parents=True)
    (home / "flows" / "g" / "flow.py").write_text("")
    target = tmp_path / "elsewhere" / "linked"
    target.mkdir(parents=True)
    (target / "flow.py").write_text("")
    (home / "flows" / "linked").symlink_to(target)
    ws = tmp_path / "ws"
    (ws / ".floop").mkdir(parents=True)
    trusted = tmp_path / "trusted-project"
    (trusted / ".floop").mkdir(parents=True)
    trust(Config(home=home, opener=None), trusted)
    config = Config(home=home, opener=None)
    assert floop_code(config, ws) == [
        ws.resolve() / ".floop",
        trusted.resolve() / ".floop",
        home / "flows" / "g",
        home / "flows" / "linked",
        Path(floop.__file__).parent,
        Path(sys.prefix),
    ]
    # the resolved general flow folder is what the sandbox hides
    assert target.resolve() in [p.resolve() for p in floop_code(config, ws)]


def test_floop_code_finds_the_floop_folders_above_the_workspace_too(tmp_path):
    (tmp_path / "project" / ".floop").mkdir(parents=True)
    (tmp_path / "project" / "sub").mkdir()
    config = Config(home=tmp_path / "ff", opener=None)
    assert (tmp_path / "project" / ".floop").resolve() in floop_code(
        config, tmp_path / "project" / "sub"
    )


def test_code_in_workspace_lists_the_outermost_code_folders_inside_it(tmp_path):
    ws = tmp_path / "ws"
    for folder in ("flows", ".venv/lib/floop", "src/floop", "elsewhere"):
        (ws / folder).mkdir(parents=True)
    code = [ws / "flows", ws / ".venv", ws / ".venv" / "lib" / "floop", ws / "src" / "floop"]
    assert code_in_workspace(ws, [*code, tmp_path / "outside"]) == [
        ws / ".venv",
        ws / "flows",
        ws / "src" / "floop",
    ]
    assert code_in_workspace(ws / "elsewhere", code) == []


def test_code_in_workspace_resolves_links(tmp_path):
    (tmp_path / "ws" / "flows").mkdir(parents=True)
    (tmp_path / "link").symlink_to(tmp_path / "ws")
    assert code_in_workspace(tmp_path / "link", [tmp_path / "ws" / "flows"]) == [
        (tmp_path / "ws" / "flows").resolve()
    ]


@pytest.mark.parametrize("inside", ["flows", "flows/toy"])
def test_a_workspace_that_is_or_is_inside_floop_code_is_refused(tmp_path, inside):
    (tmp_path / "flows" / "toy").mkdir(parents=True)
    with pytest.raises(ExecutorError, match="floop's own code"):
        code_in_workspace(tmp_path / inside, [tmp_path / "flows"])


def local_config(tmp_path) -> Config:
    (tmp_path / "ff").mkdir()
    (tmp_path / "ff" / "config.toml").write_text('[isolation.rw]\nexecutor = "local"\n')
    return load_config(tmp_path / "ff")


def test_local_executor_refuses_a_workspace_holding_a_floop_folder(tmp_path):
    (tmp_path / "ws" / ".floop" / "flows").mkdir(parents=True)
    config = local_config(tmp_path)
    # local cannot make .floop read-only, so an agent could change what the host runs.
    with pytest.raises(ExecutorError, match="floop's own code.*local.*sbx"):
        executor_for(config, "rw", tmp_path / "ws")


def test_local_executor_allows_a_workspace_without_floop_code(tmp_path):
    (tmp_path / "ws").mkdir()
    assert isinstance(executor_for(local_config(tmp_path), "rw", tmp_path / "ws"), LocalExecutor)
