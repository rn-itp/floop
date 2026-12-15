# ABOUTME: E2E tests for `floop list` and `run --help`: general and project flows with their kind
# ABOUTME: and place, untrusted projects (not imported), --dir, a broken flow and no flows at all.
import pytest

from ..conftest import only_flows

pytestmark = pytest.mark.e2e

FLOW = """\
from pathlib import Path

from langgraph.graph import StateGraph
from pydantic import BaseModel


class Args(BaseModel):
    '''A project flow.'''


def build(ctx):
    return StateGraph(dict)
"""


def project_flow(project, name="mine", source=FLOW):
    folder = project / ".floop" / "flows" / name
    folder.mkdir(parents=True)
    (folder / "flow.py").write_text(source)
    return folder


def test_list_shows_the_real_flows_as_general(ff):
    out = ff("list").stdout
    for name in ("implement-review", "toy", "toy-agent"):
        assert f"\n{name}  general  " in "\n" + out
    assert out.index("implement-review") < out.index("\ntoy  ") < out.index("\ntoy-agent  ")
    assert "Implement a plan in a git worktree" in out
    assert "--project PATH" in out
    assert "--rounds INTEGER" in out
    assert "default 2" in out
    assert "required" in out


def test_list_with_a_broken_flow_exits_1(ff, ff_home, tmp_path):
    flows = tmp_path / "flows"
    (flows / "bad").mkdir(parents=True)
    (flows / "bad" / "flow.py").write_text("raise RuntimeError('kaboom')\n")
    (ff_home / "config.toml").write_text("")
    only_flows(ff_home, flows)
    result = ff("list", check=False)
    assert result.returncode == 1
    assert "bad  general  cannot load:" in result.stdout
    assert "kaboom" in result.stdout


def test_list_without_flows(ff, ff_home, tmp_path):
    (ff_home / "config.toml").write_text("")
    only_flows(ff_home)
    out = ff("list").stdout
    assert "no flows found in ~/.floop/flows or in a .floop/flows at or above" in out


def test_list_shows_the_place_of_a_project_flow_and_an_untrusted_one_by_name_only(ff, tmp_path):
    project = tmp_path / "proj"
    marker = tmp_path / "imported"
    project_flow(
        project, source=f"from pathlib import Path\nPath({str(marker)!r}).write_text('x')\n" + FLOW
    )
    result = ff("list", "--dir", str(project))
    assert f"mine  {project}  untrusted: floop trust {project}" in result.stdout
    assert "toy  general  " in result.stdout
    assert not marker.exists()
    ff("trust", str(project))
    out = ff("list", "--dir", str(project)).stdout
    assert f"mine  {project}  A project flow." in out
    assert marker.exists()


def test_list_finds_project_flows_from_a_folder_below_but_not_beside(ff, tmp_path):
    project = tmp_path / "proj"
    project_flow(project)
    (project / "src").mkdir()
    (tmp_path / "beside").mkdir()
    below = ff("list", "--dir", str(project / "src")).stdout
    assert "\nmine  " in "\n" + below
    beside = ff("list", "--dir", str(tmp_path / "beside")).stdout
    assert "\nmine  " not in "\n" + beside


def test_a_duplicate_name_is_an_error_that_names_both_folders(ff, tmp_path):
    project = tmp_path / "proj"
    project_flow(project, name="toy")
    result = ff("list", "--dir", str(project), check=False)
    assert result.returncode == 1
    assert "flow 'toy' is defined twice" in result.stderr
    assert str(project / ".floop" / "flows" / "toy") in result.stderr


@pytest.mark.parametrize("args", [["run", "--help"], ["run"]])
def test_run_without_a_flow_lists_flows(ff, args):
    result = ff(*args, check=False)
    assert result.returncode == (0 if args[-1] == "--help" else 2)
    assert "implement-review  general  Implement a plan" in result.stdout
    assert "toy  " in result.stdout
    assert "--rounds" not in result.stdout
    assert "floop list" in result.stdout
    assert "unknown flow" not in result.stderr
