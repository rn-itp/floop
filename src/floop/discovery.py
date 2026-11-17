# ABOUTME: Finds flows in the configured flow_paths, imports their flow.py, and turns a flow's
# ABOUTME: pydantic Args model into a click command so flow arguments become CLI options.
from __future__ import annotations

import importlib.util
import sys
import types
import typing
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, Literal

import click
from pydantic import BaseModel, ValidationError

from floop.config import Config

if TYPE_CHECKING:
    from langgraph.graph import StateGraph

    from floop.context import FlowContext


class FlowError(Exception):
    """A flow cannot be found, loaded or used."""


@dataclass(frozen=True)
class FlowSpec:
    name: str
    dir: Path
    module: ModuleType
    args_model: type[BaseModel]
    build: Callable[[FlowContext], StateGraph]
    delete: Callable[[FlowContext, dict[str, Any]], None] | None = None
    """Optional cleanup hook `delete(ctx, state)`, called before a run is deleted."""
    alias: Callable[[Any], str] | None = None
    """Optional `alias(args) -> str`: the name a run of this flow gets unless `--name` is given."""


RESERVED_ARGS = ("name", "detach")
"""Option names floop owns on every flow; a flow's `Args` cannot have a field of that name."""


def flow_name(folder: Path) -> str:
    return folder.name.replace("_", "-")


FLOWS_PACKAGE = "floop_flows"


def flow_dirs(config: Config) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for root in config.flow_paths:
        for folder in sorted(p for p in root.iterdir() if (p / "flow.py").is_file()):
            name = flow_name(folder)
            if name in found:
                raise FlowError(f"flow {name!r} is defined twice: {found[name]} and {folder}")
            found[name] = folder
    return found


def discover_flows(config: Config) -> dict[str, FlowSpec]:
    return {name: load_flow(name, folder) for name, folder in flow_dirs(config).items()}


def find_flow(config: Config, name: str) -> FlowSpec:
    folders = flow_dirs(config)
    if name not in folders:
        known = ", ".join(sorted(folders)) or "none"
        raise FlowError(f"unknown flow {name!r} (known flows: {known})")
    return load_flow(name, folders[name])


def load_flow(name: str, folder: Path) -> FlowSpec:
    """Import flow.py as the package `floop_flows.<folder>`, so each flow's sibling
    modules (imported relatively: `from .render import x`) stay separate from other flows'."""
    source = folder / "flow.py"
    if not source.is_file():
        raise FlowError(f"flow {name!r}: {source} does not exist")
    if FLOWS_PACKAGE not in sys.modules:
        root = types.ModuleType(FLOWS_PACKAGE)
        root.__path__ = []
        sys.modules[FLOWS_PACKAGE] = root
    module_name = f"{FLOWS_PACKAGE}.{folder.name}"
    for cached in [m for m in sys.modules if m == module_name or m.startswith(module_name + ".")]:
        del sys.modules[cached]
    spec = importlib.util.spec_from_file_location(
        module_name, source, submodule_search_locations=[str(folder)]
    )
    if spec is None or spec.loader is None:
        raise FlowError(f"cannot import {source}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        del sys.modules[module_name]
        raise FlowError(f"cannot load {source}: {type(exc).__name__}: {exc}") from exc
    args_model = getattr(module, "Args", None)
    build = getattr(module, "build", None)
    if not (isinstance(args_model, type) and issubclass(args_model, BaseModel)):
        raise FlowError(f"{source} must define `class Args(BaseModel)`")
    if not callable(build):
        raise FlowError(f"{source} must define `build(ctx)`")
    delete = getattr(module, "delete", None)
    if delete is not None and not callable(delete):
        raise FlowError(f"{source}: `delete` must be a function delete(ctx, state)")
    alias = getattr(module, "alias", None)
    if alias is not None and not callable(alias):
        raise FlowError(f"{source}: `alias` must be a function alias(args) -> str")
    for reserved in RESERVED_ARGS:
        if reserved in args_model.model_fields:
            raise FlowError(f"{source}: field {reserved!r} is reserved by floop")
    return FlowSpec(
        name=name,
        dir=folder,
        module=module,
        args_model=args_model,
        build=build,
        delete=delete,
        alias=alias,
    )


_CLICK_TYPES: dict[Any, click.ParamType] = {
    str: click.STRING,
    int: click.INT,
    float: click.FLOAT,
    Path: click.Path(path_type=Path),
}


def args_command(
    model: type[BaseModel],
    callback: Callable[..., None],
    name_option: bool = False,
) -> click.Command:
    """A click command with an option per field of `model`. With `name_option` it also has
    floop's `--name` and `--detach`, and `callback` is called as `callback(args, name, detach)`
    (else `callback(args)`)."""
    params: list[click.Parameter] = []
    for field_name, field in model.model_fields.items():
        option = "--" + field_name.replace("_", "-")
        required = field.is_required()
        default = None if required else field.default
        annotation = field.annotation
        if annotation is bool:
            negative = "--no-" + field_name.replace("_", "-")
            params.append(
                click.Option(
                    [f"{option}/{negative}", field_name],
                    default=default,
                    required=required,
                    help=field.description,
                    show_default=not required,
                )
            )
            continue
        if typing.get_origin(annotation) is Literal:
            param_type: click.ParamType = click.Choice(
                [str(v) for v in typing.get_args(annotation)]
            )
        elif annotation in _CLICK_TYPES:
            param_type = _CLICK_TYPES[annotation]
        else:
            raise FlowError(
                f"{model.__name__}.{field_name}: unsupported argument type {annotation!r} "
                "(use str, int, float, bool, Path or Literal)"
            )
        params.append(
            click.Option(
                [option, field_name],
                type=param_type,
                default=default,
                required=required,
                help=field.description,
                show_default=not required,
            )
        )

    if name_option:
        params.append(
            click.Option(
                ["--name", "run_name"],
                help="Name (alias) for the run, accepted wherever a run id is; "
                "default: the flow's own or <flow>-<date>-<4 hex>",
            )
        )

    if name_option:
        params.append(
            click.Option(
                ["--detach"],
                is_flag=True,
                help="Start the run in a background process, print its id and return",
            )
        )

    def invoke(**values: Any) -> None:
        run_name = values.pop("run_name", None)
        detach = values.pop("detach", False)
        try:
            args = model.model_validate(values)
        except ValidationError as exc:
            raise click.UsageError(str(exc)) from exc
        if name_option:
            callback(args, run_name, detach)
        else:
            callback(args)

    return click.Command(name=None, params=params, callback=invoke, help=model.__doc__)
