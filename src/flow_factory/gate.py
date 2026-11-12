# ABOUTME: Human gates: gate() pauses a flow with a LangGraph interrupt carrying a message,
# ABOUTME: artifact paths and the answer schema's name; helpers parse and validate answers.
import sys
from types import ModuleType
from typing import Any

from langgraph.types import interrupt
from pydantic import BaseModel, ValidationError

from flow_factory.discovery import FlowError


class AnswerError(Exception):
    """A gate answer is malformed or does not match the gate's schema."""


def gate(message: str, artifacts: dict[str, str], schema: type[BaseModel]) -> BaseModel:
    module = sys.modules.get(schema.__module__)
    if getattr(module, schema.__name__, None) is not schema:
        raise FlowError(
            f"gate schema {schema.__qualname__} must be a class defined at module level in flow.py"
        )
    answer = interrupt({"message": message, "artifacts": artifacts, "schema": schema.__name__})
    return schema.model_validate(answer)


def resolve_schema(module: ModuleType, name: str) -> type[BaseModel]:
    schema = getattr(module, name, None)
    if not (isinstance(schema, type) and issubclass(schema, BaseModel)):
        raise FlowError(f"gate schema {name!r} not found in {module.__name__}")
    return schema


def parse_set_args(pairs: list[str], schema: type[BaseModel]) -> dict[str, str]:
    fields = list(schema.model_fields)
    values: dict[str, str] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep:
            raise AnswerError(f"expected key=value, got {pair!r} (fields: {', '.join(fields)})")
        if key not in schema.model_fields:
            raise AnswerError(f"unknown field {key!r} (fields: {', '.join(fields)})")
        values[key] = value
    return values


def validate_answer(schema: type[BaseModel], values: dict[str, Any]) -> BaseModel:
    try:
        return schema.model_validate(values)
    except ValidationError as exc:
        raise AnswerError(str(exc)) from exc
