# floop: spikes

The record of the spikes: questions we settled with a small experiment before code depended on
them. Spikes 1–17 ran in milestone 0; later spikes ran when a milestone needed them. Each entry
gives the command, the relevant output and the conclusion. The design cites spikes by number.

**The spikes are historical.** They show how each result was found, with the tools and the floop
of their date. The recorded outputs below use the names from before the rename to floop (`ff-`
sandboxes, `~/scratch/ff-demo`). The scripts in `spikes/` call the CLI flags, flows and versions of
their date, and their raw output in `tmp/spike-out/` is not kept. Do not expect a script to run
unchanged today. For a new spike, add a script and a section here.

Claude Code version: 2.1.319  ·  sbx version: v0.51.0  ·  OS: macOS 27.0.1 (arm64)
LangGraph 1.2.20 · langgraph-checkpoint-sqlite 3.1.3 · grandalf 0.8 · Python 3.12 (via `uv run`)
Run on 2026-11-09. All Claude calls used `--model haiku` (resolved to `claude-haiku-5-5`) on the
subscription login, against `~/scratch/ff-demo` (`just demo-reset`). Raw outputs went to
`tmp/spike-out/` (not committed); the relevant parts are quoted in the details below.

| # | Question | Result | Conclusion / design impact |
|---|---|---|---|
| 1 | `claude -p --output-format stream-json`: which event carries the session id, and how early? | Every event has `session_id`, including the very first one (a `system/hook_started` at 0.3 s, before `system/init`). `--session-id <uuid>` also lets the caller choose the id up front. `--verbose` is required with stream-json in `-p`. Without `</dev/null` the CLI waits 3 s for stdin and prints a warning. | **design.md §7 updated:** the factory generates the UUID, writes the `calls` row, *then* spawns with `--session-id`. It checks that the first event's id matches. stdin is always `/dev/null` (or a real input). |
| 2 | Structured output: is there a `--json-schema` flag (or equivalent) and how does it fail? | Yes: `--json-schema '<schema>'`. The model must call a `StructuredOutput` tool, and the CLI retries invalid calls itself. On success `result.structured_output` holds the object. If the model never produces a valid object, the result is still `subtype: success, is_error: false` with `structured_output: null` (silent). Invalid JSON or an invalid JSON Schema fails immediately (exit 1, error on stdout). | **design.md §7 updated:** pass the pydantic model's JSON schema via `--json-schema`. A missing `structured_output` counts as a schema failure. Still validate with pydantic, and keep the one "resume and fix" retry. |
| 3 | Does `--resume <id>` keep the session id or fork a new one? | Keeps it (same id in `init` and `result`; the model remembered the code word). `--fork-session` exists to get a new id. `--session-id <existing>` without `--resume` fails: `Session ID … is already in use.` | Resume keeps the id. The adapter still stores whatever id comes back (unchanged rule). |
| 4 | Does `claude -p "/compact" --resume <id>` work headless? What id comes back? Token usage after? | Works. Same session id. Events: `system/status compacting`, `system/compact_boundary` with `compact_metadata: {trigger: manual, pre_tokens: 29644, post_tokens: 9327, duration_ms: 8724}`, then a `result` with `num_turns: 0` and all-zero usage. The next resume still remembered the code word. | **design.md §7 updated:** compaction confirmed. Read the outcome from `compact_boundary.compact_metadata`, not from `result.usage`. The id does not change, but the adapter still stores what comes back. |
| 5 | Where is the context size / token usage in the output (for `compact=auto`)? | `result.usage` is **cumulative over all turns** of the call (a 5-turn call showed 152k `cache_read` for a 36k context). The real context size is the **last `assistant` message's** `usage`: `input_tokens + cache_read_input_tokens + cache_creation_input_tokens`. The window is in `result.modelUsage.<model>.contextWindow` (1 000 000 for Haiku). Cost: `result.total_cost_usd`. | **design.md §7 updated:** `auto` compares the last assistant usage with `contextWindow`. Do not use `result.usage` for this. |
| 6 | `--setting-sources`: can the user's `~/.claude` (CLAUDE.md, hooks, plugins, skills) be fully excluded? | **Not with that flag alone.** `--setting-sources project,local` drops user hooks, user plugins, user skills and user MCP, **but `~/.claude/CLAUDE.md` still loads** (CLAUDE.md loading follows the `project` source and brings user + project files together), and auto-memory stays on. `""` drops both CLAUDE.md files. `--safe-mode` drops CLAUDE.md, MCP and memory but still lists user plugins. A fresh `CLAUDE_CONFIG_DIR` loses the login. **What works:** `--setting-sources project,local --settings '{"claudeMdExcludes":["~/.claude/CLAUDE.md"],"autoMemoryEnabled":false}'`. Bundled skills and `@builtin` plugins always remain. `--bare` cannot be used (API key only, no OAuth). | **design.md §7 updated** with the exact flag set. The `project` source also loads the target repo's `.claude/settings.json`, `.claude/skills/` and `CLAUDE.md` (the demo's `visual-plan` skill showed up). **Decided (Razvan): accept this as project context** (design.md §7). The executor is the boundary, and under sbx the agent's `~/.claude` is set up per sandbox. |
| 7 | `--mcp-config` + `--strict-mcp-config`: only the listed servers load? | Yes. Without `--strict`, the user's servers (codegraph, idea) and ~45 claude.ai connectors load next to the listed one. With `--strict`, only `spikeecho` loads. `--strict` with `{"mcpServers":{}}` → no servers at all. | Mapping confirmed as designed. Always pass `--strict-mcp-config`, even when `servers = {}`. |
| 8 | Skills per call: does a plugin dir flag exist (`--plugin-dir`?) or is copying into `.claude/skills` the only way? | `--plugin-dir <path>` exists (repeatable). A folder that only has `skills/<name>/SKILL.md` (no `plugin.json`) works; the folder name becomes the plugin name (`bare:secret-word`). The model used the skill. Inside sbx it works with a dir copied in by `sbx cp`. `--disable-slash-commands` removes *all* skills (plugin, project and bundled). | **design.md §7 updated:** `skills.dirs` → one generated folder per call, copied outside the project, passed with `--plugin-dir`. Skill names are namespaced `<folder>:<skill>`. |
| 9 | `--allowedTools` / `--disallowedTools` with `Bash(cmd:*)` patterns in `-p` mode: are denials enforced and reported? | Enforced and reported in `result.permission_denials` (tool name + input), and as an `is_error` tool result to the model. `Bash(git log:*)` and `Bash(git log *)` both work. A compound `git log && touch x` is denied as a whole. A deny beats `bypassPermissions`. In `-p`, `default` and `dontAsk` both deny anything not allowed. **Surprise:** `ls pom.xml` ran even though it was not allowed, because Claude Code auto-approves commands it classes as read-only. | **design.md §7 updated:** the allow list is not a whitelist for read-only shell commands. Anything that must never run goes in `deny`; the hard boundary stays the executor. Always pass `--permission-mode` (sbx sets `bypassPermissions` as the default, see 10). Store `permission_denials` on the call row. |
| 10 | sbx: is the Claude login shared by all sandboxes, or one `/login` per sandbox? | Shared. `sbx secret ls` shows a **global** `anthropic` service secret (`oauth configured`). A brand-new sandbox ran `claude -p` straight away with no `/login`. The token inside the sandbox is a 26-char placeholder; the sbx proxy swaps in the real one, so an agent cannot read the real token. The sandbox's own `~/.claude/settings.json` sets `permissions.defaultMode: bypassPermissions`, adds hooks, and has its own CLAUDE.md; the spike-6 flags drop all of that (10b: `permissionMode: dontAsk`, no hooks, the `touch` was denied). | No per-sandbox login. `ensure_ready` checks that the global anthropic secret exists and gives the `sbx secret` command if not. The spike-6 flag set is required inside sbx too (its user CLAUDE.md is `/home/agent/.claude/CLAUDE.md`). |
| 11 | sbx: read-only mounts possible? | Yes for **extra** mounts (`sbx create … <project> <dir>:ro`): writes fail with `Read-only file system`. **The primary workspace cannot be `:ro`** (`error: primary workspace must be read/write`). What works: an empty rw scratch dir as the primary and the project as an extra `:ro` mount at the same path. Git log/diff and `claude -p` work there (11b). Host paths outside the mounts (`~/.ssh`, `~/Repos`) do not exist inside. | **design.md §8 updated:** `mount = "readonly"` is done as "scratch primary + project `:ro`". The docs also allow a single file to be `:ro` inside a rw workspace (not tested), which could protect `.git/hooks` / `.git/config`. Noted as a possible hardening. |
| 12 | sbx: `sbx exec` with a cwd, env vars, stdin; are exit codes passed through? Startup time of a stopped sandbox? | `-w <dir>` sets the cwd, `-e K=V` sets env, `-i` passes stdin. The exit code is passed through (`exit 42` → 42). sbx's own failures: **125** (no such sandbox), **127** (command not found). stdout and stderr stay separate. `sbx exec` on a **stopped sandbox starts it** (1.4 s); a warm exec takes 0.1 s; `sbx stop` takes 0.4 s; `sbx create` took 28 s (kit image already pulled). | `Executor.run` maps to `sbx exec -i -w <cwd> -e … <name> argv…`. Treat 125 as an executor error, not a command result. `ensure_ready` only has to create the sandbox when missing; there is no need to start it. |
| 13 | sbx: does it run on Linux / WSL? If not, the `docker` executor is needed for WSL. | **Not tested, from docs.** [Docker Sandboxes install docs](https://docs.docker.com/ai/sandboxes/install/): Linux is supported on Ubuntu 24.04+ (x86_64/arm64, derivatives not supported), local sandboxes need KVM and the user in the `kvm` group, and inside a VM they need nested virtualization. Windows 11 is supported natively (Windows Hypervisor Platform). **The page does not mention WSL at all.** | Plain Linux: sbx works (Ubuntu 24.04+ with KVM). WSL: unsupported or undocumented. Native Windows sbx would see Windows paths, which breaks "same absolute path". So keep the plan: the `docker` executor for WSL. Worth one test on a WSL2 machine (Ubuntu 24.04, nested virtualization, `/dev/kvm`) before building `docker`. |
| 14 | sbx: same absolute path inside the sandbox as on the host? | Yes. `sbx exec -w /Users/me/scratch/ff-demo` → `pwd` prints the same path, and so do extra mounts. `$HOME` inside is `/home/agent` (user `agent`), so host `~` paths do **not** map. | Confirmed: no path translation for mounted dirs. Per-call files must go to a sandbox path (e.g. `/home/agent/ff-call/…`), not to a host-`$HOME` path. |
| 15 | LangGraph `draw_ascii()` (grandalf) on a graph with a cycle: readable? | **No.** The edges have no arrowheads, and both back edges (`review → implement`, `human_check → implement`) are drawn as lines that make it look as if `implement` goes straight to `human_check`. `draw_mermaid()` text is correct and readable. | **design.md §6 updated:** `graph` prints Mermaid text plus a plain edge list (`review -> implement \| human_check`) built from `get_graph().edges`. No grandalf dependency. |
| 16 | LangGraph: resuming after `kill -9` mid-node with `SqliteSaver`: does the node rerun cleanly? | Yes. Killed during `implement` r2. The checkpoint showed `round=1, next=('implement',)`. `invoke(None, config)` from a new process reran `implement` r2 **from its start** and continued; `setup` and r1 did not rerun. **Surprise:** the first attempt killed the `uv run` wrapper, and its Python child **kept running** (it would have written stale checkpoints into the thread later). | Matches the design (deterministic nodes must be idempotent). **design.md §6/§7 updated:** children outlive a killed parent. The heartbeat records the real flow process pid, agent calls run in their own process group with the pid on the `calls` row, and `resume` kills a leftover agent process before it continues that session. |
| 17 | LangGraph `interrupt()` + `Command(resume=…)` from a separate process later: works with `SqliteSaver`? | Yes. Process B stopped at the gate (`__interrupt__` with message + artifacts). Process C sent `Command(resume={"decision":"reject",…})`, which looped back through `implement` r4 to the gate again. Process D sent `approve` → done (`next=()`). The gate node **reruns its code before `interrupt()`** on every resume. | Confirmed. **design.md §5 updated:** a gate node must have no side effects before `interrupt()`; rendering stays in its own node before the gate (as §10 already has). |

## Details

Scripts are in `spikes/`. Run them from anywhere; they `cd` into `$DEMO` (default
`~/scratch/ff-demo`) and write raw output to `tmp/spike-out/`.

### 1: session id
`spikes/01_stream_json_session_id.sh` runs
`claude -p "Reply with the single word: pong" --model haiku --output-format stream-json --verbose </dev/null`
```
  0.33s type=system subtype=hook_started session_id=c517cfd7-…
  0.55s type=system subtype=init session_id=c517cfd7-…
  1.27s type=result subtype=success session_id=c517cfd7-… result='Razvan, pong'
```
(The "Razvan," is the user CLAUDE.md leaking in, see 6.) Without `</dev/null`:
`Warning: no stdin data received in 3s, proceeding without it.`
On a plain-text call the CLI also printed a login warning on stderr
(`Warning: this sign-in can end at any time from now until 2026-11-12 …`), so the adapter must
capture stderr separately and never mix it into stdout parsing.

### 2: structured output
`spikes/02_json_schema.sh`, schema `{verdict: enum[approve,revise], count: integer}`:
```
== A: easy      result={"verdict":"approve","count":3}  structured={'verdict': 'approve', 'count': 3}  exit=0
== B: contradicts enum: 3 StructuredOutput calls rejected ("Output does not match required schema:
   /verdict: must be equal to one of the allowed values…"), then
   {'subtype': 'success', 'is_error': False, 'num_turns': 5, 'structured_output': None}  exit=0
== C: invalid JSON   Error: --json-schema is not valid JSON: JSON Parse error: …  exit=1
== D: not a schema   Error: --json-schema is not a valid JSON Schema: data/type must be equal to one of the allowed values…  exit=1
```

### 3–5: resume, compact, usage
`spikes/03_05_resume_compact_usage.sh`:
```
== new session with pre-assigned --session-id 6c28ee5d-…   result 'ok'      ctx~29594 / window=1000000
== resume it                                              result 'PELICAN' (same id)
== --session-id of an existing session                    Error: Session ID 6c28ee5d-… is already in use. exit=1
== headless /compact   system status compacting → compact_boundary {'trigger': 'manual', 'pre_tokens': 29644,
                       'post_tokens': 9327, 'duration_ms': 8724} → result turns=0 usage all 0 (same id)
== resume after compact   result 'Razvan, the code word is PELICAN.' (same id)
```
Cumulative vs per-turn usage on the 5-turn call from 2B:
```
result.usage  cache_read=152002 cache_create=21955 …   last assistant usage → ctx=36576
```

### 6: setting sources
`spikes/06_setting_sources.sh`. Probe: "were you told to address the user by a name? do you see a
library-loans CLAUDE.md?"

| variant | hooks | user plugins | MCP | user CLAUDE.md | project CLAUDE.md | memory |
|---|---|---|---|---|---|---|
| default | SessionStart | yes | codegraph, idea | yes | yes | on |
| `project,local` | none | no | none | **yes** | yes | on |
| `project` | – | – | – | **yes** | yes | – |
| `local` | – | – | – | no | no | – |
| `""` | none | no | none | no | no | on |
| `--safe-mode` | none | listed | none | no | no | off |
| `project,local` + `claudeMdExcludes` + `autoMemoryEnabled:false` | none | no | none | **no** | yes | **off** |
| `CLAUDE_CONFIG_DIR=<fresh>` | `Not logged in · Please run /login` |

Left in every variant: Claude Code's bundled skills (`code-review`, `simplify`, `loop`, …) and five
`@builtin` plugins (`cc-plugin-*`). With the `project` source on, the demo's own
`.claude/skills/visual-plan` loads.

### 7: strict MCP
`spikes/07_strict_mcp.sh` with a dependency-free stdio server (`spikes/mcp_echo_server.py`):
```
== --mcp-config only        mcp_servers: codegraph, idea, spikeecho, + ~45 'claude.ai …' connectors
== + --strict-mcp-config    mcp_servers: [('spikeecho', 'connected')]  answer: … ECHO:hello
== strict + empty config    mcp_servers: []
```

### 8: skills via --plugin-dir
`spikes/08_plugin_dir_skills.sh`:
```
== real plugin   skills: ['visual-plan', 'ffplug:secret-word']  answer: MARMALADE
== bare folder   skills: ['visual-plan', 'bare:secret-word']    answer: MARMALADE
== + --disable-slash-commands   skills: []   answer: I can't find a secret word…
```

### 9: tool permissions
`spikes/09_tool_permissions.sh`. The prompt asks for `git log -1 --oneline`, `touch spike9-a.txt`, `ls pom.xml`:
```
== dontAsk, allow Bash(git log:*)   git log ok | touch ERR "denied because … don't ask mode" | ls ok
                                    permission_denials: [('Bash', 'touch spike9-a.txt')]
== default, same                    touch ERR "needs approval" → same denial entry
== dontAsk, allow Bash(git log *)   same as colon syntax
== bypassPermissions + deny Bash(touch:*)   touch ERR "Permission to use Bash with command touch … has been denied."
== compound "git log -1 --oneline && touch spike9-b.txt"   denied as a whole
files created: none
```

### 10–14: sbx
`spikes/10_14_sbx.sh` (sandbox `ff-spike`, project rw + an extra dir `:ro`):
```
== create                      ✓ Created sandbox ff-spike  [28.4s]
== 14  pwd → /Users/me/scratch/ff-demo   HOME=/home/agent   user=agent
== 11  write to :ro mount → "Read-only file system" rc=2; write to project rc=0; ~/.ssh, ~/Repos: No such file or directory
== 12  cwd=/Users/me/scratch/ff-demo/src FOO=bar | got: hello-stdin | exit 42 → 42 | missing cmd → 127 | missing sandbox → 125
== 10  claude -p … → pong [5.2s] (no /login); ~/.claude/.credentials.json token length 26 (placeholder)
== 12  sbx stop [0.4s]; exec on stopped → "started" [1.4s]; warm exec [0.1s]
```
`spikes/10b_sbx_claude_isolation.sh` (spike-6 flags + `--plugin-dir` copied in with `sbx cp`):
```
permissionMode: dontAsk hooks: none skills: ['ffplug:secret-word']
denials: ['touch sbx-spike.txt']   answer: The secret word is **MARMALADE** …   no file created
```
`spikes/11b_sbx_readonly_workspace.sh`:
```
== A  error: primary workspace must be read/write (remove ':ro' or ':readonly')
== B  scratch primary + project:ro → touch: Read-only file system; git log/diff ok; claude -p → pong
```

### 13: sbx on Linux / WSL (not tested, from docs)
Source: https://docs.docker.com/ai/sandboxes/install/ (fetched 2026-11-09). It quotes "Ubuntu 24.04
or later", "Docker does not test or support Docker Sandboxes on Ubuntu derivatives", "The local
sandbox runtime requires KVM to start", "Add your user to the `kvm` group", "To run local sandboxes
inside a virtual machine … the environment must support nested virtualization". Windows: "Windows
11 … Windows Hypervisor Platform for local sandboxes". No mention of WSL.

### 15–17: LangGraph
`spikes/run_lg.sh` runs the scripts with pinned versions through `uv run --no-project`.
`spikes/lg_common.py` is a setup → implement ⇄ review → human_check flow.

`./run_lg.sh 15_draw_ascii.py`: the ASCII shows `implement` with two dotted lines to `review` and
straight down to `human_check`. No arrowheads, and the back edges cannot be told apart. The Mermaid
text lists every edge correctly (`review -.-> implement;`, `human_check -.-> implement;` …).

`./16_17_sqlite_resume.sh` (log lines are `pid event`):
```
32643 implement start r2          ← kill -9 here ("python process gone")
state: values={'round': 1, 'verdict': 'revise'} next=('implement',)
33167 implement start r2          ← resume in a new process: node reruns from its start
… 33167 human_check before interrupt → invoke returned interrupt=[{'message': 'Review ready', …}]
33396 human_check before interrupt   ← respond reject (new process): pre-interrupt code runs again
33396 human_check resumed with {'decision': 'reject', 'note': 'more tests'} → implement r4 → gate
33550 human_check resumed with {'decision': 'approve'} → next=()
```
First attempt (bug in the spike): `kill -9` hit the `uv run` wrapper pid. `ps` afterwards still
showed the Python child running `lg_driver.py … start`, and it was killed by hand.

### 18–21: sbx for milestone 5 (2026-11-12, sandbox `ff-spike`, by hand)
```
== image   Debian 13 (DHI) arm64, user agent (sudo without password), claude 2.1.322;
           git python3 curl, no java, no mvn; boot runs `apt-get update` (~20 s apt lock)
== 18 JDK  apt-get install openjdk-25-jdk-headless maven: 3:45; mvn test then fails
           "trustAnchors parameter must be non-empty" until `update-ca-certificates -f`
== 19 kill sbx exec … sh -c 'sleep 300 & sleep 301', killpg(host sbx exec) with TERM or KILL
           → both sleeps still run inside the sandbox
== 20 tmpl `sbx template save <sbx> <tag>`: 22 s, but only with the sandbox stopped (running:
           it asks a question, fails without a terminal); `sbx create -t <tag>`: 10 s
           (bare kit: 2:39 incl. pull); ~/.m2 and the CA store kept; downloads still work
== 21 stdin 152 KB prompt via `sbx exec -i` + file as stdin → PONG; `/compact` via stdin works
           (compact_boundary pre 74531 → post 3725); events stream line by line
== mounts  `sbx ls --json`: mounts/workspaces; read-only extra mount shows as `<p>:<p>:ro`;
           without `--skills off` sbx adds `<sbx support>/agent-skills:/home/agent/.claude/skills:ro`
```

### 22: protect `.git/hooks` and `.git/config` (2026-11-16, host, sbx)
```
== 22 sbx create … claude <ws> <ws>/.git/hooks:ro <ws>/.git/config:ro works (a single file can be
           mounted :ro); `sbx ls --json` lists "<ws>:<ws>" then "<p>:<p>:ro", in the order given
           in the sandbox: writing a hook, `git config core.fsmonitor …`, appending to .git/config,
           moving .git/hooks all fail (read-only / busy); as root too, even after root unmounted
           the mount inside the VM: the host's files did not change
           git add, git commit, git worktree add still work
```

### 23: which node, round and branch wrote which state (2026-11-17, LangGraph 1.2.20, host)
Question for milestone 6.1: can a run's checkpoint history say exactly what each node execution
wrote to the state, including parallel branches and loops, so `show` and the TUI can show it?

`spikes/23_checkpoint_history.sh` runs the release-notes example (`docs/examples/flows`, Haiku,
local executor) through one revise loop (`respond` revise, then approve), then
`spikes/23_checkpoint_history.py` prints `graph.get_state_history()` oldest first, the
`writes` table, a `Send` fan-out graph (milestone 7's shape) and the task ids of a toy graph
whose node fails once and is resumed, with a gate. Output in `tmp/spike-out/23*.log`.
```
step   1 next=('authors', 'draft')                       ← the two parallel branches
      task authors  id=68b61d54 path=('__pregel_pull', 'authors')  result={'authors': ['Ann']}
      task draft    id=51ac7674 path=('__pregel_pull', 'draft')    result={'round': 1, 'notes': …}
step   3 task check id=b87c1f35 interrupts=1 result={'decision': 'revise', 'note': 'Shorter.'}
step   4 task draft id=efd14cfb                          result={'round': 2, 'notes': …}
metadata keys: ['parents', 'source', 'step']             ← no 'writes' in 1.2.20
Send x3: task implement_repo id=8d819221 path=('__pregel_push', 0, False) result={'done': ['console ok']}
         task implement_repo id=d5c4f1f6 path=('__pregel_push', 1, False) result={'done': ['agents ok']}
stream_mode="tasks":  work bf9bfb77 start / error, (resume) work bf9bfb77 start / end
                      gate 8c1538f5 start / interrupt, (answer) gate 8c1538f5 start / end
history:              work bf9bfb77 error=True result={'n': 2}   ← stale error, real result
inside the node:      get_config()["metadata"]["langgraph_checkpoint_ns"] = "work:2f7b80d9-…",
                      the same id as that task's stream events (a second run, so other ids)
SqliteSaver.list(): pending_writes (task_id, channel, value) per checkpoint, no flow import:
                      1 68b61d54 authors ['Ann'] · 1 51ac7674 round 1 · 1 51ac7674 notes {…}
```
Conclusions:
- **Node and branch: yes, exactly.** Each checkpoint lists the tasks that ran from it, each with
  its own id, node name and `result` (what that node returned). Parallel branches are separate
  tasks of one step, each with only its own writes. `Send` copies of one node are separate tasks
  too (path `('__pregel_push', i, …)`), but the `Send` argument (which repo) is not in the
  history; it is in the `input` of the task's `stream_mode="tasks"` start event, which the
  engine already sees.
- **Round: not in LangGraph.** LangGraph has steps, not rounds; a node's round is its Nth
  execution (the Nth task with that name). The flow's own `round` key is a flow concept.
- **The task id joins it all.** The id in the engine's `stream_mode="tasks"` events is the
  history's task id. A failed (or killed) attempt and its resumed rerun share the id, and so do
  a gate's waiting step and the rerun that answers it: every `steps` row of one node execution
  has the same task id. A task that failed before its rerun keeps `error=True` in the history
  next to its real result, so the `steps` table, not the history, says how an attempt ended.
- **No flow import needed.** `SqliteSaver.list()` gives each checkpoint's `pending_writes`
  `(task_id, channel, value)`; dropping the `branch:*` and `__*` channels leaves exactly the
  state keys a task wrote. So `show` can read what a node wrote even when the flow no longer
  loads.
- **Design impact (6.1):** store the task id on each `steps` row (and on `calls` and command
  rows, read inside a node from `get_config()`); a step's "state written" is the pending writes
  with its task id; a node's rounds are its distinct task ids in order.

### 24: Acme's Maven builds in a sandbox, host cache read-only (2026-11-27, sbx v0.51.0, floop-java)
Question for milestone 7: floop runs on a Mac that cannot reach Acme's private Maven
registry. The parent pom and `acme-lib` releases are built from their tags into `~/.m2`. Can a
sandbox use those without a copy in a template and without writing to them?

`spikes/24_acme_maven_sandbox.sh` clones both repos into `~/scratch/floop-spike-acme`
(the original checkouts untouched), creates a `floop-java` sandbox on that folder with
`~/.m2/repository` as an extra `:ro` mount, and builds both with
`-Dmaven.repo.local.tail=$HOME/.m2/repository`. Output in `tmp/spike-out/24.log` (30 000 lines,
mostly Spring test logs even with `-q`).
```
mounts: ['/Users/me/scratch/floop-spike-acme:…', '/Users/me/.m2/repository:/Users/me/.m2/repository:ro']
Apache Maven 3.10.1
touch: cannot touch '/Users/me/.m2/repository/com/acme/spike': Read-only file system
acme-lib: mvn -B -q install           real 0m29.590s   → 0.3.65-SNAPSHOT in /home/agent/.m2
acme-bff: mvn -B -q verify -Dacme-lib.version=0.3.65-SNAPSHOT   real 0m17.209s
acme-bff git status --short: (empty)
host com/acme/…/acme-lib: 0.3.64 0.3.65-SNAPSHOT (unchanged)
```
Conclusions:
- **The tail repository works read-only.** Maven read the parent pom and the
  other `com/acme` artifacts from the mount, downloaded the rest from Maven Central through the
  sbx proxy into the sandbox's own `~/.m2`, and never tried to write to the tail.
- **`acme-bff` builds on the `acme-lib` worktree's SNAPSHOT** with a command-line override; the pom
  stays as it is, so the PR can keep the next-release number.
- **A path under `$HOME` is accepted as an extra sbx mount**, reported by `sbx ls --json` as
  `<path>:<path>:ro`, the shape `expected_mounts` already uses for the protected `.git` paths.
  FF-17 as planned: `mounts_readonly` in a `[project]` table, `MAVEN_ARGS` in its `env`.
- **Not needed:** the private registry, Node. The frontend build is optional and its npm
  registry is the private one, so it cannot build here; flow v1 does not need it.
- **Test output is long** (30 000 lines with `-q`): the verify artifact and the reviewer's
  truncation (first quarter and the end) handle it; check that Maven's summary survives.


### 25: parent folder context in a per-repo sandbox

Question: an agent works in one repo of a parent folder (Acme), in its own sandbox. Does it
still get the parent's `CLAUDE.md` and `.claude/skills` when only those are mounted read-only at
the same path? And can an empty file be mounted over a secret file (`.env`)?
Script: `spikes/25_parent_context_in_repo_sandbox.sh` (child repo with a worktree under
`.worktrees/`, `claude -p --model haiku --setting-sources project,local` from the worktree).

```
mounts: [child-repo:child-repo, parent/CLAUDE.md:…:ro, parent/.claude:…:ro, empty:parent/secret-dir/.env:ro]
parent seen from the sandbox: .claude, CLAUDE.md, child-repo, secret-dir (only what is mounted)
cat parent/secret-dir/.env | wc -c → 0
touch parent/.claude/x → Read-only file system
claude from the worktree: PELICAN-42 (parent CLAUDE.md), skills: built-ins only
same, with --add-dir <parent>: parent-marker
```
Conclusions:
- **The parent's `CLAUDE.md` loads** through Claude Code's walk up from the working folder; the
  read-only file mount is enough.
- **The parent's `.claude/skills` do not load** from a folder above the git root, on the host
  too (not a sandbox limit). **`--add-dir <parent>` loads them**, and the sandbox still only
  shows what is mounted.
- **`sbx create` accepts `SRC:DST:ro` with a different destination**: an empty file mounted over
  a `.env` hides it (reads as empty, cannot be written).

### 26: flows inside flows (LangGraph subgraphs invoked in nodes)

Question: can floop run a child flow's graph inside a parent node, twice in parallel and in a
`Send` fan-out, each stopping at a gate, and answer the gates one at a time? Which names, task
ids and checkpoints does it leave? Script: `spikes/26_subflows.py` (langgraph 1.2.20, SqliteSaver,
no LLM; the child is compiled without a checkpointer and `invoke`d inside the parent node).

```
two uses in parallel (commons, admin), each child: work → ask (interrupt) → after
  stream(subgraphs=True, stream_mode="tasks"): child tasks come with ns=('commons:<task id>',)
  child node checkpoint_ns: 'commons:<task id>|work:<task id>'
  get_state(subgraphs=True): 2 interrupts (ids e767821e…, 232ac67b…), each task's child state
  resume Command(resume={<commons id>: "yes-1"}): commons finishes; admin's ask reruns and
    interrupts again; child `work` never reruns (count stays 1)
  resume the other by id: admin finishes; results from both
  checkpoints: '' plus one namespace per use ('commons:<task id>', 'admin:<task id>')
Send fan-out (two items into node `repo`): the same, namespaces 'repo:<task id>' per item
```
Conclusions:
- **A child graph inside a node works with the parent's checkpointer**: its finished nodes are
  not rerun when the run resumes; only the node it stopped in reruns (gates already have no side
  effects before `interrupt()`).
- **Several open gates are normal**: one interrupt per waiting use, answered by interrupt id with
  `Command(resume={id: value})`; the others stay open. The engine's "first interrupt" assumption
  must go.
- **The use is not in the names for a fan-out**: every item's namespace starts with the node
  name (`repo:`), so readable use names must be recorded by floop (task id → use).
- Each use keeps its own checkpoint namespace, so its latest state (for a `delete` hook) can be
  read from the saver with that `checkpoint_ns`.

### 27: `.git/commondir`, moving `.git`, `sudo` and the kill tag (2026-11-30, sbx v0.53.0, git 2.54)

Questions from the 2026-11-30 review (S2, S7, S13): can an agent redirect the host's git through
`.git/commondir`, and what stops it? Does `sudo` keep the kill tag? Does `sbx exec` take `--`?
Scratch repos and throwaway `floop-spike-*` sandboxes from the stock image, by hand (scripts not
kept); all removed afterwards.
```
host, git 2.54:
  .git/commondir empty         → every git command: "fatal: failed to read …/.git/commondir"
  .git/commondir = "."         → works (points at itself)
  .git/commondir = <dir>, <dir>/config has [alias] st = !echo …   → `git st` ran the alias
sbx create … <ws> <empty-file>:<ws>/.git/commondir:ro   (commondir missing on the host)
  → created; sbx made an empty <ws>/.git/commondir on the host (mode 700); git fails in sandbox
  in the sandbox: write and `sudo` write → Read-only file system; rm → busy
  mv .git .git2 (as agent) → succeeded: the host's .git was renamed, protected mounts and all
sbx create … <ws> <ws>/.git <ws>/.git/hooks:ro <ws>/.git/config:ro
  sbx ls --json: "<ws>/.git:<ws>/.git" (rw) before the :ro entries
  git commit, git worktree add → ok
  mv .git .git2 → "Device or resource busy", as agent and as root
  root: umount2() of hooks, config and .git (python ctypes; no umount binary) → 0, then
    rename .git → "Read-only file system"; writing hooks/pre-commit or config → Read-only;
    writing .git/commondir → works
  .git/commondir written in the sandbox (rw .git mount) → appears on the host
sudo, stock image:
  env | grep TAG → FF_TAG=abc FLOOP_TAG=def;  sudo env | grep TAG → (nothing);  sudo -E → both
  sudoers: Defaults env_reset; agent ALL=(ALL) NOPASSWD:ALL; env_keep = proxy and CA variables
idle sandbox, ps -eo pid,ppid,user,args:
  1 agent  sh -c trap 'kill -TERM -1; wait' TERM; sleep infinity & wait
  2 agent  sleep infinity          47 agent clipboard-bridge
  228 root dockerd                 241 root containerd
/home/agent/.local/bin/claude → /home/agent/.local/share/claude/versions/2.1.332, owner agent,
  writable by agent (test -w)
sbx exec <name> -- sh -c 'echo ok $0' → "ok sh";  sbx exec <name> sh -c '…' x -u root → the
  command got "-u root" (flags after the name are not parsed)
```
Conclusions:
- **`commondir` redirects the host's git** to an agent-written config and hooks folder.
- **A read-only mask over a missing `commondir` does not work**: sbx creates an empty file on
  the host for the mount, and an empty `commondir` breaks every git command, on the host too.
- **An agent could move `.git` away** in a read-write sandbox: a mount *inside* `.git` does not
  pin `.git` itself. Mounting `<ws>/.git` again (read-write) at its own path pins it: a mount
  point cannot be renamed, and after root unmounts it the folder is read-only for renaming.
  **design.md §8 updated:** `pinned_git_dir`, and `ensure_ready` refuses a workspace with a
  `.git/commondir` (`check_no_commondir`) on every call.
- **`sudo` drops the tag**, so `sudo nohup …&` escapes the kill. Killing everything that is not
  sbx's own (pid 1 and its `sleep`, `clipboard-bridge`, `dockerd`, `containerd`) between calls
  was not done: pid 1 runs as `agent`, names are not proof (an agent can name a process
  `dockerd`), parallel calls share a sandbox, and the agent can replace `claude` itself anyway.
  **design.md §7/§8 updated:** a reused sandbox is one trust domain; documented as a limit.
- **`sbx exec` accepts `--`** and does not parse flags after the sandbox name anyway. floop adds
  `--` for clarity.
