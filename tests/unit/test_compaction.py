# ABOUTME: Unit tests for when an agent session is compacted: the compact= mode of a call against
# ABOUTME: the context size threshold, and the compaction's own context size.
import pytest

from flow_factory.agents.runner import should_compact
from flow_factory.agents.stream import context_tokens, summarize

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("mode", "tokens", "expected"),
    [
        ("never", 10**9, False),
        ("always", 1, True),
        ("always", None, True),
        ("auto", 99, False),
        ("auto", 100, True),
        ("auto", None, False),
    ],
)
def test_should_compact(mode, tokens, expected):
    assert should_compact(mode, tokens, 100) is expected


def test_unknown_mode_refused():
    with pytest.raises(ValueError, match="sometimes"):
        should_compact("sometimes", 1, 100)


def test_compaction_context_is_its_post_tokens():
    events = [
        {"type": "system", "subtype": "init", "session_id": "s"},
        {
            "type": "system",
            "subtype": "compact_boundary",
            "session_id": "s",
            "compact_metadata": {"pre_tokens": 29644, "post_tokens": 9327},
        },
        {"type": "result", "subtype": "success", "session_id": "s", "is_error": False},
    ]
    summary = summarize(events)
    assert summary.compacted == (29644, 9327)
    assert context_tokens(summary) == 9327
