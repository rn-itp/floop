# ABOUTME: Hashes a flow folder (every file's relative path and bytes) so a resumed run can tell
# ABOUTME: whether its flow changed since the run started. Bytecode and hidden files are ignored.
import hashlib
from pathlib import Path

# Exit code of `respond` and `resume` when the flow changed and the change was not accepted.
FLOW_CHANGED_EXIT = 3


def _ignored(rel: Path) -> bool:
    """Bytecode caches, and hidden files and folders (`.DS_Store`, vim swap files, tool caches)."""
    return rel.suffix == ".pyc" or any(
        part == "__pycache__" or part.startswith(".") for part in rel.parts
    )


def flow_hash(flow_dir: Path) -> str:
    digest = hashlib.sha256()
    files = sorted(
        p for p in flow_dir.rglob("*") if p.is_file() and not _ignored(p.relative_to(flow_dir))
    )
    for path in files:
        digest.update(path.relative_to(flow_dir).as_posix().encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()
