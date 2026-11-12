# ABOUTME: Unit tests for gate answers: parsing --set pairs, validating against the gate's
# ABOUTME: pydantic schema, finding the schema class by name, and refusing non-module schemas.
import sys
from typing import Literal

import pytest
from pydantic import BaseModel

from flow_factory.discovery import FlowError
from flow_factory.gate import AnswerError, gate, parse_set_args, resolve_schema, validate_answer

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
