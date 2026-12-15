#!/usr/bin/env bash
# ABOUTME: Spike 23: runs the release-notes example (Haiku, local executor) through a revise loop,
# ABOUTME: then prints its LangGraph checkpoint history and a Send fan-out's, per node and task.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/tmp/spike-out/23"
rm -rf "$OUT" && mkdir -p "$OUT/home" "$OUT/repo"
git=(git -C "$OUT/repo" -c user.name=Ann -c user.email=a@x)
"${git[@]}" init -q
for msg in first "Add login page" "Fix crash on empty cart"; do
  "${git[@]}" commit -q --allow-empty -m "$msg"
done
mkdir -p "$OUT/home/flows"
ln -s "$ROOT/docs/examples/flows/release_notes" "$OUT/home/flows/release_notes"
cat >"$OUT/home/config.toml" <<EOF
model_override = "haiku"
[isolation.workspace-readonly]
executor = "local"
EOF
floop() { FLOOP_HOME="$OUT/home" "$ROOT/.venv/bin/floop" "$@"; }
run_id=$(floop run release-notes --project "$OUT/repo" --since HEAD~2 | awk '/^run /{print $2}')
echo "run $run_id"
floop respond "$run_id" --set decision=revise --set "note=Shorter." >/dev/null
floop respond "$run_id" --set decision=approve | tail -1
"$ROOT/.venv/bin/python" "$ROOT/spikes/23_checkpoint_history.py" "$OUT/home" "$run_id" "$OUT"
