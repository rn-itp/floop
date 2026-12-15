# ABOUTME: Finds flows by location (general: ~/.floop/flows; project: .floop/flows up the tree),
# ABOUTME: imports their flow.py, and turns a flow's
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
    """Optional `alias(args) -> str`: a run's alias unless `--alias` is given."""


RESERVED_ARGS = ("alias", "detach", "dir")
"""Option names floop owns on every flow; a flow's `Args` cannot have a field of that name."""


def flow_name(folder: Path) -> str:
    return folder.name.replace("_", "-")


FLOWS_PACKAGE = "floop_flows"


@dataclass(frozen=True)
class FlowLocation:
    name: str
    dir: Path
    project: Path | None
    """The project folder a project flow belongs to; None for a general flow."""


def general_flows_dir(config: Config) -> Path:
    return config.home / "flows"


def floop_folders(config: Config, start: Path) -> list[Path]:
    """Every `.floop` folder from `start` up to the file system root, nearest first. The home
    folder is skipped (its `.floop` is the floop home) and so is the floop home itself."""
    home = Path.home().resolve()
    floop_home = config.home.resolve()
    found = []
    here = start.resolve()
    for folder in (here, *here.parents):
        if folder == home:
            continue
        candidate = folder / ".floop"
        if candidate.is_dir() and candidate.resolve() != floop_home:
            found.append(candidate)
    return found


def _flows_in(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if (p / "flow.py").is_file())


def general_flow_dirs(config: Config) -> list[Path]:
    return _flows_in(general_flows_dir(config))


def find_flows(config: Config, start: Path) -> dict[str, FlowLocation]:
    """Every flow visible from `start`: the general flows and the project flows of `start` and
    of every folder above it. The same name twice is a FlowError that names both folders."""
    found: dict[str, FlowLocation] = {}
    places = [(general_flows_dir(config), None)]
    places += [(f / "flows", f.parent) for f in floop_folders(config, start)]
    for root, project in places:
        for folder in _flows_in(root):
            name = flow_name(folder)
            if name in found:
                raise FlowError(f"flow {name!r} is defined twice: {found[name].dir} and {folder}")
            found[name] = FlowLocation(name, folder, project)
    return found


def find_flow(config: Config, name: str, start: Path) -> FlowLocation:
    """Where a flow is. It does not import it: the caller checks trust first (`load_flow`)."""
    flows = find_flows(config, start)
    if name not in flows:
        known = ", ".join(sorted(flows)) or "none"
        raise FlowError(f"unknown flow {name!r} (known flows: {known})")
    return flows[name]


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
    floop's `--alias` and `--detach`, and `callback` is called as `callback(args, alias, detach)`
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
                ["--alias", "run_alias"],
                help="Short name for the run, accepted wherever a run id is; "
                "default: the flow's own, else none",
            )
        )
        params.append(
            click.Option(
                ["--detach"],
                is_flag=True,
                help="Start the run in a background process, print its id and return",
            )
        )
        params.append(
            click.Option(
                ["--dir", "start_dir"],
                help="Folder to find project flows from (already used to find this flow)",
            )
        )

    def invoke(**values: Any) -> None:
        run_alias = values.pop("run_alias", None)
        detach = values.pop("detach", False)
        values.pop("start_dir", None)
        try:
            args = model.model_validate(values)
        except ValidationError as exc:
            raise click.UsageError(str(exc)) from exc
        if name_option:
            callback(args, run_alias, detach)
        else:
            callback(args)

    return click.Command(name=None, params=params, callback=invoke, help=model.__doc__)
