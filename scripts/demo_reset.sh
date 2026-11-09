#!/usr/bin/env bash
# ABOUTME: Creates a fresh scratch copy of demo/ as its own git repo (baseline commit on main),
# ABOUTME: for flows to target. Refuses to replace an existing copy unless FORCE=1.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="${1:-$HOME/scratch/ff-demo}"

if [ -e "$TARGET" ]; then
  if [ "${FORCE:-0}" != "1" ]; then
    echo "$TARGET already exists (it may hold worktrees or unmerged branches)." >&2
    echo "Re-run with FORCE=1 to delete and recreate it." >&2
    exit 1
  fi
  rm -rf "$TARGET"
fi

mkdir -p "$TARGET"
cp -R "$ROOT/demo/." "$TARGET/"
git -C "$TARGET" init -q -b main
git -C "$TARGET" add -A
git -C "$TARGET" -c user.name="flow-factory" -c user.email="flow-factory@localhost" \
  commit -q -m "chore: baseline of the library-loans demo"
echo "Demo project ready at $TARGET"
