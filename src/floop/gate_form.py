# ABOUTME: The pure part of answering a gate from a form: the fields of a gate's answer schema, and
# ABOUTME: the floop argv that answers a gate, resumes or deletes a run without asking anything.
import sys
from dataclasses import dataclass, replace
from types import UnionType
from typing import Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel, RootModel
from pydantic.fields import FieldInfo

from floop.discovery import FlowError


@dataclass(frozen=True)
class FormField:
    """One answer field: a `choice` among `choices` (a Literal) or free `text`. `default` is
    None when the field is required."""

    name: str
    kind: Literal["choice", "text"]
    choices: tuple[str, ...]
    default: str | None
    required: bool
    when: tuple[str, ...] = ()
    """The decisions that show the field; empty: always."""


def _is_union(annotation: Any) -> bool:
    return get_origin(annotation) in (Union, UnionType)


def union_variants(schema: type[BaseModel]) -> tuple[str, dict[str, type[BaseModel]]] | None:
    """None for a flat model; for a RootModel of a discriminated union (one level): the
    discriminator name and the variant model of each decision, in union order."""
    if not issubclass(schema, RootModel):
        return None
    root = schema.model_fields["root"]
    if not _is_union(root.annotation):
        return None
    discriminator = root.discriminator
    if not isinstance(discriminator, str):
        raise FlowError(f"gate schema {schema.__name__}: a union needs a discriminator field")
    variants: dict[str, type[BaseModel]] = {}
    for member in get_args(root.annotation):
        if not (isinstance(member, type) and issubclass(member, BaseModel)):
            raise FlowError(
                f"gate schema {schema.__name__}: union member {member!r} is not a model"
            )
        if issubclass(member, RootModel):
            raise FlowError(f"gate schema {schema.__name__}: nested unions are not supported")
        field = member.model_fields.get(discriminator)
        if field is None or get_origin(field.annotation) is not Literal:
            raise FlowError(
                f"gate schema {schema.__name__}: {member.__name__} needs a Literal "
                f"{discriminator!r} field"
            )
        for decision in get_args(field.annotation):
            variants[str(decision)] = member
    return discriminator, variants


def _field(name: str, field: FieldInfo, when: tuple[str, ...] = ()) -> FormField:
    literal = get_origin(field.annotation) is Literal
    choices = tuple(str(c) for c in get_args(field.annotation)) if literal else ()
    required = field.is_required()
    default = None if required else str(field.default)
    return FormField(name, "choice" if literal else "text", choices, default, required, when)


def form_fields(schema: type[BaseModel]) -> list[FormField]:
    union = union_variants(schema)
    if union is None:
        return [_field(name, field) for name, field in schema.model_fields.items()]
    discriminator, variants = union
    fields = [FormField(discriminator, "choice", tuple(variants), None, True)]
    found: dict[str, tuple[FormField, list[str]]] = {}
    for decision, variant in variants.items():
        for name, field in variant.model_fields.items():
            if name == discriminator:
                continue
            one = _field(name, field)
            if name not in found:
                found[name] = (one, [decision])
                continue
            first, decisions = found[name]
            if (first.kind, first.choices, first.default, first.required) != (
                one.kind,
                one.choices,
                one.default,
                one.required,
            ) or variants[decisions[0]].model_fields[name].annotation != field.annotation:
                raise FlowError(
                    f"field {name!r} differs between decisions {decisions[0]} and {decision}"
                )
            decisions.append(decision)
    for one, decisions in found.values():
        fields.append(replace(one, when=tuple(decisions)))
    return fields


def visible_fields(fields: list[FormField], decision: str) -> list[FormField]:
    return [f for f in fields if not f.when or decision in f.when]


def resolve_empty(
    fields: list[FormField], values: dict[str, str]
) -> tuple[dict[str, str], list[str]]:
    """`values` without the empty optional text fields (their default applies), and the names of
    the required text fields that are empty or only whitespace."""
    kept = dict(values)
    missing = []
    for f in fields:
        if f.kind != "text" or f.name not in values or values[f.name].strip():
            continue
        if f.required:
            missing.append(f.name)
        else:
            del kept[f.name]
    return kept, missing


def _floop(*args: str) -> list[str]:
    """The same interpreter and module `floop.detach.drive_argv` uses."""
    return [sys.executable, "-m", "floop.cli", *args]


def respond_argv(ref: str, values: dict[str, str]) -> list[str]:
    """Answer the run's gate with `values` (one `--set` each) and continue it in the background."""
    sets = [arg for name, value in values.items() for arg in ("--set", f"{name}={value}")]
    return _floop("respond", ref, "--detach", *sets)


def resume_argv(ref: str) -> list[str]:
    return _floop("resume", ref, "--detach")


def with_accept_flow_change(argv: list[str]) -> list[str]:
    """`argv` of a floop command with `--accept-flow-change` after the subcommand, once."""
    if "--accept-flow-change" in argv:
        return list(argv)
    i = argv.index("-m") + 3
    return [*argv[:i], "--accept-flow-change", *argv[i:]]


def delete_argv(ref: str) -> list[str]:
    return _floop("delete", ref, "--yes")


def sleep_argv() -> list[str]:
    """Stop every running run; the command waits until they stopped."""
    return _floop("sleep")


def wake_argv() -> list[str]:
    return _floop("wake")
