# ABOUTME: Spike helper: reads claude stream-json from stdin and prints one summary line per event.
# ABOUTME: Shows elapsed time, type/subtype, session id, and usage/result fields when present.
import json
import sys
import time

start = float(sys.argv[1]) if len(sys.argv) > 1 else time.time()
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    e = json.loads(line)
    extra = ""
    if e.get("type") == "result":
        extra = f" is_error={e.get('is_error')} result={str(e.get('result'))[:80]!r} structured={e.get('structured_output')!r}"
    print(f"{time.time() - start:6.2f}s type={e.get('type')} subtype={e.get('subtype')} session_id={e.get('session_id')}{extra}")
