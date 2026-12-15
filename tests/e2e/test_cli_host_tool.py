# ABOUTME: E2E tests for ctx.host_tool through the real CLI: a flow that runs `git --version` on
# ABOUTME: the host, shown by `show` with `host`; and the refusal when config.toml does not list it.
import pytest

from ..conftest import only_flows

pytestmark = pytest.mark.e2e

FLOW = '''# ABOUTME: test flow
# ABOUTME: runs git on the host
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from floop.context import FlowContext


class Args(BaseModel):
    """Run git --version on the host."""


class State(TypedDict, total=False):
    out: str


def build(ctx: FlowContext) -> StateGraph:
    def tool(state: State) -> State:
        done = ctx.host_tool(["git", "--version"], cwd=Path("/"))
        return {"out": done.stdout}

    graph = StateGraph(State)
    graph.add_node("tool", tool)
    graph.add_edge(START, "tool")
    graph.add_edge("tool", END)
    return graph
'''


def setup(ff_home, tmp_path, host_tools):
    flows = tmp_path / "flows"
    (flows / "hostflow").mkdir(parents=True)
    (flows / "hostflow" / "flow.py").write_text(FLOW)
    only_flows(ff_home, flows)
    (ff_home / "config.toml").write_text(f"host_tools = {host_tools}\n")


def test_a_listed_host_tool_runs_and_show_marks_it(ff, ff_home, tmp_path):
    setup(ff_home, tmp_path, '["git"]')
    out = ff("run", "hostflow").stdout
    run_id = out.splitlines()[0].split()[1]
    shown = ff("show", run_id).stdout
    assert "host git --version" in shown


def test_an_unlisted_host_tool_fails_the_run_with_the_refusal(ff, ff_home, tmp_path):
    setup(ff_home, tmp_path, "[]")
    result = ff("run", "hostflow", check=False)
    assert result.returncode != 0
    assert "`git` is not a host tool" in result.stdout + result.stderr
