# ABOUTME: Integration tests for flow discovery: real flow folders on disk, imported for real.
# ABOUTME: Covers naming, skipping, broken flows, duplicate names and sibling imports.
from pathlib import Path

import pytest

from floop.config import Config
from floop.discovery import FlowError, find_flow, flow_dirs

pytestmark = pytest.mark.integration

VALID_FLOW = """\
from pydantic import BaseModel
from langgraph.graph import StateGraph


class Args(BaseModel):
    label: str = "x"


def build(ctx):
    return StateGraph(dict)
"""


def make_flow(root: Path, folder: str, source: str = VALID_FLOW) -> Path:
    d = root / folder
    d.mkdir(parents=True)
    (d / "flow.py").write_text(source)
    return d


def config_for(*paths: Path) -> Config:
    return Config(home=paths[0], flow_paths=list(paths), opener=None)


def test_discovers_flow_with_dashed_name(tmp_path):
    make_flow(tmp_path, "my_flow")
    config = config_for(tmp_path)
    assert flow_dirs(config) == {"my-flow": tmp_path / "my_flow"}
    spec = find_flow(config, "my-flow")
    assert spec.dir == tmp_path / "my_flow"
    assert spec.args_model.__name__ == "Args"
    assert callable(spec.build)


def test_skips_folder_without_flow_py(tmp_path):
    (tmp_path / "notes").mkdir()
    assert flow_dirs(config_for(tmp_path)) == {}


def test_missing_args_raises(tmp_path):
    make_flow(tmp_path, "broken", "def build(ctx):\n    return None\n")
    with pytest.raises(FlowError, match="flow.py"):
        find_flow(config_for(tmp_path), "broken")


def test_duplicate_names_raise_with_both_dirs(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    make_flow(a, "same")
    make_flow(b, "same")
    with pytest.raises(FlowError) as info:
        flow_dirs(config_for(a, b))
    assert str(a / "same") in str(info.value)
    assert str(b / "same") in str(info.value)


def test_flow_can_import_sibling_module(tmp_path):
    d = make_flow(tmp_path, "sib", "from .helper import VALUE\n" + VALID_FLOW)
    (d / "helper.py").write_text("VALUE = 42\n")
    assert find_flow(config_for(tmp_path), "sib").module.VALUE == 42


def test_find_flow_unknown_lists_known(tmp_path):
    make_flow(tmp_path, "alpha")
    with pytest.raises(FlowError, match="alpha"):
        find_flow(config_for(tmp_path), "beta")


def test_flows_with_same_sibling_module_name_are_isolated(tmp_path):
    for name in ("a", "b"):
        d = make_flow(tmp_path, name, "from .helpers import NAME\n" + VALID_FLOW)
        (d / "helpers.py").write_text(f"NAME = {name!r}\n")
    a, b = (find_flow(config_for(tmp_path), name) for name in ("a", "b"))
    assert a.module.NAME == "a"
    assert b.module.NAME == "b"


def test_lazy_sibling_import_after_load(tmp_path):
    d = make_flow(
        tmp_path,
        "lazy",
        VALID_FLOW + "\n\ndef late():\n    from .helpers import NAME\n    return NAME\n",
    )
    (d / "helpers.py").write_text("NAME = 'late'\n")
    assert find_flow(config_for(tmp_path), "lazy").module.late() == "late"


def test_syntax_error_is_flow_error(tmp_path):
    make_flow(tmp_path, "bad", "def oops(:\n")
    with pytest.raises(FlowError, match="flow.py"):
        find_flow(config_for(tmp_path), "bad")


def test_find_flow_ignores_broken_other_flow(tmp_path):
    make_flow(tmp_path, "good")
    make_flow(tmp_path, "bad", "def oops(:\n")
    assert find_flow(config_for(tmp_path), "good").name == "good"


def test_load_flow_missing_folder_is_flow_error(tmp_path):
    from floop.discovery import load_flow

    with pytest.raises(FlowError, match="gone"):
        load_flow("gone", tmp_path / "gone")


def test_list_flows_survives_a_broken_flow(tmp_path):
    from floop.listing import list_flows

    good = VALID_FLOW.replace(
        '    label: str = "x"',
        '    """Say hello."""\n\n    label: str = Field(description="Who")',
    ).replace("from pydantic import BaseModel", "from pydantic import BaseModel, Field")
    make_flow(tmp_path, "zeta", good)
    make_flow(tmp_path, "alpha", "raise RuntimeError('bad import')\n")
    make_flow(tmp_path, "mid", "def build(ctx):\n    return None\n")
    listings = list_flows(config_for(tmp_path))
    assert [f.name for f in listings] == ["alpha", "mid", "zeta"]
    assert "RuntimeError: bad import" in listings[0].error
    assert "Args" in listings[1].error
    assert listings[2].error is None
    assert listings[2].description == "Say hello."
    assert [(a.option, a.default, a.description) for a in listings[2].args] == [
        ("--label", "required", "Who")
    ]


def test_a_flow_with_an_alias_argument_is_refused(tmp_path):
    make_flow(tmp_path, "shadow", VALID_FLOW.replace("label", "alias"))
    with pytest.raises(FlowError, match="field 'alias' is reserved by floop"):
        find_flow(config_for(tmp_path), "shadow")


def test_the_alias_hook_is_picked_up(tmp_path):
    hook = VALID_FLOW + "\n\ndef alias(args):\n    return args.label.upper()\n"
    make_flow(tmp_path, "hooked", hook)
    make_flow(tmp_path, "plain")
    spec = find_flow(config_for(tmp_path), "hooked")
    assert spec.alias(spec.args_model(label="Mine")) == "MINE"
    assert find_flow(config_for(tmp_path), "plain").alias is None


def test_a_non_callable_alias_is_refused(tmp_path):
    make_flow(tmp_path, "bad", VALID_FLOW + "\nalias = 'x'\n")
    with pytest.raises(FlowError, match="alias"):
        find_flow(config_for(tmp_path), "bad")


def test_a_flow_with_a_detach_argument_is_refused(tmp_path):
    make_flow(tmp_path, "shadow2", VALID_FLOW.replace("label", "detach"))
    with pytest.raises(FlowError, match="field 'detach' is reserved by floop"):
        find_flow(config_for(tmp_path), "shadow2")
