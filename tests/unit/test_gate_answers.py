# ABOUTME: Unit tests for gate answers: parsing --set pairs, validating against the gate's
# ABOUTME: pydantic schema, finding the schema class by name, and refusing non-module schemas.
import sys
from typing import Annotated, Literal

import pytest
from pydantic import BaseModel, ConfigDict, Field, RootModel

from floop.discovery import FlowError
from floop.gate import AnswerError, gate, parse_set_args, resolve_schema, validate_answer

pytestmark = pytest.mark.unit


class HumanAnswer(BaseModel):
    decision: Literal["yes", "no"]
    note: str = ""


def test_parse_set_args_splits_on_first_equals():
    pairs = ["decision=yes", "note=a=b"]
    assert parse_set_args(pairs, HumanAnswer) == {"decision": "yes", "note": "a=b"}


def test_pair_without_equals_rejected():
    with pytest.raises(AnswerError, match="decision"):
        parse_set_args(["decision"], HumanAnswer)


def test_unknown_field_rejected_with_field_list():
    with pytest.raises(AnswerError) as info:
        parse_set_args(["colour=red"], HumanAnswer)
    assert "colour" in str(info.value)
    assert "decision" in str(info.value)
    assert "note" in str(info.value)


def test_validate_answer_returns_model():
    assert validate_answer(HumanAnswer, {"decision": "no"}) == HumanAnswer(decision="no")


def test_validate_answer_error_names_field():
    with pytest.raises(AnswerError, match="decision"):
        validate_answer(HumanAnswer, {"decision": "maybe"})


def test_resolve_schema_by_name():
    assert resolve_schema(sys.modules[__name__], "HumanAnswer") is HumanAnswer


def test_resolve_schema_unknown_name():
    with pytest.raises(FlowError, match="Nope"):
        resolve_schema(sys.modules[__name__], "Nope")


def test_gate_refuses_schema_not_at_module_level():
    class Local(BaseModel):
        decision: str

    with pytest.raises(FlowError, match="module level"):
        gate("message", {}, Local)


class Approve(BaseModel):
    decision: Literal["approve"]


class Reject(BaseModel):
    decision: Literal["reject"]
    note: str
    hint: str = "none"


class Check(RootModel[Annotated[Approve | Reject, Field(discriminator="decision")]]):
    pass


def test_union_valid_reject_gives_the_variant_in_root():
    values = parse_set_args(["decision=reject", "note=x", "hint="], Check)
    assert values == {"decision": "reject", "note": "x"}
    assert validate_answer(Check, values).root == Reject(decision="reject", note="x")


def test_union_unknown_field():
    with pytest.raises(AnswerError, match=r"unknown field 'colour' \(fields: decision, note, hint"):
        parse_set_args(["decision=approve", "colour=x"], Check)


def test_union_decision_missing():
    with pytest.raises(AnswerError, match=r"set decision \(approve/reject\)"):
        parse_set_args(["note=x"], Check)


def test_union_decision_unknown():
    with pytest.raises(AnswerError, match="decision=foo is not one of approve, reject"):
        parse_set_args(["decision=foo"], Check)


def test_union_field_of_another_decision():
    with pytest.raises(
        AnswerError, match=r"field 'note' is not for decision=approve \(fields: decision\)"
    ):
        parse_set_args(["decision=approve", "note=x"], Check)


@pytest.mark.parametrize("pairs", [["decision=reject"], ["decision=reject", "note="]])
def test_union_empty_required_field(pairs):
    with pytest.raises(AnswerError, match="note is required for decision=reject"):
        parse_set_args(pairs, Check)


class Flat(BaseModel):
    decision: Literal["yes", "no"]
    note: str


def test_flat_required_text_cannot_be_empty():
    with pytest.raises(AnswerError, match="note is required"):
        parse_set_args(["decision=yes", "note="], Flat)


def test_flat_empty_optional_is_left_out():
    assert parse_set_args(["decision=yes", "note="], HumanAnswer) == {"decision": "yes"}


class MustNote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["must"]
    note: str


class MayNote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["may"]
    note: str = ""


class Notes(RootModel[Annotated[MustNote | MayNote, Field(discriminator="decision")]]):
    pass


def test_set_accepts_an_optional_note_left_out():
    assert parse_set_args(["decision=may"], Notes) == {"decision": "may"}


def test_set_refuses_an_empty_required_note():
    with pytest.raises(AnswerError, match="note is required for decision=must"):
        parse_set_args(["decision=must", "note="], Notes)
