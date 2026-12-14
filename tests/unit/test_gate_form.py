# ABOUTME: Unit tests for gate_form: the form fields of a gate schema and the floop argv that
# ABOUTME: answers a gate, resumes or deletes a run in the background.
import sys
from typing import Annotated, Literal, TypedDict

import pytest
from pydantic import BaseModel, ConfigDict, Field, RootModel

from floop.discovery import FlowError
from floop.gate_form import (
    FormField,
    delete_argv,
    form_fields,
    resolve_empty,
    respond_argv,
    resume_argv,
    sleep_argv,
    union_variants,
    visible_fields,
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
    assert sleep_argv("toy-1") == [sys.executable, "-m", "floop.cli", "sleep", "toy-1"]
    assert wake_argv() == [sys.executable, "-m", "floop.cli", "wake"]


def test_accept_flow_change_goes_after_the_subcommand_once_and_never_forces():
    argv = respond_argv("run-1", {"decision": "approve"})
    accepted = with_accept_flow_change(argv)
    assert accepted.index("--accept-flow-change") == argv.index("respond") + 1
    assert accepted.count("--accept-flow-change") == 1
    assert with_accept_flow_change(accepted) == accepted
    assert "--force" not in accepted
    assert [a for a in accepted if a != "--accept-flow-change"] == argv


class Approve(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve"]


class Reject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["reject"]
    note: str
    hint: str = "none"


class Hint(BaseModel):
    decision: Literal["hint"]
    note: str
    other: str = ""


class Union(RootModel[Annotated[Approve | Reject | Hint, Field(discriminator="decision")]]):
    pass


class Loose(BaseModel):
    decision: Literal["loose"]
    note: str = ""


class Differs(RootModel[Annotated[Reject | Loose, Field(discriminator="decision")]]):
    pass


class Inner(RootModel[Annotated[Approve | Reject, Field(discriminator="decision")]]):
    pass


class Nested(RootModel[Annotated[Inner | Hint, Field(discriminator="decision")]]):
    pass


class NoDiscriminator(RootModel[Approve | Reject]):
    pass


class Plain(TypedDict):
    decision: Literal["plain"]


class NotModel(RootModel[Annotated[Approve | Plain, Field(discriminator="decision")]]):
    pass


def test_union_member_that_is_not_a_model_is_refused():
    with pytest.raises(FlowError, match="not a model"):
        form_fields(NotModel)


def test_flat_schema_fields_have_no_when():
    assert all(f.when == () for f in form_fields(Check))
    assert union_variants(Check) is None


def test_union_variants_in_order():
    discriminator, variants = union_variants(Union)
    assert discriminator == "decision"
    assert list(variants) == ["approve", "reject", "hint"]
    assert variants["reject"] is Reject


def test_union_fields_tag_each_field_with_its_decisions():
    fields = form_fields(Union)
    assert fields == [
        FormField("decision", "choice", ("approve", "reject", "hint"), None, True),
        FormField("note", "text", (), None, True, ("reject", "hint")),
        FormField("hint", "text", (), "none", False, ("reject",)),
        FormField("other", "text", (), "", False, ("hint",)),
    ]


def test_a_shared_field_takes_required_and_default_from_its_decision():
    fields = form_fields(Differs)
    assert fields == [
        FormField("decision", "choice", ("reject", "loose"), None, True),
        FormField("note", "text", (), None, True, ("reject",)),
        FormField("hint", "text", (), "none", False, ("reject",)),
        FormField("note", "text", (), "", False, ("loose",)),
    ]
    for decision in ("reject", "loose"):
        names = [f.name for f in visible_fields(fields, decision)]
        assert names.count("note") == 1


class Pick(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["pick"]
    note: Literal["a", "b"]


class Mixed(RootModel[Annotated[Reject | Pick, Field(discriminator="decision")]]):
    pass


def test_a_shared_name_of_two_kinds_gives_one_field_per_kind():
    assert form_fields(Mixed)[1:] == [
        FormField("note", "text", (), None, True, ("reject",)),
        FormField("hint", "text", (), "none", False, ("reject",)),
        FormField("note", "choice", ("a", "b"), None, True, ("pick",)),
    ]


@pytest.mark.parametrize("schema", [Nested, NoDiscriminator])
def test_refused_union_shapes(schema):
    with pytest.raises(FlowError):
        form_fields(schema)


def test_visible_fields_filter_by_decision():
    fields = form_fields(Union)
    assert [f.name for f in visible_fields(fields, "approve")] == ["decision"]
    assert [f.name for f in visible_fields(fields, "reject")] == ["decision", "note", "hint"]
    assert [f.name for f in visible_fields(fields, "hint")] == ["decision", "note", "other"]


def test_resolve_empty_reports_required_and_drops_optional():
    fields = form_fields(Union)
    values = {"decision": "reject", "note": "  ", "hint": ""}
    assert resolve_empty(fields, values) == ({"decision": "reject", "note": "  "}, ["note"])
    ok = {"decision": "reject", "note": "x", "hint": ""}
    assert resolve_empty(fields, ok) == ({"decision": "reject", "note": "x"}, [])
