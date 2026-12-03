# ABOUTME: Unit tests for floop-dev's arguments and names: the key and alias come from the issue,
# ABOUTME: the project path is stored absolute, the branch and round commits follow the key.
from pathlib import Path

import pytest
from pydantic import ValidationError

from ..flow_support import flow_module

pytestmark = pytest.mark.unit

flow = flow_module("flow", "floop_dev")
naming = flow_module("naming", "floop_dev")


def test_defaults_fit_a_run_on_floop(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    args = flow.Args(issue=23)
    assert args.project == tmp_path.resolve()
    assert args.description == ""
    assert args.test_cmd == "just test && just lint"
    assert args.base == "main"
    assert args.max_rounds == 3


@pytest.mark.parametrize("issue", [0, -1])
def test_issue_must_be_positive(issue):
    with pytest.raises(ValidationError, match="issue"):
        flow.Args(issue=issue)


def test_alias_is_the_key_from_the_issue():
    assert flow.alias(flow.Args(issue=23, project=Path("/p"))) == "floop-23"


def test_key_branch_and_round_commit_follow_the_issue():
    assert naming.key(7) == "floop-7"
    assert naming.branch("floop-7", "floop-dev-20261203-120000-ab12") == (
        "floop/floop-7-20261203-120000-ab12"
    )
    assert naming.round_commit("floop-7", 2) == "floop-7: round 2"


def test_squash_message_is_the_key_and_issue_title_then_the_summary():
    message = naming.squash_message("floop-7", "Fix the thing", "Why and what.\n")
    assert message == "floop-7: Fix the thing\n\nWhy and what.\n"
