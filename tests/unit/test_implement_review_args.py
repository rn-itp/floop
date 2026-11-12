# ABOUTME: Unit tests for the implement-review flow arguments: paths are stored absolute, the key
# ABOUTME: must be usable in a branch name, and at least one round is required.
import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from .implement_review import flow_module

pytestmark = pytest.mark.unit

flow = flow_module("flow")


def test_paths_are_made_absolute(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    args = flow.Args(project=Path("p"), plan=Path("~/plan.mdx"), key="K-1")
    assert args.project == tmp_path.resolve() / "p"
    assert args.plan == Path(os.path.expanduser("~/plan.mdx"))


@pytest.mark.parametrize("key", ["a b", "../x", "", "K/1"])
def test_bad_keys_refused(key):
    with pytest.raises(ValidationError, match="key"):
        flow.Args(project=Path("/p"), plan=Path("/plan"), key=key)


def test_max_rounds_at_least_one():
    with pytest.raises(ValidationError, match="max_rounds"):
        flow.Args(project=Path("/p"), plan=Path("/plan"), key="K-1", max_rounds=0)
