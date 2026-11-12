# ABOUTME: Unit tests for choosing an executor from an isolation profile name: only the factory
# ABOUTME: config maps names to executors, and an unknown name is refused.
from pathlib import Path

import pytest

from flow_factory.config import Config, IsolationProfile
from flow_factory.executor import ExecutorError, LocalExecutor, executor_for

pytestmark = pytest.mark.unit


def config_with(**profiles: str) -> Config:
    return Config(
        home=Path("/ff"),
        flow_paths=[],
        opener=None,
        isolation={name: IsolationProfile(executor=ex) for name, ex in profiles.items()},
    )


def test_local_profile_gives_local_executor():
    assert isinstance(executor_for(config_with(rw="local"), "rw"), LocalExecutor)


def test_unknown_isolation_name_refused():
    with pytest.raises(ExecutorError, match="'ro'.*rw"):
        executor_for(config_with(rw="local"), "ro")
