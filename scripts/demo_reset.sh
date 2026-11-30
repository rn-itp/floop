#!/usr/bin/env bash
# ABOUTME: Creates a fresh scratch copy of demo/ as its own git repo (baseline commit on main),
# ABOUTME: for flows to target. Refuses to replace an existing copy unless FORCE=1.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="${1:-$HOME/scratch/floop-demo}"

if [ -e "$TARGET" ]; then
  if [ "${FORCE:-0}" != "1" ]; then
    echo "$TARGET already exists (it may hold worktrees or unmerged branches)." >&2
    echo "Re-run with FORCE=1 to delete and recreate it." >&2
    exit 1
  fi
  rm -rf "$TARGET"
fi

# demo/ is writable by agents working on floop: never copy a .git planted there, and run git
# with hooks and fsmonitor off (floop.git.GIT_SAFETY).
GIT=(git -c core.hooksPath=/dev/null -c core.fsmonitor=false)

mkdir -p "$TARGET"
tar -C "$ROOT/demo" --exclude=.git -cf - . | tar -C "$TARGET" -xf -
"${GIT[@]}" -C "$TARGET" init -q -b main
"${GIT[@]}" -C "$TARGET" add -A
"${GIT[@]}" -C "$TARGET" -c user.name="floop" -c user.email="floop@localhost" \
  commit -q -m "chore: baseline of the library-loans demo"
echo "Demo project ready at $TARGET"
