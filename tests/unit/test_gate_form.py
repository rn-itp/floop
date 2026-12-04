# ABOUTME: Unit tests for gate_form: the form fields of a gate schema and the floop argv that
# ABOUTME: answers a gate, resumes or deletes a run in the background.
import sys
from typing import Literal

import pytest
from pydantic import BaseModel

from floop.gate_form import (
    FormField,
    delete_argv,
    form_fields,
    respond_argv,
    resume_argv,
    sleep_argv,
    wake_argv,
    with_accept_flow_change,
)

pytestmark = pytest.mark.unit


class Check(BaseModel):
    decision: Literal["approve", "reject"]
    note: str = ""
    level: Literal[1, 2, 3] = 2
    count: int


def test_literal_fields_are_choices_and_others_are_text():
    assert form_fields(Check) == [
        FormField("decision", "choice", ("approve", "reject"), None, True),
        FormField("note", "text", (), "", False),
        FormField("level", "choice", ("1", "2", "3"), "2", False),
        FormField("count", "text", (), None, True),
    ]


def test_respond_argv_sets_each_value_and_detaches():
    argv = respond_argv("toy-1", {"decision": "reject", "note": "a b=c"})
    assert argv == [
        sys.executable,
        "-m",
        "floop.cli",
        "respond",
        "toy-1",
        "--detach",
        "--set",
        "decision=reject",
        "--set",
        "note=a b=c",
    ]


def test_resume_argv_detaches():
    assert resume_argv("brave-otter") == [
        sys.executable,
        "-m",
        "floop.cli",
        "resume",
        "brave-otter",
        "--detach",
    ]


def test_delete_argv_does_not_ask():
    assert delete_argv("toy-1") == [sys.executable, "-m", "floop.cli", "delete", "toy-1", "--yes"]


def test_sleep_and_wake_argv_take_every_run():
    assert sleep_argv() == [sys.executable, "-m", "floop.cli", "sleep"]
    assert wake_argv() == [sys.executable, "-m", "floop.cli", "wake"]


def test_accept_flow_change_goes_after_the_subcommand_once_and_never_forces():
    argv = respond_argv("run-1", {"decision": "approve"})
    accepted = with_accept_flow_change(argv)
    assert accepted.index("--accept-flow-change") == argv.index("respond") + 1
    assert accepted.count("--accept-flow-change") == 1
    assert with_accept_flow_change(accepted) == accepted
    assert "--force" not in accepted
    assert [a for a in accepted if a != "--accept-flow-change"] == argv
