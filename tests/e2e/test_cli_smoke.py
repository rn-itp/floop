# ABOUTME: E2E smoke test: the flow-factory CLI starts and lists its commands.
# ABOUTME: Runs the real CLI in a subprocess.
import pytest

pytestmark = pytest.mark.e2e


def test_help_lists_commands(ff):
    out = ff("--help").stdout
    for command in ("run", "status", "show", "respond", "resume", "graph"):
        assert command in out
