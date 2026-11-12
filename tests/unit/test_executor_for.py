# ABOUTME: Unit tests for choosing an executor from an isolation profile name: only the factory
# ABOUTME: config maps names to executors; unknown names, weak executors and bad workspaces fail.
from pathlib import Path

import pytest

from flow_factory.config import Config, IsolationProfile
from flow_factory.context import FlowContext
from flow_factory.executor import (
    ExecutorError,
    LocalExecutor,
    check_workspace,
    executor_for,
    resolve_isolation,
)

pytestmark = pytest.mark.unit


WS = Path("/work/project")


def config_with(min_executor: str = "local", **profiles: str) -> Config:
    return Config(
        home=Path("/ff"),
        flow_paths=[],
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


@pytest.mark.parametrize("workspace", ["/", str(Path.home()), "/ff/..", str(Path.home().parent)])
def test_workspace_that_exposes_too_much_refused(workspace):
    with pytest.raises(ExecutorError, match="workspace"):
        check_workspace(config_with(), Path(workspace))


def test_workspace_containing_the_factory_home_refused():
    config = Config(home=Path("/work/project/.ff"), flow_paths=[], opener=None)
    with pytest.raises(ExecutorError, match="factory home"):
        check_workspace(config, WS)


def test_workspace_must_be_absolute():
    with pytest.raises(ExecutorError, match="absolute"):
        check_workspace(config_with(), Path("project"))


def test_ordinary_workspace_allowed():
    check_workspace(config_with(), WS)
