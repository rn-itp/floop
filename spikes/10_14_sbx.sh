#!/usr/bin/env bash
# ABOUTME: Spikes 10-14 (sbx): shared login, read-only mounts, exec cwd/env/stdin/exit codes,
# ABOUTME: stopped-sandbox startup time, and whether host paths keep the same absolute path inside.
set -uo pipefail
NAME="${NAME:-floop-spike}"
DEMO="${DEMO:-$HOME/scratch/floop-demo}"
RO="$(mktemp -d "$HOME/scratch/floop-ro.XXXX")"; echo "host-secret" > "$RO/readme.txt"
t() { local s=$(python3 -c 'import time;print(time.time())'); "$@"; local rc=$?; python3 -c "import time;print(f'  [{time.time()-$s:.1f}s rc=$rc]')"; return $rc; }

echo "== create (project rw + extra dir :ro)"
sbx rm -f "$NAME" >/dev/null 2>&1 || true
t sbx create --no-input --no-progress --name "$NAME" claude "$DEMO" "$RO:ro"

echo "== 14: same absolute path inside?"
sbx exec -w "$DEMO" "$NAME" sh -c 'pwd; ls; echo HOME=$HOME; id -un'
sbx exec "$NAME" ls -la "$RO"

echo "== 11: read-only mount enforced?"
sbx exec "$NAME" sh -c "echo x > '$RO/new.txt'"; echo "  write to :ro mount rc=$?"
sbx exec "$NAME" sh -c "echo x > '$DEMO/sbx-write.txt'"; echo "  write to rw project rc=$?"; ls "$DEMO/sbx-write.txt" && rm "$DEMO/sbx-write.txt"
echo "  host files outside mounts visible?"; sbx exec "$NAME" ls "$HOME/.ssh" "$HOME/Repos" 2>&1 | head -3

echo "== 12: cwd, env, stdin, exit codes"
sbx exec -w "$DEMO/src" -e FOO=bar "$NAME" sh -c 'echo "cwd=$(pwd) FOO=$FOO"'
echo "hello-stdin" | sbx exec -i "$NAME" sh -c 'read x; echo "got: $x"'
sbx exec "$NAME" sh -c 'exit 42'; echo "  exit 42 -> rc=$?"
sbx exec "$NAME" does-not-exist; echo "  missing cmd -> rc=$?"
sbx exec no-such-sandbox-xyz true 2>/dev/null; echo "  missing sandbox -> rc=$?"
echo "  stdout/stderr separate?"; sbx exec "$NAME" sh -c 'echo OUT; echo ERR >&2' 2>/dev/null

echo "== 10: claude login inside a fresh sandbox (no /login done)"
t sbx exec -w "$DEMO" "$NAME" claude -p "Reply with the single word: pong" --model haiku </dev/null
sbx exec "$NAME" sh -c 'claude --version; ls -A ~/.claude 2>/dev/null | head; env | grep -i -E "anthropic|claude" | sed "s/=.*/=<redacted>/"'

echo "== 12: startup time of a stopped sandbox"
t sbx stop "$NAME"
t sbx exec "$NAME" true
t sbx exec "$NAME" true
