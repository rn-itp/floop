#!/usr/bin/env bash
# ABOUTME: Spike 11b: can the project be read-only for a reviewer sandbox? The primary workspace must
# ABOUTME: be rw, so try an empty rw scratch dir as primary plus the project as an extra :ro mount.
set -uo pipefail
DEMO="${DEMO:-$HOME/scratch/floop-demo}"; NAME="${NAME:-floop-spike-ro}"
echo "== A: project itself as primary :ro"
sbx create --no-input --no-progress --name "$NAME" claude "$DEMO:ro" 2>&1 | grep -i error
echo "== B: empty scratch dir as primary, project as extra :ro (same path)"
SCRATCH="$(mktemp -d "$HOME/scratch/floop-ro-primary.XXXX")"
sbx rm -f "$NAME" >/dev/null 2>&1 || true
sbx create --no-input --no-progress --name "$NAME" claude "$SCRATCH" "$DEMO:ro"; echo "create rc=$?"
sbx exec -w "$DEMO" "$NAME" sh -c 'touch x.txt'; echo "  write in ro project rc=$?"
sbx exec -w "$DEMO" "$NAME" git -c safe.directory='*' log -1 --oneline; echo "  git log rc=$?"
sbx exec -w "$DEMO" "$NAME" git -c safe.directory='*' diff --stat HEAD; echo "  git diff rc=$?"
sbx exec -w "$DEMO" "$NAME" claude -p "Reply: pong" --model haiku </dev/null; echo "  claude with cwd=ro project rc=$?"
sbx rm -f "$NAME"; rm -rf "$SCRATCH"
