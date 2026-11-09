# ABOUTME: Hashes a flow folder (every file's relative path and bytes) so a resumed run can tell
# ABOUTME: whether its flow changed since the run started. Bytecode caches are ignored.
import hashlib
from pathlib import Path


def flow_hash(flow_dir: Path) -> str:
    digest = hashlib.sha256()
    files = sorted(
        p
        for p in flow_dir.rglob("*")
        if p.is_file() and "__pycache__" not in p.relative_to(flow_dir).parts and p.suffix != ".pyc"
    )
    for path in files:
        digest.update(path.relative_to(flow_dir).as_posix().encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()
