# ABOUTME: Decides how a file is opened from the TUI: text in the editor (read-only), anything
# ABOUTME: else with the opener. Pure; the TUI runs the command.
import os
import shlex
from dataclasses import dataclass
from pathlib import Path

TEXT_SUFFIXES = {
    ".md", ".mdx", ".txt", ".patch", ".diff", ".log", ".json", ".jsonl",
    ".toml", ".yaml", ".yml", ".py", ".sh",
}  # fmt: skip
VI_FAMILY = {"vi", "vim", "nvim", "view"}


def editor_command() -> list[str]:
    """$VISUAL, else $EDITOR, else vi."""
    return shlex.split(os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi")


@dataclass(frozen=True)
class OpenCommand:
    argv: list[str]  # the file's path is the last argument
    suspend: bool  # needs the terminal: the TUI is suspended while it runs
    read_only_copy: bool  # the caller opens a read-only copy of the file instead of the file


def open_command(path: Path, opener: str, editor: list[str]) -> OpenCommand:
    suffix = path.suffix.lower()
    if suffix and suffix not in TEXT_SUFFIXES:
        return OpenCommand([opener, str(path)], suspend=False, read_only_copy=False)
    if Path(editor[0]).name in VI_FAMILY:
        return OpenCommand([*editor, "-R", str(path)], suspend=True, read_only_copy=False)
    return OpenCommand([*editor, str(path)], suspend=True, read_only_copy=True)


PAGE_SUFFIXES = {".html", ".htm"}


def gate_files(payload: dict, run_dir: Path) -> list[tuple[str, Path]]:
    """The artifacts of a gate payload as (label, path), pages first."""
    files = [(f"{k}: {v}", run_dir / v) for k, v in payload.get("artifacts", {}).items()]
    return sorted(files, key=lambda f: f[1].suffix.lower() not in PAGE_SUFFIXES)
