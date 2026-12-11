# ABOUTME: Human gates: gate() pauses a flow with a LangGraph interrupt carrying a message,
# ABOUTME: artifact paths and the answer schema's name; helpers parse and validate answers.
import sys
from types import ModuleType
from typing import Any

from langgraph.types import interrupt
from pydantic import BaseModel, ValidationError

from floop.discovery import FlowError
from floop.gate_form import form_fields, resolve_empty, union_variants, visible_fields


class AnswerError(Exception):
    """A gate answer is malformed or does not match the gate's schema."""


def gate(message: str, artifacts: dict[str, str], schema: type[BaseModel]) -> BaseModel:
    module = sys.modules.get(schema.__module__)
    if getattr(module, schema.__name__, None) is not schema:
        raise FlowError(
            f"gate schema {schema.__qualname__} must be a class defined at module level in flow.py"
        )
    form_fields(schema)  # a bad schema fails before the gate pauses
    answer = interrupt({"message": message, "artifacts": artifacts, "schema": schema.__name__})
    return schema.model_validate(answer)


def resolve_schema(module: ModuleType, name: str) -> type[BaseModel]:
    schema = getattr(module, name, None)
    if not (isinstance(schema, type) and issubclass(schema, BaseModel)):
        raise FlowError(f"gate schema {name!r} not found in {module.__name__}")
    return schema


def parse_set_args(pairs: list[str], schema: type[BaseModel]) -> dict[str, str]:
    fields = form_fields(schema)
    names = [f.name for f in fields]
    values: dict[str, str] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep:
            raise AnswerError(f"expected key=value, got {pair!r} (fields: {', '.join(names)})")
        if key not in names:
            raise AnswerError(f"unknown field {key!r} (fields: {', '.join(names)})")
        values[key] = value
    union = union_variants(schema)
    if union is not None:
        discriminator, variants = union
        if discriminator not in values:
            raise AnswerError(f"set {discriminator} ({'/'.join(variants)})")
        decision = values[discriminator]
        if decision not in variants:
            raise AnswerError(f"{discriminator}={decision} is not one of {', '.join(variants)}")
        fields = visible_fields(fields, decision)
        shown = [f.name for f in fields]
        for key in values:
            if key not in shown:
                raise AnswerError(
                    f"field {key!r} is not for {discriminator}={decision} "
                    f"(fields: {', '.join(shown)})"
                )
        where = f" for {discriminator}={decision}"
        for f in fields:
            if f.kind == "text" and f.required:
                values.setdefault(f.name, "")
    else:
        where = ""
    values, missing = resolve_empty(fields, values)
    if missing:
        raise AnswerError(f"{', '.join(missing)} is required{where}")
    return values


def validate_answer(schema: type[BaseModel], values: dict[str, Any]) -> BaseModel:
    try:
        return schema.model_validate(values)
    except ValidationError as exc:
        raise AnswerError(str(exc)) from exc
