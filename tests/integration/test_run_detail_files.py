# ABOUTME: Integration tests for the run screen's file readers on real files: the incremental
# ABOUTME: Tail, the files an execution wrote, and agent commands and traces from a transcript.
from pathlib import Path

import pytest

from floop.agents.stream import parse
from floop.run_detail import (
    Part,
    Source,
    Tail,
    agent_commands,
    agent_commands_in,
    artifact_files,
    files_written,
    trace_lines,
)

pytestmark = pytest.mark.integration

TRANSCRIPT = Path(__file__).parent.parent / "fixtures" / "agent_call.jsonl"


def append(path: Path, text: str) -> None:
    with path.open("a", encoding="utf-8") as f:
        f.write(text)


def test_tail_returns_only_new_complete_lines(tmp_path):
    log = tmp_path / "run.log"
    log.write_text("one\ntwo\n")
    tail = Tail(log, max_lines=10)
    assert tail.read_new() == ["one", "two"]
    assert tail.read_new() == []
    append(log, "three\n")
    assert tail.read_new() == ["three"]
    assert list(tail.lines) == ["one", "two", "three"]


def test_tail_keeps_a_partial_last_line_for_the_next_read(tmp_path):
    log = tmp_path / "run.log"
    log.write_text("one\ntw")
    tail = Tail(log, max_lines=10)
    assert tail.read_new() == ["one"]
    append(log, "o\r\n")
    assert tail.read_new() == ["two"]


def test_tail_of_a_file_that_appears_later(tmp_path):
    log = tmp_path / "commands" / "001-a.log"
    tail = Tail(log, max_lines=10)
    assert tail.read_new() == []
    log.parent.mkdir()
    log.write_text("hello\n")
    assert tail.read_new() == ["hello"]


def test_tail_keeps_at_most_max_lines(tmp_path):
    log = tmp_path / "run.log"
    log.write_text("".join(f"{i}\n" for i in range(5)))
    tail = Tail(log, max_lines=3)
    tail.read_new()
    append(log, "5\n")
    tail.read_new()
    assert list(tail.lines) == ["3", "4", "5"]


def test_tail_replaces_undecodable_bytes(tmp_path):
    log = tmp_path / "run.log"
    log.write_bytes(b"caf\xc3\xa9 \xff\n")
    assert Tail(log, max_lines=10).read_new() == ["café �"]


def test_files_written_finds_paths_to_existing_files_under_the_run(tmp_path):
    (tmp_path / "artifacts").mkdir()
    (tmp_path / "artifacts" / "plan-r1.md").write_text("12345")
    (tmp_path / "artifacts" / "review-r1.json").write_text("{}")
    (tmp_path / "outside.txt").write_text("x")
    writes = {
        "plan": "artifacts/plan-r1.md",
        "reviews": [{"path": "artifacts/review-r1.json", "note": "artifacts/missing.md"}],
        "again": "artifacts/plan-r1.md",
        "escape": "../outside.txt",
        "absolute": str(tmp_path / "outside.txt"),
        "text": "a long\nmultiline value",
        "n": 3,
        "nul": "a\x00b",
        "huge": "x" * 5000,
        "folder": "artifacts",
    }
    assert files_written(writes, tmp_path / "artifacts" / "..") == [
        ("artifacts/plan-r1.md", 5),
        ("artifacts/review-r1.json", 2),
    ]


def test_artifact_files_are_every_file_under_artifacts(tmp_path):
    (tmp_path / "artifacts" / "sub").mkdir(parents=True)
    (tmp_path / "artifacts" / "b.md").write_text("bb")
    (tmp_path / "artifacts" / "sub" / "a.json").write_text("a")
    (tmp_path / "run.log").write_text("log")
    assert artifact_files(tmp_path) == [("artifacts/b.md", 2), ("artifacts/sub/a.json", 1)]


def test_artifact_files_of_a_run_without_artifacts(tmp_path):
    assert artifact_files(tmp_path) == []


def test_agent_commands_of_a_real_transcript():
    with TRANSCRIPT.open(encoding="utf-8") as f:
        commands = agent_commands(parse(f))
    assert len(commands) == 3
    assert commands[0].startswith("cat src/flow_factory/discovery.py; grep -n ")
    assert commands[1] == "cat > src/flow_factory/listing.py <<'EOF'"
    assert commands[2].startswith("sed -i 's|")


def test_trace_of_a_transcript_tailed_in_two_parts_matches_the_whole(tmp_path):
    lines = TRANSCRIPT.read_text(encoding="utf-8").splitlines(keepends=True)
    copy = tmp_path / "001-implement-r1.jsonl"
    copy.write_text("".join(lines[:5]))
    tail = Tail(copy, max_lines=1000)
    trace = trace_lines(tail.read_new())
    append(copy, "".join(lines[5:]))
    trace += trace_lines(tail.read_new())
    assert trace == trace_lines(lines)
    assert trace[0] == (
        "[init] model claude-sonnet-5-5, session 47aca226-834a-44a0-81a4-e1f2f04320a9"
    )
    assert trace[-2] == "[result] success, 8 turns, $0.2298"


def test_agent_commands_in_a_transcript_with_undecodable_bytes(tmp_path):
    copy = tmp_path / "001-implement-r1.jsonl"
    copy.write_bytes(TRANSCRIPT.read_bytes() + b'{"type": "assistant", "x": "\xff\xc3')
    assert len(agent_commands_in(copy)) == 3


def test_agent_commands_in_a_missing_transcript(tmp_path):
    assert agent_commands_in(tmp_path / "nope.jsonl") == []


def test_a_log_part_keeps_only_the_last_lines(tmp_path):
    log = tmp_path / "run.log"
    log.write_text("".join(f"{i}\n" for i in range(5)))
    part = Part(["head"], Tail(log, max_lines=3))
    assert part.read()
    assert part.lines() == ["head", "2", "3", "4"]
    assert not part.read()
    append(log, "5\n")
    assert part.read()
    assert part.lines() == ["head", "3", "4", "5"]


def test_a_trace_part_keeps_only_the_last_formatted_lines(tmp_path):
    copy = tmp_path / "001-implement-r1.jsonl"
    copy.write_text(TRANSCRIPT.read_text(encoding="utf-8"))
    part = Part(["── call"], Tail(copy, max_lines=2), is_trace=True)
    part.read()
    whole = trace_lines(TRANSCRIPT.read_text(encoding="utf-8").splitlines())
    assert part.lines() == ["── call", *whole[-2:]]


def test_a_source_reads_every_part_and_says_when_one_grew(tmp_path):
    first, second = tmp_path / "a.log", tmp_path / "b.log"
    source = Source([Part(["a:"], Tail(first, 10)), Part(["b:"], Tail(second, 10))])
    assert not source.read()
    assert source.lines() == ["a:", "b:"]
    second.write_text("two\n")
    first.write_text("one\n")
    assert source.read()
    assert source.lines() == ["a:", "one", "b:", "two"]
    assert not Source.of(["fixed"]).read()
