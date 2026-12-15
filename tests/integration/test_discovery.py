# ABOUTME: Integration tests for flow discovery: real flow folders on disk, imported for real.
# ABOUTME: Covers naming, skipping, broken flows, duplicate names and sibling imports.
from pathlib import Path

import pytest

from floop.config import Config
from floop.discovery import FlowError, find_flows, floop_folders, load_flow
from floop.discovery import find_flow as locate_flow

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


def config_for(tmp_path: Path) -> Config:
    return Config(home=tmp_path / "ff-home", opener=None)


def general(tmp_path: Path) -> Path:
    """Where the general flows of the test's floop home live."""
    return tmp_path / "ff-home" / "flows"


def project_flows(project: Path) -> Path:
    return project / ".floop" / "flows"


def find_flow(config: Config, name: str):
    """Locate and import a flow, as `run` does for a trusted project."""
    found = locate_flow(config, name, config.home.parent)
    return load_flow(found.name, found.dir)


def test_discovers_a_general_flow_with_a_dashed_name(tmp_path):
    make_flow(general(tmp_path), "my_flow")
    config = config_for(tmp_path)
    found = find_flows(config, tmp_path)
    assert {n: (f.dir, f.project) for n, f in found.items()} == {
        "my-flow": (general(tmp_path) / "my_flow", None)
    }
    spec = find_flow(config, "my-flow")
    assert spec.dir == general(tmp_path) / "my_flow"
    assert spec.args_model.__name__ == "Args"
    assert callable(spec.build)


def test_skips_folder_without_flow_py(tmp_path):
    (general(tmp_path) / "notes").mkdir(parents=True)
    assert find_flows(config_for(tmp_path), tmp_path) == {}


def test_no_flows_folder_means_no_flows(tmp_path):
    assert find_flows(config_for(tmp_path), tmp_path) == {}


def test_a_project_flow_is_found_in_the_project_and_below_but_not_beside_it(tmp_path):
    project = tmp_path / "project"
    make_flow(project_flows(project), "mine")
    (project / "src" / "deep").mkdir(parents=True)
    (tmp_path / "sibling").mkdir()
    config = config_for(tmp_path)
    for start in (project, project / "src" / "deep"):
        found = find_flows(config, start)["mine"]
        assert (found.dir, found.project) == (project_flows(project) / "mine", project.resolve())
    assert find_flows(config, tmp_path / "sibling") == {}


def test_general_flows_are_found_from_a_folder_outside_the_home_folder(tmp_path):
    make_flow(general(tmp_path), "everywhere")
    assert list(find_flows(config_for(tmp_path), tmp_path)) == ["everywhere"]


def test_the_same_name_in_general_and_a_project_names_both_folders(tmp_path):
    project = tmp_path / "project"
    make_flow(general(tmp_path), "same")
    make_flow(project_flows(project), "same")
    with pytest.raises(FlowError) as info:
        find_flows(config_for(tmp_path), project)
    assert str(general(tmp_path) / "same") in str(info.value)
    assert str(project_flows(project) / "same") in str(info.value)


def test_the_same_name_in_two_nested_projects_names_both_folders(tmp_path):
    outer, inner = tmp_path / "outer", tmp_path / "outer" / "inner"
    make_flow(project_flows(outer), "same")
    make_flow(project_flows(inner), "same")
    with pytest.raises(FlowError) as info:
        find_flows(config_for(tmp_path), inner)
    assert str(project_flows(outer) / "same") in str(info.value)
    assert str(project_flows(inner) / "same") in str(info.value)


def test_a_flow_of_an_outer_project_is_found_from_an_inner_one(tmp_path):
    outer, inner = tmp_path / "outer", tmp_path / "outer" / "inner"
    make_flow(project_flows(outer), "a")
    make_flow(project_flows(inner), "b")
    assert sorted(find_flows(config_for(tmp_path), inner)) == ["a", "b"]


def test_the_walk_skips_the_home_folder_and_the_floop_home(tmp_path, monkeypatch):
    home = tmp_path / "user-home"
    make_flow(home / ".floop" / "flows", "from-home")
    make_flow(tmp_path / "ff-home" / ".floop" / "flows", "from-floop-home")
    work = home / "work"
    work.mkdir()
    monkeypatch.setenv("HOME", str(home))
    config = Config(home=home / ".floop", opener=None)
    assert floop_folders(config, work) == []
    assert find_flows(config, work) == {"from-home": find_flows(config, work)["from-home"]}


def test_a_symlinked_flow_folder_works(tmp_path):
    real = make_flow(tmp_path / "elsewhere", "linked")
    general(tmp_path).mkdir(parents=True)
    (general(tmp_path) / "linked").symlink_to(real)
    assert find_flow(config_for(tmp_path), "linked").name == "linked"


def test_missing_args_raises(tmp_path):
    make_flow(general(tmp_path), "broken", "def build(ctx):\n    return None\n")
    with pytest.raises(FlowError, match="flow.py"):
        find_flow(config_for(tmp_path), "broken")


def test_flow_can_import_sibling_module(tmp_path):
    d = make_flow(general(tmp_path), "sib", "from .helper import VALUE\n" + VALID_FLOW)
    (d / "helper.py").write_text("VALUE = 42\n")
    assert find_flow(config_for(tmp_path), "sib").module.VALUE == 42


def test_find_flow_unknown_lists_known(tmp_path):
    make_flow(general(tmp_path), "alpha")
    with pytest.raises(FlowError, match="alpha"):
        find_flow(config_for(tmp_path), "beta")


def test_flows_with_same_sibling_module_name_are_isolated(tmp_path):
    for name in ("a", "b"):
        d = make_flow(general(tmp_path), name, "from .helpers import NAME\n" + VALID_FLOW)
        (d / "helpers.py").write_text(f"NAME = {name!r}\n")
    a, b = (find_flow(config_for(tmp_path), name) for name in ("a", "b"))
    assert a.module.NAME == "a"
    assert b.module.NAME == "b"


def test_lazy_sibling_import_after_load(tmp_path):
    d = make_flow(
        general(tmp_path),
        "lazy",
        VALID_FLOW + "\n\ndef late():\n    from .helpers import NAME\n    return NAME\n",
    )
    (d / "helpers.py").write_text("NAME = 'late'\n")
    assert find_flow(config_for(tmp_path), "lazy").module.late() == "late"


def test_syntax_error_is_flow_error(tmp_path):
    make_flow(general(tmp_path), "bad", "def oops(:\n")
    with pytest.raises(FlowError, match="flow.py"):
        find_flow(config_for(tmp_path), "bad")


def test_find_flow_ignores_broken_other_flow(tmp_path):
    make_flow(general(tmp_path), "good")
    make_flow(general(tmp_path), "bad", "def oops(:\n")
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
    make_flow(general(tmp_path), "zeta", good)
    make_flow(general(tmp_path), "alpha", "raise RuntimeError('bad import')\n")
    make_flow(general(tmp_path), "mid", "def build(ctx):\n    return None\n")
    listings = list_flows(config_for(tmp_path), tmp_path)
    assert [f.name for f in listings] == ["alpha", "mid", "zeta"]
    assert "RuntimeError: bad import" in listings[0].error
    assert "Args" in listings[1].error
    assert listings[2].error is None
    assert listings[2].description == "Say hello."
    assert [(a.option, a.default, a.description) for a in listings[2].args] == [
        ("--label", "required", "Who")
    ]


def test_list_flows_shows_an_untrusted_project_flow_by_name_without_importing_it(tmp_path):
    from floop.listing import list_flows
    from floop.trust import trust

    project = tmp_path / "project"
    marker = tmp_path / "imported"
    make_flow(
        project_flows(project),
        "mine",
        f"import pathlib\npathlib.Path({str(marker)!r}).write_text('x')\n" + VALID_FLOW,
    )
    config = config_for(tmp_path)
    [row] = list_flows(config, project)
    assert (row.name, row.place, row.trusted, row.error) == (
        "mine",
        str(project.resolve()),
        False,
        None,
    )
    assert not marker.exists()
    trust(config, project)
    [row] = list_flows(config, project)
    assert row.trusted and row.error is None
    assert marker.exists()


def test_a_flow_with_an_alias_argument_is_refused(tmp_path):
    make_flow(general(tmp_path), "shadow", VALID_FLOW.replace("label", "alias"))
    with pytest.raises(FlowError, match="field 'alias' is reserved by floop"):
        find_flow(config_for(tmp_path), "shadow")


def test_the_alias_hook_is_picked_up(tmp_path):
    hook = VALID_FLOW + "\n\ndef alias(args):\n    return args.label.upper()\n"
    make_flow(general(tmp_path), "hooked", hook)
    make_flow(general(tmp_path), "plain")
    spec = find_flow(config_for(tmp_path), "hooked")
    assert spec.alias(spec.args_model(label="Mine")) == "MINE"
    assert find_flow(config_for(tmp_path), "plain").alias is None


def test_a_non_callable_alias_is_refused(tmp_path):
    make_flow(general(tmp_path), "bad", VALID_FLOW + "\nalias = 'x'\n")
    with pytest.raises(FlowError, match="alias"):
        find_flow(config_for(tmp_path), "bad")


def test_a_flow_with_a_detach_argument_is_refused(tmp_path):
    make_flow(general(tmp_path), "shadow2", VALID_FLOW.replace("label", "detach"))
    with pytest.raises(FlowError, match="field 'detach' is reserved by floop"):
        find_flow(config_for(tmp_path), "shadow2")


def test_a_flow_with_a_dir_argument_is_refused(tmp_path):
    make_flow(general(tmp_path), "shadow3", VALID_FLOW.replace("label", "dir"))
    with pytest.raises(FlowError, match="field 'dir' is reserved by floop"):
        find_flow(config_for(tmp_path), "shadow3")
