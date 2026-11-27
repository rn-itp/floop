#!/usr/bin/env bash
# ABOUTME: Spike 25: does an agent in a per-repo sandbox see the parent folder's CLAUDE.md and
# ABOUTME: .claude/skills when only those are mounted read-only at the same path (Haiku, cheap)?
set -euo pipefail

PARENT="$HOME/scratch/floop-spike25-parent"
REPO="$PARENT/child-repo"
WT="$REPO/.worktrees/run1"
NAME="floop-spike25"
GIT=(git -c core.hooksPath=/dev/null -c core.fsmonitor=false)

step() { printf '\n=== %s (%s)\n' "$1" "$(date +%H:%M:%S)"; }
in_sbx() { sbx exec -w "$1" "$NAME" sh -c "$2" </dev/null; }

step "parent folder with CLAUDE.md and a skill, child repo with a worktree"
rm -rf "$PARENT"
mkdir -p "$PARENT/.claude/skills/parent-marker" "$PARENT/secret-dir"
printf '# Parent rules\n\nThe parent codeword is PELICAN-42.\n' >"$PARENT/CLAUDE.md"
cat >"$PARENT/.claude/skills/parent-marker/SKILL.md" <<'EOF'
---
name: parent-marker
description: Use when asked for the parent skill codeword.
---
The parent skill codeword is WALRUS-17.
EOF
echo "TOKEN=real-secret" >"$PARENT/secret-dir/.env"
mkdir -p "$REPO"
"${GIT[@]}" -C "$REPO" init -q
echo "# child" >"$REPO/README.md"
"${GIT[@]}" -C "$REPO" add README.md
"${GIT[@]}" -C "$REPO" -c user.name=s -c user.email=s@s commit -qm init
"${GIT[@]}" -C "$REPO" worktree add -q "$WT" -b run1

step "sandbox: child repo read-write, parent CLAUDE.md and .claude read-only, an empty file over .env"
EMPTY="$HOME/scratch/floop-spike25-empty"
: >"$EMPTY"
if sbx ls --json </dev/null | grep -q "\"$NAME\""; then sbx rm --force "$NAME" </dev/null; fi
sbx create --no-input --no-progress --skills off --name "$NAME" claude "$REPO" \
  "$PARENT/CLAUDE.md:ro" "$PARENT/.claude:ro" "$EMPTY:$PARENT/secret-dir/.env:ro" </dev/null \
  || echo "CREATE FAILED (maybe src:dst mounts unsupported); retrying without the mask"
if ! sbx ls --json </dev/null | grep -q "\"$NAME\""; then
  sbx create --no-input --no-progress --skills off --name "$NAME" claude "$REPO" \
    "$PARENT/CLAUDE.md:ro" "$PARENT/.claude:ro" </dev/null
fi
sbx ls --json </dev/null | python3 -c "
import json, sys
for s in json.load(sys.stdin):
    if s.get('name') == '$NAME':
        print('mounts:', s.get('mounts'))"

step "what the sandbox sees of the parent"
in_sbx "$WT" "ls -la '$PARENT' '$PARENT/.claude/skills'; cat '$PARENT/secret-dir/.env' 2>&1 | head -2; echo '--'"
in_sbx "$WT" "touch '$PARENT/.claude/x' && echo 'WRITE SUCCEEDED (bad)' || echo 'write refused (good)'"

step "claude from the worktree, --setting-sources project,local"
in_sbx "$WT" "claude -p --model haiku --setting-sources project,local --permission-mode bypassPermissions \
  'Answer in two lines without using any tools. Line 1: the parent codeword from your CLAUDE.md context, or NONE. \
Line 2: the names of all skills available to you, comma separated, or NONE.'"

step "the same with --add-dir on the parent folder (only its CLAUDE.md and .claude are mounted)"
in_sbx "$WT" "claude -p --model haiku --setting-sources project,local --permission-mode bypassPermissions \
  --add-dir '$PARENT' -- 'Without tools, list the names of all skills available to you that contain the word parent, or NONE.'"

step "clean up"
sbx rm --force "$NAME" </dev/null
rm -rf "$PARENT" "$EMPTY"
