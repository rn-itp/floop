# flow-factory: design

The source of truth for the design decisions. Each decision lists the reasoning behind it. Change
this file when a decision changes; do not leave stale decisions in place.

## 1. Purpose and scope

- A **personal, fully local tool** that runs "flows": chains of agent calls (a local coding agent
  CLI with a role, such as implementer or reviewer), deterministic steps, review loops and human
  approval gates.
- Runs on **macOS and Linux/WSL**.
- Start with the simplest thing that works, then extend. After milestone 5 flow-factory is used to
  build itself (see `milestones.md`).
- Background: two earlier attempts. itsaplan was too heavy for local use. Archon was not durable
  (a killed run is never recovered) and runs Claude with all permissions on the whole machine.
  Those two failures drive most of the decisions below.

## 2. The two ground rules

1. **The factory is generic; flows own everything flow-specific.** The factory runs flows. It does
   not know about "approve", "reject", review pages, branch names, Jira keys or plans. Anything
   flow-specific goes in through **flow arguments, gate answer schemas and artifacts**. When a
   feature seems to need a factory command, first look for a generic mechanism.
2. **Security settings live in `~/.flow-factory/`, never in a repo.** Agents can edit repos
   (including this one, when dogfooding), so nothing an agent can write may lower isolation.

## 3. Engine: LangGraph

- A flow is a Python module that builds a LangGraph `StateGraph`, using helpers from flow-factory.
- From LangGraph we use: a checkpoint after every node (also inside loops, since a loop is a graph
  cycle), `interrupt()` for human gates, resume via the same `thread_id`, SQLite storage
  (`langgraph-checkpoint-sqlite`), graph validation at compile time, and Mermaid output.
- Rejected: our own replay engine (a mini-Temporal, too much work and subtle) and a YAML flow
  language (an interpreter that grows forever, Archon-style).
- LangGraph and its SQLite checkpointer are **pinned to exact versions** (the ecosystem changes a
  lot). The flow-factory helpers are the seam where we would swap LangGraph out if needed.

## 4. Flows

### Location and discovery

- Flows live in directories listed in `~/.flow-factory/config.toml` (`flow_paths = [...]`), one
  folder per flow. This repo's `flows/` is the first entry.
- Layout of a flow folder:

  ```
  flows/implement_review/
    flow.py              # build(ctx) -> StateGraph; class Args(BaseModel)
    agents/implementer.toml
    agents/reviewer.toml
    prompts/implementer.md
    prompts/reviewer.md
    render.py            # flow state → review.md
    test_*.py
  ```

- `Args` is a pydantic model. The factory generates the `run <flow>` CLI options and `--help` from
  it, and validates input, without knowing what the arguments mean.

### Frozen source

- At run start the factory stores a hash of the flow folder. On `resume`, if the hash differs, it
  warns and requires `--force` (no silent drift; but we can still fix a flow while a run is paused).

### State and artifacts

- **Small, structured data stays in the LangGraph state**: round counter, verdicts, the findings
  ledger, gate answers, session ids. Routing functions only read state, never files.
- **Big data becomes files**, referenced from the state by path: diffs, test output, transcripts,
  rendered pages.
- Artifacts are **write-once and versioned per round** (`ledger-r2.json`, `test-r2.txt`). A step
  never overwrites; it writes a new file. Reason: replaying or resuming an older checkpoint must see
  the content as it was.
- Artifact paths are stored **relative to the run folder** (so moving `~/.flow-factory` or a
  different username on WSL does not break them).
- Artifacts live on the host, outside the project mount, so agents cannot edit their own findings
  ledger or the review page.

## 5. Human gates

- A gate is a LangGraph `interrupt()` that carries: a message, a dict of artifact paths, and a
  **pydantic schema for the answer**.

  ```python
  answer = gate(
      message="Review ready. Open disputes: 2.",
      artifacts={"review": "artifacts/review-r3.md"},
      schema=HumanCheck,   # decision: Literal["approve","reject","abort"]; note: str = ""
  )
  ```

- The factory answers gates generically: `flow-factory respond <run>` prints the message and
  artifact paths and asks for each schema field; `--set field=value` does it non-interactively.
  The answer is validated against the schema and becomes a normal value in the flow.
- What an answer means ("reject" → back into the loop) is decided by the flow.
- A waiting gate holds no process: you can answer after a reboot.
- v1 answers are short values (a note string). Answering from a file is in `improvements.md`.

## 6. CLI

No background service in v1. Each command runs in the foreground and exits.

| Command | What |
|---|---|
| `flow-factory run <flow> [flow args…]` | starts a run, streams one log line per step, exits at a gate or the end |
| `flow-factory status` | all runs: running / waiting / done / failed / dead |
| `flow-factory show <run>` | the steps the run went through (node, round, times, status, session id, cost), current gate message, registered artifact paths. Opens nothing |
| `flow-factory show <run> --call N` | the trace of one agent call (from its stream-json file) |
| `flow-factory respond <run> [--set k=v…]` | answers the waiting gate, then continues the run in this terminal |
| `flow-factory resume <run> [--force]` | continues after a crash/kill/Ctrl-C from the last checkpoint |
| `flow-factory graph <flow> [--open]` | ASCII (if readable with cycles, see spikes) + Mermaid text; `--open` writes a self-contained HTML page with **vendored** mermaid.js and opens it (`open` / `xdg-open` / `wslview`) |

- **Never** use LangGraph's `draw_mermaid_png()` default: it sends the graph to the mermaid.ink web
  service. Everything stays local.
- Crash detection: a running process writes its pid and a heartbeat to SQLite. `status` marks a
  run **dead** if the pid is gone or the heartbeat is stale. Nothing is deleted automatically.

## 7. Agents

### Interface

```python
result = agent.run(
    role="reviewer",            # the profile flows/<flow>/agents/reviewer.toml
    inputs={...},               # rendered into the role prompt
    cwd=worktree,
    session=Session.new() | Session.resume(id),
    output_schema=ReviewVerdict | None,  # optional pydantic model
    compact="never" | "always" | "auto", # per call, chosen by the flow
)
# → AgentResult(output, session_id, transcript_path, cost_usd, duration)
```

- `output_schema` is optional. When given, the output is validated; on failure the adapter resumes
  the same session once with "your output did not match the schema: <error>". A second failure
  fails the step. When not given, the agent returns free text.
- **Every call names its session** (new, or resume a given id). No implicit session sharing
  (Archon resumed the reviewer's session for the implementer by default).
- The adapter always stores the session id the CLI returns; it never assumes it is unchanged after
  a resume or a compaction.

### Adapters

- One adapter per agent CLI, calling the CLI as a subprocess (not the SDKs): every tool has a CLI,
  it uses the subscription login, and a sandbox is then just a command prefix.
- **v1: Claude Code only** (`claude -p --output-format stream-json …`, subscription login).
  Codex and opencode come later behind the same interface.
- Which adapter and model a role uses is set in its profile.

### Agent profiles (per role)

```toml
# flows/implement_review/agents/reviewer.toml
prompt    = "prompts/reviewer.md"
model     = "sonnet"
isolation = "workspace-readonly"   # a name; ~/.flow-factory maps it to an executor

[tools]                            # generic core, every adapter must map these
allow = ["Read", "Grep", "Glob", "Bash(git diff:*)"]
deny  = ["Edit", "Write", "WebFetch"]

[mcp]                              # only these servers; nothing inherited from the account
servers = {}

[skills]
dirs = []                          # only these skills load

[claude]                           # adapter-specific escape hatch, ignored by other adapters
permission_mode = "dontAsk"
settings = ""                      # e.g. a settings file with a PreToolUse hook
extra_args = []
```

- Claude mapping: `tools` → `--allowedTools` / `--disallowedTools`; `mcp` → generated
  `--mcp-config` + `--strict-mcp-config`; `claude.settings` → `--settings`; the user's global
  `~/.claude` is not loaded (`--setting-sources`, see spikes); skills: see spikes.
- **An adapter that cannot honour a profile setting refuses to run** instead of silently ignoring
  it.
- Generated per-call files (MCP JSON, settings, skills) are copied to a fresh location **outside
  the project folder** before every call (`sbx cp` for sbx), so an agent cannot edit the config its
  next call reads.

### Compaction

- Per agent call, chosen by the flow (useless for a reviewer, which is always fresh).
- `auto`: compact at the end of the node, while the prompt cache is still warm, when the session's
  context is over a threshold or the next step is a human gate. The compacted session id goes into
  the checkpoint.
- Claude: `claude -p "/compact" --resume <id>` (to be confirmed in the spikes).

### In-flight calls (crash in the middle of an agent call)

- The adapter reads `stream-json`; the first event has the session id. The factory writes
  `{run, node, round, session_id, started_at}` to a `calls` table immediately, outside LangGraph
  state.
- On resume, the agent helper sees an unfinished call for that node and round and **continues that
  session** with "you were interrupted, check `git status` and finish the task".
- The worktree is never reset automatically. Leftover edits are kept and the agent is told.
- Deterministic nodes are safe to rerun (a commit step first checks whether its commit exists).
- The raw stream-json of each call is written to `runs/<run>/calls/NNN-<node>-r<round>.jsonl`. The
  DB keeps one small row per call. This gives the per-agent trace view.

## 8. Executors and isolation

### Two layers

- **Executor / sandbox (hard boundary):** which host folders exist, the network policy, its own
  `$HOME` and `~/.claude`. Survives a misbehaving agent. Everything security-related goes here.
- **Agent profile (soft boundary, enforced by the agent CLI):** tools, MCP, skills, hooks. Role
  discipline, not security.

### Executor interface

```python
class Executor(Protocol):
    def ensure_ready(self) -> None: ...
    def run(self, argv, cwd, env=None, stdin=None, timeout=None) -> Completed: ...
```

- `local`: plain subprocess. No isolation. For debugging the factory.
- `sbx`: `sbx exec <name> …`. Docker Sandboxes microVM; mounts the project; network policy.
- `docker` (later; required for WSL if sbx does not run there): `docker exec …`.
- **Executors mount the project at the same absolute path**, so no path translation exists anywhere.
- **Everything that executes project code goes through the executor**: agent calls, tests, and git
  commands (an agent can write `.git/hooks/*` or `core.fsmonitor`; host git would run them). When
  the host must run git itself, it uses `git -c core.hooksPath=/dev/null -c core.fsmonitor=false`.
- Claude Code's own sandbox (Seatbelt on macOS, bubblewrap on Linux) is an **adapter option**, not
  an executor; it can combine with any executor.

### Isolation profiles

- A role's profile names an isolation profile (`isolation = "workspace-readonly"`).
  `~/.flow-factory/config.toml` maps the name to a concrete executor per machine:

  ```toml
  [isolation.workspace-readwrite]
  executor = "sbx"        # on WSL: "docker"
  network  = "balanced"

  [isolation.workspace-readonly]
  executor = "sbx"
  mount    = "readonly"   # if sbx supports it, see spikes
  network  = "none"

  min_executor = "sbx"    # refuse anything that resolves to "local"
  ```

- One sandbox per **(project, isolation profile)**, created when first needed and reused.
  Not per call (too slow).
- Unknown isolation name, or an executor below `min_executor` → the run refuses to start.

## 9. Configuration

- Everything in `~/.flow-factory/` (`config.toml`, `factory.db`, `runs/`). Nothing security-related
  in a project or a flow.
- Paths via `pathlib` / `Path.home()` only. Nothing macOS-only on the host side.
- On WSL, warn when a project is under `/mnt/c/…` (slow git, odd permissions).

### Storage layout

```
~/.flow-factory/
  config.toml
  factory.db                     # runs, calls (1 row per agent call), LangGraph checkpoints
  runs/<run-id>/
    calls/003-implement-r2.jsonl # raw stream-json of one agent call
    artifacts/…                  # flow-registered, write-once files
```

## 10. The first flow: `implement-review`

Input: a `plan.mdx` (made by the visual-plan skill outside the factory, from a Jira ticket plus
your input) and a Jira key. The flow never calls Jira. The flow decides the branch name and
worktree location (`<project>/.worktrees/<run>`, inside the mount).

```
setup (deterministic): branch + worktree, copy plan into run dir, empty findings ledger
└─▶ implement (agent)     round 1: new session; later: RESUME its own session (compact=auto)
                          gets: plan, open findings, human note
    verify (deterministic) run --test-cmd in the worktree (via executor), capture output
    commit (deterministic) one commit per round "<KEY>: round N" (via executor)
    review (agent)        ALWAYS a new session; gets plan, diff vs base, test output, ledger
    update ledger (deterministic)
    route: approve OR round limit reached → render review.md → human check (gate)
           else → implement
human check: approve → done | reject + note → implement | abort → stop
```

- Max 3 rounds. After a human reject the round counter continues but the limit resets (3 more
  rounds).
- Running out of rounds and open disputes do **not** add a separate escalation path: it is the
  normal human check, with that state shown prominently in the review page.

### Structured output

- Implementer: `summary`, `assumptions[]`, `responses[]` (per finding id: fixed, or rejected with
  arguments), `blocked: null | "question for the human"`. Blocked → straight to the human check.
- Reviewer: `verdict: approve | revise`, `findings[]` (new ones; each blocking or non-blocking),
  `ledger_updates[]` (per rejected finding: accept the rejection, or mark disputed; reopen a
  "fixed" finding only if it was not actually fixed), `assumptions[]`.

### Findings ledger (in flow state)

- Each finding has an id, the round it was raised, severity, text, and a status:
  `open → fixed | rejected → accepted | disputed`.
- A disputed finding is frozen: the reviewer never raises it again; the human sees it.
- The reviewer gets the full ledger each round and must not re-raise known findings (unless a
  fix was not actually done); it focuses on new problems.

### Review page

- The flow state (JSON) is the source of truth. A deterministic **render step** turns it into
  `review-rN.md`: outcome (approved / round limit reached / blocked), diff stat, test result,
  assumptions per agent and round, the ledger with open disputes first.
- HTML comes later by changing only the render step (Jinja template). No MDX (it would need a JS
  toolchain).

## 11. Testing

Your global rules apply: TDD, unit + integration + e2e, **no mocks or test doubles**.

- **Unit (`-m unit`)**: pure logic, no LLM. Ledger merge rules, route functions (approve, round
  limit, reject resets the limit, blocked), gate answer validation, profile → CLI flag mapping,
  executor command building, the render step.
- **Integration (`-m integration`)**: real LangGraph + real SQLite + real git in a temp repo + real
  `claude -p` on **Haiku** with small, tightly worded prompts. Checkpointing, interrupt/resume,
  kill-and-resume, session resume. Keep them as cheap as possible.
- **E2E (`-m e2e`)**: `flow-factory run implement-review` against a tiny scratch repo in sbx on
  Haiku, to the gate, then `respond`.
- Scenarios like "revise twice, then approve" are covered by unit tests on the route functions and
  the ledger, not by a scripted fake agent.

## 12. Tech stack

Python 3.12+ (`uv python pin`), `uv` with a committed lockfile, LangGraph +
`langgraph-checkpoint-sqlite` pinned exactly, `typer`, `pydantic` v2, `tomllib`, `pytest` with
markers, `ruff`, `just`.
