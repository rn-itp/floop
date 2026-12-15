# ABOUTME: Integration test (sbx, Haiku): an agent in a child repo's sandbox sees its parent
# ABOUTME: folder's CLAUDE.md and skills, through mounts_readonly and add_dirs (spike 25 as a test).
import shutil
import subprocess

import pytest

from ..conftest import TEST_FLOWS, only_flows
from ..sbx_support import remove_sandboxes_mounting, sbx_isolation_toml

pytestmark = [pytest.mark.integration, pytest.mark.sbx]

CODEWORD = "PELICAN-5512"
SKILL = "walrus-check"
PROMPT = (
    "Your project instructions (CLAUDE.md) name a code word, and you have one skill that is not "
    "built in. In the word field put the code word, then `|`, then the skill's name. "
    "Use no tools. Ignore this placeholder: $word\n"
)


def test_the_agent_names_the_parents_codeword_and_skill(ff, ff_home, tmp_path):
    parent = (tmp_path / "parent").resolve()
    child = parent / "child"
    child.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(child)], check=True)
    (parent / "CLAUDE.md").write_text(f"The code word of this project folder is {CODEWORD}.\n")
    skill = parent / ".claude" / "skills" / SKILL
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        f"---\nname: {SKILL}\ndescription: Checks walruses. Use it when asked about walruses.\n"
        "---\nCheck the walrus.\n"
    )
    flows = tmp_path / "my-flows"
    shutil.copytree(TEST_FLOWS / "toy_agent", flows / "toy_agent")
    folder = flows / "toy_agent"
    profile = folder / "agents" / "echo.toml"
    profile.write_text(
        profile.read_text().replace('isolation = "local"', 'isolation = "workspace-readwrite"')
    )
    (folder / "prompts" / "echo.md").write_text(PROMPT)
    only_flows(ff_home, flows)
    (ff_home / "config.toml").write_text(
        'opener = "true"\nmodel_override = "haiku"\n'
        + sbx_isolation_toml()
        + f'[project."{child}"]\n'
        f'mounts_readonly = ["{parent}/CLAUDE.md", "{parent}/.claude"]\n'
        f'add_dirs = ["{parent}"]\n'
    )
    try:
        result = ff("run", "toy-agent", "--cwd", str(child), timeout=300)
        run_id = result.stdout.split()[1]
        assert f"run {run_id} done" in result.stdout
        traces = "".join(
            p.read_text() for p in (ff_home / "runs" / run_id / "calls").glob("*.jsonl")
        )
        assert CODEWORD in traces
        assert SKILL in traces
    finally:
        remove_sandboxes_mounting(tmp_path)
