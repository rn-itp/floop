# ABOUTME: The pure part of answering a gate from a form: the fields of a gate's answer schema, and
# ABOUTME: the floop argv that answers a gate, resumes or deletes a run without asking anything.
import sys
from dataclasses import dataclass
from typing import Literal, get_args, get_origin

from pydantic import BaseModel


@dataclass(frozen=True)
class FormField:
    """One answer field: a `choice` among `choices` (a Literal) or free `text`. `default` is
    None when the field is required."""

    name: str
    kind: Literal["choice", "text"]
    choices: tuple[str, ...]
    default: str | None
    required: bool


def form_fields(schema: type[BaseModel]) -> list[FormField]:
    fields = []
    for name, field in schema.model_fields.items():
        literal = get_origin(field.annotation) is Literal
        choices = tuple(str(c) for c in get_args(field.annotation)) if literal else ()
        required = field.is_required()
        default = None if required else str(field.default)
        fields.append(FormField(name, "choice" if literal else "text", choices, default, required))
    return fields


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
