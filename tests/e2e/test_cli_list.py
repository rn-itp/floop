# ABOUTME: E2E tests for `flow-factory list` and `run --help`: the real flows folder, a broken
# ABOUTME: flow giving exit 1 and its error, and no flows at all.
import pytest

pytestmark = pytest.mark.e2e


def test_list_shows_the_real_flows(ff):
    out = ff("list").stdout
    for name in ("implement-review", "toy", "toy-agent"):
        assert f"\n{name}  " in "\n" + out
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
    (ff_home / "config.toml").write_text(f'flow_paths = ["{flows.as_posix()}"]\n')
    result = ff("list", check=False)
    assert result.returncode == 1
    assert "bad  cannot load:" in result.stdout
    assert "kaboom" in result.stdout


def test_list_without_flows(ff, ff_home, tmp_path):
    flows = tmp_path / "empty"
    flows.mkdir()
    (ff_home / "config.toml").write_text(f'flow_paths = ["{flows.as_posix()}"]\n')
    assert f"no flows found in {flows}" in ff("list").stdout


@pytest.mark.parametrize("args", [["run", "--help"], ["run"]])
def test_run_without_a_flow_lists_flows(ff, args):
    result = ff(*args, check=False)
    assert result.returncode == (0 if args[-1] == "--help" else 2)
    assert "implement-review  Implement a plan" in result.stdout
    assert "toy  " in result.stdout
    assert "--rounds" not in result.stdout
    assert "flow-factory list" in result.stdout
    assert "unknown flow" not in result.stderr
