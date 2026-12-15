# floop: design

The source of truth for the design decisions. Each decision lists the reasoning behind it. Change
this file when a decision changes; do not leave stale decisions in place.

## 1. Purpose and scope

- A **personal, fully local tool** that runs "flows": chains of agent calls (a local coding agent
  CLI with a role, such as implementer or reviewer), deterministic steps, review loops and human
  approval gates.
- Runs on **macOS and Linux/WSL**.
- Start with the simplest thing that works, then extend. floop is used to build itself.
- Background: two earlier attempts. itsaplan was too heavy for local use. Archon was not durable
  (a killed run is never recovered) and runs Claude with all permissions on the whole machine.
  Those two failures drive most of the decisions below.

## 2. The two ground rules

1. **The factory is generic; flows own everything flow-specific.** The factory runs flows. It does
   not know about "approve", "reject", review pages, branch names, Jira keys or plans. Anything
   flow-specific goes in through **flow arguments, gate answer schemas and artifacts**. When a
   feature seems to need a factory command, first look for a generic mechanism.
2. **Security settings live in `~/.floop/`, never in a repo.** Agents can edit repos
   (including this one, when dogfooding), so nothing an agent can write may lower isolation.

## 3. Engine: LangGraph

- A flow is a Python module that builds a LangGraph `StateGraph`, using helpers from floop.
- From LangGraph we use: a checkpoint after every node (also inside loops, since a loop is a graph
  cycle), `interrupt()` for human gates, resume via the same `thread_id`, SQLite storage
  (`langgraph-checkpoint-sqlite`), graph validation at compile time, and Mermaid output.
- Rejected: our own replay engine (a mini-Temporal, too much work and subtle) and a YAML flow
  language (an interpreter that grows forever, Archon-style).
- LangGraph and its SQLite checkpointer are **pinned to exact versions** (the ecosystem changes a
  lot). The floop helpers are the seam where we would swap LangGraph out if needed.

## 4. Flows

### Location and discovery

- floop finds flows by **location**, as Claude Code finds skills. There is no list of flow
  folders in the config (`config.toml` with `flow_paths` is an error that says where to move
  each folder). The kind of a flow comes from its location:
  - **General flows**: `~/.floop/flows/<name>/`. They work on any repo.
  - **Project flows**: `<project>/.floop/flows/<name>/`, committed with the project. floop finds
    them by walking up from the current folder (or from `--dir`) to `/`, collecting every
    `.floop/flows`. The walk skips the home folder (its `.floop` is the floop home). A project
    flow is therefore found in its project and in every folder below it, and nowhere else.
  - floop ships no flows (#37). This repo keeps its examples in `flows/examples/` (a user links
    one into `~/.floop/flows/`), the flows only its tests use in `tests/flows/` (`toy-agent`,
    `toy-branches`; the tests link them into a throwaway home) and `floop-dev`, the flow for
    working on floop, as a project flow in `.floop/flows/floop_dev/`.
- **Trust.** A flow is Python that floop imports on the host. The first time floop would import
  flow code from a project, it asks "Run flows from `<project>`? They run code on this machine."
  and stores the answer in `~/.floop/trusted.json` (state, not config: floop never writes
  `config.toml`). It is a file, not a `factory.db` table, so that `floop_code()` (§8) can read
  it where no database exists, and so the user can read it and undo a trust. The key is the
  resolved project path, matched with `samefile`: a symlink adds no second entry. A change to a
  trusted project's flow code asks nothing new. General flows need no trust.
  - `run` and `graph` ask in an untrusted project. `run --detach` asks before it detaches;
    `_drive` never asks. Runs that have started (`resume`, `respond`, `wake`, TUI, `delete`)
    load `run.flow_dir` and do not check trust again.
  - `list` asks nothing: an untrusted project's flows are shown by name only, marked untrusted,
    and are not imported.
  - `floop trust [path]` trusts a project without a run (an error if `path/.floop/flows` is
    missing). Without a terminal, `run` and `graph` fail with an error that names
    `floop trust <path>`.
- Layout of a flow folder:

  ```
  flows/examples/implement_review/
    flow.py              # build(ctx) -> StateGraph; class Args(BaseModel)
    agents/implementer.toml
    agents/reviewer.toml
    prompts/implementer.md
    prompts/reviewer.md
    schemas.py           # agent output models
    ledger.py routes.py  # pure: findings ledger, routing functions
    render.py            # flow state → review.md
    steps.py             # deterministic steps (worktree, tests, commit, diff)
  ```

- A flow's tests live in this repo's `tests/` (unit tests import the flow's modules as
  `floop_flows.<folder>.<module>`), not in the flow folder.

- `Args` is a pydantic model. The factory generates the `run <flow>` CLI options and `--help` from
  it, and validates input, without knowing what the arguments mean. Field `foo_bar` becomes
  `--foo-bar`; a field without a default is required; `Field(description=…)` is the help text.
  Supported types: `str`, `int`, `float`, `bool` (`--x/--no-x`), `Path`, `Literal[…]` (a choice).
  Any other type is an error when the flow is loaded.
- A flow's name is its folder name with `_` → `-` (`flows/examples/implement_review` →
  `implement-review`). The same name twice (general and project, or two projects) is an error
  naming both folders, not "first one wins". A folder without `flow.py` is skipped. Only the flow asked for is imported, so
  a broken flow does not break the others.
- `flow.py` is imported as the package `floop_flows.<folder>`, so it imports modules next to
  it **relatively** (`from .render import render`). Two flows can each have a `render.py`.
- `build(ctx)` gets a `FlowContext`: run id, run folder and parsed args (all `None` when the graph
  is only drawn), plus `ctx.write_artifact(name, content)`, which returns the relative path.
- A flow may define an optional `delete(ctx, state)` in `flow.py`: cleanup for `floop delete`.
  It gets a `FlowContext` (run id, run folder, args, config; `agent` is `None`) and the run's latest
  checkpoint values (`{}` before the first checkpoint). If it raises, nothing is deleted. The
  factory only knows that a flow may clean up after itself; implement-review's hook removes the
  run's worktree (`git worktree remove --force`, then `prune`) and keeps the branch.
- A flow may also define `alias(args) -> str` in `flow.py` (found like `delete`; `FlowSpec.alias`):
  the alias of a run of the flow unless `--alias` is given (see §6, run aliases). implement-review
  returns its key, so `--key FF-11` runs are `ff-11`. A flow's `Args` cannot have a field named
  `alias`: it is reserved for floop's `--alias` option on every flow, so a flow cannot shadow it
  (`FlowError`: "field 'alias' is reserved by floop"). `detach` is reserved the same way, for
  floop's `--detach` option.
- `tests/flows/toy_agent/` makes one Haiku call with an output schema (role `echo`), for testing agent
  calls end to end.
- `flows/examples/toy/` is a flow with only deterministic steps, a loop and one gate, for testing the
  factory without an LLM.
- `flows/examples/toy_union/` (`toy-union`, no LLM) has a gate with a union schema (§5).
- `tests/flows/toy_branches/` (for testing, no LLM) has two parallel branches (`left`, `right`) that join,
  then a `Send` fan-out of one node into `--items` copies (default 3), to test per-task state writes.
- `.floop/flows/floop_dev/` (`floop-dev`, a project flow of this repo) works on a floop GitHub issue: `--issue N` (the alias and key
  are `floop-<N>`), optional `--description` (text or `@file`). It reads the issue with `gh`, a
  planner writes a vplan page (`vplan check` errors go back to it twice), a plan reviewer (Opus) can
  send the plan back twice, then a human gate (approve / iterate / abort). Then the implement/review
  loop of implement-review, copied, and a
  second human gate (the same words: approve / iterate / abort). Both gates are union schemas, so
  a `note` shows only where a step reads it: `approve` has no field, `iterate` a required `note`,
  `abort` an optional `note` (the TUI gate tab shows it). The reviewer's verdicts and the ledger
  keep `reject`. On approve it fetches `origin/<base>` (`host_fetch`, same safety as `host_push`; a failed
  fetch stops the run) and squashes the branch into one commit `floop-<N>: <issue title>` on top of
  it (`merge-tree`, `commit-tree`). The base follows the branch: the reviewer and the human check
  diff against `git merge-base HEAD origin/<base>`, so a merge of newer `main` adds nothing to the
  change. A conflict with `origin/<base>` sends the run back to the implementer with a note to run
  `git merge origin/<base>`, then through review and the human check again. It then
  pushes with `host_push`, opens a draft PR against `--base`, and removes the worktree. The PR body
  is written in two nodes: `pr_write` builds the facts (plan summary, what changed, outcome, finding
  counts, unresolved findings, assumptions, diff stat) as the artifact `pr-data.md`, and the role
  `pr_writer` (Haiku, no tools; it gets the data as a prompt input, as it cannot read artifacts)
  writes the description, stored as `pr-description.md`. `open_pr` makes the body: that description,
  then `Closes #N` added by code as the last line (a rerun finds the open PR instead of opening a
  second). `comment_issue` then posts one comment with the PR link on the issue, skipped when the
  link is already in a comment. No e2e test: the GitHub end would need a real issue and PR; unit and
  integration tests cover the rest.
- `docs/examples/flows/` holds the example flows of the new-flow explainer (`hello`,
  `release-notes`), with their own `tests/` next to them, written the way a flow outside this
  repo is tested. A unit test checks that the code the explainer shows matches these files; the
  slow suite runs their tests.

### Frozen source

- At run start the factory stores a hash of the flow folder (every file's relative path and bytes,
  `__pycache__` and `*.pyc` ignored, and so are hidden files and folders below the flow folder:
  `.DS_Store`, vim's `.flow.py.swp`, `.pytest_cache`). On `resume` and `respond`, if the hash
  differs, it warns and exits 3 (no silent drift; but we can still fix a flow while a run is
  paused). `--accept-flow-change` accepts the change once and stores the new hash on the run, so the
  next `respond` or `resume` needs no option; a later change is refused again. `--force` implies it.
  The two consents are separate: on `resume`, `--force` also takes over a live process (see "Taking
  over a run"). The hash is stored before the answer is validated and before the flow loads: a bad
  `--set`, or a flow that fails to import, still stores it. The next `respond` shows no hash
  warning, only the real error; the user accepted that version. A run started before hidden files
  were ignored, whose flow folder held one, sees a changed hash once.

### State and artifacts

- **Small, structured data stays in the LangGraph state**: round counter, verdicts, the findings
  ledger, gate answers, session ids. Routing functions only read state, never files.
- **Big data becomes files**, referenced from the state by path: diffs, test output, transcripts,
  rendered pages.
- Artifacts are **write-once and versioned per round** (`ledger-r2.json`, `test-r2.txt`). A step
  never overwrites; it writes a new file. Reason: replaying or resuming an older checkpoint must see
  the content as it was.
- A node that is rerun after a crash may write the same artifact again. If that node's previous
  attempt was **killed** (its step is marked `killed`), the rerun overwrites the artifact: no
  checkpoint ever referenced the half-finished write. Otherwise identical content is a no-op and
  different content is an error (`ArtifactExistsError`). "Previous attempt" is the node's latest
  step row that is no longer running, and only files written during it (modified at or after its
  start) may be overwritten: an artifact another node wrote earlier stays write-once. Ctrl-C counts as a kill: the engine marks the open steps
  `killed`, its open commands `interrupted`, the run `failed` ("interrupted (Ctrl-C); continue
  with: floop resume <run>"). Ctrl-C also kills the processes of parallel branches (LangGraph
  runs them in worker threads and waits for all of them before the interrupt surfaces): while the
  graph streams in the main thread, the engine's SIGINT handler kills every live child process,
  as a sleep does (§6), then raises the KeyboardInterrupt.
- Artifact paths are stored **relative to the run folder** (so moving `~/.floop` or a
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

- The factory answers gates generically: `floop respond <run>` prints the message and
  artifact paths and asks for each schema field; `--set field=value` does it non-interactively.
  The answer is validated against the schema and becomes a normal value in the flow.
- What an answer means ("reject" → back into the loop) is decided by the flow.
- A waiting gate holds no process: you can answer after a reboot.
- The interrupt payload holds the schema's **class name**, not the class. `respond` loads the
  flow's `flow.py` (it needs it anyway to continue the graph) and looks the class up there, so a
  gate schema must be a class defined at module level in `flow.py`; `gate()` refuses anything else.
  The flow keeps the answer in its state as plain data (`answer.model_dump()` or its fields).
- `respond` refuses a run that is not waiting, an unknown `--set` field and a value the schema
  rejects (with the schema error); the run is left unchanged.
- On every resume LangGraph reruns the gate node from its start, so the code before `interrupt()`
  runs again (spike 17). A gate node has **no side effects before `interrupt()`**. Rendering the
  page it shows is a separate node before the gate.
- v1 answers are short values (a note string). Answering from a file is issue #18.
- **Union schemas: fields per decision.** A gate schema is either flat (one model) or a
  `RootModel` of a discriminated union, one model per decision, standard pydantic with no floop
  metadata. `gate()` returns the `RootModel`; the flow reads `answer.root`.

  ```python
  class Approve(BaseModel):
      model_config = ConfigDict(extra="forbid")
      decision: Literal["approve"]

  class Reject(BaseModel):
      model_config = ConfigDict(extra="forbid")
      decision: Literal["reject"]
      note: str           # required: what to change
      hint: str = "none"  # optional, non-empty default

  class HumanCheck(RootModel[Annotated[Approve | Reject, Field(discriminator="decision")]]):
      pass
  ```

  `gate_form.form_fields` returns the discriminator as one `choice` field (the literals, in
  order), then each other field once per shape (kind, choices, default, required), with `when` = the
  decisions that have that shape. Only one level:
  a nested union, a union without a discriminator and a member that is not a model are a
  `FlowError` at gate time (`gate()` checks the shape before `interrupt()`). Each decision's
  variant sets the required flag and the default of its fields, so a name shared by variants may
  differ between them (`note` required on `iterate`, optional on `abort`): it gives one field per
  shape, and one decision sees a name at most once. In the TUI a shared name keeps its draft text
  across decisions, and its label and placeholder follow the decision; if the kind differs (text
  against choice), each kind has its own widget and the value does not carry over. The TUI shows a
  `FlowError` as a notice.
  The TUI form, the CLI prompt (decision first, then that decision's fields) and `--set` show and
  accept only the chosen decision's fields. `--set` checks in this order: an unknown name, a
  missing decision, a decision that is not a literal, a field of another decision, an empty
  required field. It does not need `extra="forbid"`.
- **Empty values** (`gate_form.resolve_empty`, one rule in the TUI, the CLI and `--set`): a
  required text field (no default) that is empty or only whitespace is refused (TUI: `note *` and
  the hint `* required`; CLI: label `note (required)`, asked again). An optional text field that
  is empty is left out of the answer, so pydantic uses its default (TUI: a non-empty default
  shows as the placeholder `default: <value>`; CLI: `[<value>]`). This also changes flat schemas:
  a required flat `note: str` with `--set note=` is refused (before, floop sent `""`), and a flat
  text field with a non-empty default starts empty, so the user cannot send `""` for it. Gates
  with `note: str = ""` (implement-review) do not change.

## 6. CLI

No background service in v1. Each command runs in the foreground and exits.

| Command | What |
|---|---|
| `floop list [--dir D]` | every flow found by location, sorted: name, its kind and place (`general`, or the project path), description (the `Args` docstring) and its arguments (option, type, `required` or default, description), read from the same click command as `run <flow> --help`. A flow of an untrusted project is listed by name only with `untrusted: floop trust <project>` (not imported). A flow that cannot load is listed with `cannot load: <error>` and the exit code is 1. `run` without a flow, or `run --help`, prints names and descriptions only |
| `floop trust [path]` | trusts a project (default: the current folder): its flows may run code on this machine. Error without `.floop/flows` |
| `floop run <flow> [flow args…] [--alias <alias>] [--dir <folder>] [--detach]` | starts a run, streams one log line per step, exits at a gate or the end. The first line is `run <id> (<alias>)`, or `run <id>` without an alias; the gate hint is `answer with: floop respond <alias or id>`. `--dir` (a factory option like `--alias`, so a flow cannot have a field `dir`) is where the walk for project flows starts (default: the current folder). `--alias` is a factory option on every flow (it shows in `run <flow> --help`); an invalid one is exit 2 with one `error:` line and no run. `--detach` (also a factory option) does everything up to creating the run row and folder in the foreground, then starts the run in a background process and returns (see below) |
| `floop status` | all runs under one header (an `ALIAS` column before `RUN`, `-` for a run without an alias; `delete` prints the same table), grouped `waiting`, `running`, `failed / dead`, `asleep`, `done` (empty groups left out, newest first within a group, grouped by the displayed status), plus a `NODE` column: the run's last node, with the elapsed time for a running one (`implement 1m12`), as in the TUI overview |
| `floop show <run>` | `alias <alias>` under `run`, the steps the run went through (node, times, status; one row per gate: a `waiting` step and the re-run that answered it merge into one row whose duration is the human's wait and whose status is `human: answered`, `human: waiting` or `human: <status>`, recognised by the `waiting` status alone; each line ends with `wrote: key, key` for the state keys that node execution wrote, a gate's row showing what the answering rerun wrote), the agent calls (node, role, status, round, duration, cost, session id), the commands the run made (`commands:`, or `commands: none`: seq, node, status, exit code, duration, the argv shortened to 60 characters, `host` before the argv of a trusted host tool, the log path relative to the run folder; see §8), current gate message, registered artifact paths. It reads the run and its gate before printing: a run read as waiting whose gate was answered meanwhile is read again, so every line shows the run after the answer. Opens nothing |
| `floop show <run> --call N` | the trace of one agent call (from its stream-json file) |
| `floop show <run> --node <name> [--round N]` | what one node execution wrote to the flow state (default: the last round): the node, its round out of how many, its steps' statuses and times, then that execution's commands (the same lines as `commands:`, joined on the task id), then every key it wrote with its full value as indented JSON. Round N is the node's Nth execution (its Nth distinct task id, in order of first step row). An unknown node: `error: run <id> has no step <name>`, exit 1; a round out of range names the rounds there are. `--node` with `--call` is exit 2. Runs from before task ids were recorded show nothing for it (spike 23) |
| `floop respond <run> [--set k=v…] [--accept-flow-change] [--detach]` | answers the waiting gate, then continues the run in this terminal (`--detach`: the checks and the answer stay in the foreground, the continuing is a background process) |
| `floop resume <run> [--accept-flow-change] [--force] [--detach]` | continues after a crash/kill/Ctrl-C, or an asleep run (one `wake`), from the last checkpoint (a run that failed before its first checkpoint, e.g. in `build`, starts from the beginning). `--force` also takes over a run whose process is still alive (see "Taking over a run" below) |
| `floop sleep [<run>]` | stops every running run (or one) safely, e.g. before closing the lid; see "Sleep and wake" below |
| `floop wake [<run>]` | continues every asleep run (or one), each in a background process (`resume --detach`) |
| `floop delete <run>... [--force] [--dry-run] [--yes]`, `floop delete --older-than <age> [--include-failed] ...` | removes runs as if they never existed. Exactly one selector: run ids (any status; an unknown id is an error and nothing is deleted) or `--older-than` (`30d`, `12h`, `45m`: runs whose `updated_at` is older and whose displayed status is `done`, plus `failed`/`dead` with `--include-failed`; never `waiting` or `running`; none: `nothing to delete`). Prints the selected runs as the `status` table and `N run(s) to delete`; `--dry-run` stops there. Else asks `delete these N runs? [y/N]` (`delete this run? [y/N]` for one; `--yes` skips it; anything but y/yes is `aborted`, exit 1). Each run: the flow's `delete(ctx, state)` hook, the run folder, the run's rows in `runs`, `steps`, `calls` and `commands`, and its LangGraph checkpoint thread (`delete_thread`). A running run is refused (the whole command, before deleting anything) unless `--force`, which SIGTERMs (then SIGKILLs) its process. Open agent calls are always killed first, like a resume claim (a dead run's agent may still run in its sandbox). If a flow cannot be loaded: by id the whole command is refused unless `--force`; by age that run is skipped with a warning (`skipped <id>: ...`); with `--force` it is deleted without the hook and warns that its cleanup was skipped. A raising hook deletes nothing for that run; a failing run warns (`failed <id>: ...`) and the others continue. Ends `deleted N run(s)` (`, failed M`); exit 1 if any failed or were skipped. Afterwards (only if every run was deleted) the sandboxes those runs used that no remaining run uses are removed, one `sandbox <name> removed` line each (`sbx rm --force`, then the scratch folder; a failing `sbx rm` prints `error: sbx rm <name> failed: …`, exit 1, after trying the others). `--sandboxes` removes every unused sandbox without deleting a run (alone, or after the runs when given with them; ids with `--older-than` stay refused); `--dry-run` lists the sandboxes (`sandbox <name> to remove`) and the prompt names them. Which sandboxes a run uses is the `run_sandboxes (run_id, name)` table, written when the run first makes one ready (`Executor.sandbox`, `None` for local). Only sandboxes listed by `sbx ls --json`, named `floop-…`, whose scratch folder `<home>/sandboxes/<name>` exists in this home are ever removed (not other tools' sandboxes, nor another `FLOOP_HOME`'s); sandboxes from before the table have no rows and count as unused. Without sbx or an sbx profile nothing happens, silently. Files staged in sandboxes go with them. The decisions (selector checks, the selection, the sandbox plan, the question) are pure functions in `src/floop/deletion.py`; the command only prints, asks and executes |
| `floop --help` | the static logo (`logo.py`, eyes right) above the usage text, whitespace kept; coloured only when Rich colours the rest of the help (not with `NO_COLOR` or off a tty). `floop` without arguments shows the same. Subcommand help has no logo |
| `floop tui` | the overview of every run in a terminal UI (Textual): see "The TUI" below. A missing or invalid `config.toml` is exit 2 before it starts |
| `floop graph <flow> [--dir D] [--open]` | (asks about trust like `run`) a plain edge list (`review -> implement \| human_check`, from `get_graph().edges`) + Mermaid text; `--open` writes a local HTML page that loads the **vendored** mermaid.js from its folder and opens it (`open` / `xdg-open` / `wslview`) |

**`--detach`.** The background process is `sys.executable -m floop.cli _drive <run-id>` (hidden
command; `--start` for a new run, `--answer <json>` for a respond, nothing for a resume). It calls
`engine.continue_run` like the foreground commands, so claiming, the heartbeat and kill handling
are unchanged. It runs in its own session with stdin from `/dev/null` and stdout/stderr appended
to `runs/<run>/run.log`, starting each part with `--- <ISO time> <run|respond|resume> (pid <pid>)`.
The command waits (at most 10 s) until the run row carries that pid or the process exited; if it
exited without claiming, it prints the last 20 log lines to stderr and exits 1. Output: the
`run <id> (<alias>)` line, then `log <path>`. A detached run is still one process per run, not a
service. Foreground runs write no `run.log`.

**Sleep and wake** (`src/floop/sleep_wake.py`, `src/floop/stopping.py`, the engine). A safe stop
for the end of the day, instead of a laptop sleep that kills runs mid-step.
- `floop sleep` takes the runs shown `running` (one: anything else is `error: run <id> is
  <status>, not running`, exit 1; none: `no running runs`). It only writes a request
  (`runs.sleep_requested_at`, set on a `running` row, cleared by any status change and by a
  claim) and waits: `stopping N run(s)`, a `<alias or id>  <status>` line as each stops (asleep,
  or waiting/done/failed if it got there first, `dead` with how to resume it), then `all runs
  asleep; safe to close the lid` (for all). Ctrl-C leaves the requests in place (`the runs still
  go to sleep; check with: floop status`, exit 130).
- The run's own process does the stopping. Its heartbeat thread also looks for a request every
  second, and while the graph streams it kills every child process the run has alive, in any
  thread (`stopping.stop_all()`: commands and agent calls register a kill while they run, and no
  new one starts). The main thread then raises where it waited on one of them; only if it has
  not noticed within 2 s (pure Python work, such as the toy flow's sleep) does it get a SIGINT,
  as a second interruption on top of a noticed stop would land in the middle of going to sleep
  (it skipped the compaction or crashed the process). Killing directly is needed because
  LangGraph runs parallel tasks in worker threads and `graph.stream` only raises once they all
  finished (measured: a SIGINT left a parallel branch's `sleep 20` running to its end). A killed
  command or agent raises `RunStopping` (a `KeyboardInterrupt`, so a flow's `except Exception`
  does not swallow it and a killed command never looks like its own exit code), and is recorded
  `interrupted`, and a task that ended that way is a `killed` step; a call or command row
  already closed is never overwritten.
- Then the open steps are marked `killed` (they rerun on wake and may rewrite their artifacts,
  §4); each agent session the stop cut off after it did real work is compacted when its context
  (the transcript's last turn, else the session's last finished call) is at least
  `compact_before_gate_above_tokens` (§7, as before a gate; best effort; a call row keeps its
  `cwd` and `workspace` for this). The status comes from the checkpoint: `waiting` or `done` if
  the run got there meanwhile, else `asleep`. The command prints `run <id> asleep; wake it with:
  floop wake <alias or id>` and exits 0 (also a run started in a terminal).
- `floop wake` takes the asleep runs, the first to sleep first (one: anything else is refused;
  none: `no asleep runs`), and starts each as `resume --detach` does (`<alias or id>  awake, log
  <path>`), ending `all runs awake`. A run whose flow changed since it started is skipped
  (`warning: skipped <ref>: flow <flow> changed since the run started; resume it with: floop
  resume <ref> --accept-flow-change`), exit 1. `resume` continues an asleep run too.
- A laptop that sleeps without `floop sleep` behaves as before: the run shows dead (its heartbeat is stale). If its process died, `resume` it; if the process is still alive (suspended, it beats again once it runs), `resume` refuses it without `--force`.
- Limit: pure Python work in a parallel branch (no child process) is not interrupted; the stop
  waits for it.

**The TUI** (`src/floop/tui/`, data and rules in the pure `src/floop/overview.py`). An interface
only: it reads `factory.db` through one connection kept open while it runs, every second, and
each action starts a floop command (`gate_form.respond_argv`/`resume_argv`/`delete_argv`:
`respond <run> --detach --set …`, `resume <run> --detach`, `delete <run> --yes`) with
`FLOOP_HOME` set to its home, in a thread, reporting how it ended as a notification. It never
runs a flow, so closing it or a bug in it never touches a run. A failed database read (a
`sqlite3.Error`) does not stop it: it says once that the data shown is stale and goes on reading;
a missing opener (`g`, `o`) or editor (`ctrl+e`, `o`) is a notification too.
- Theme (`tui/styles.py`): one palette, taken from the logo (line turquoise, pupil purple); `FloopApp`
  registers it as the Textual theme `floop`. Purple means "needs you": waiting runs, the selected
  row (and the run screen's graph and timeline cursors), the active tab. Status colours (`STATUS_STYLES`) follow the palette.
- Logo (`src/floop/logo.py`, pure data and functions; `tui/logo_view.py` widget): lowercase `floop`
  in box-drawing characters whose joined `oo` are goggles with eyes (lines turquoise, pupils
  purple). The title bar is 3 rows with the mini logo, animated by the frame list (one timer,
  stopped on unmount), counts on the right. With no runs at all (not when a filter hides them) the
  runs area shows the full animated logo and `no runs yet · floop run <flow>`. The sleep screen
  shows the full logo, not animated: `sleep` has the eyes centre while runs go to sleep and shut
  once all are asleep; `wake` has them shut while runs wake and centre once all are awake.
  `logo_svg`/`icon_svg` draw
  `docs/logo/*.svg` (README, M8 favicon) from the same rows; `just logo` rewrites them and a unit
  test fails if they drift. `floop.svg` is one file for both themes (light colours, dark ones
  under `prefers-color-scheme: dark`), shown with a plain `<img>`: IntelliJ's Markdown preview
  cannot show `<picture>`.
- Overview tabs (`←`/`→`): **Needs attention** (waiting, running, failed, dead, asleep; that
  order, then oldest update first; no age filter) and **All runs** (filters flow, status, age
  `1d`/`7d`/`30d`/`all` on the update time, default `7d`; sort by updated, created, alias,
  flow, status, cost or time; search over alias, run id, flow and node). Search applies to both tabs, the filters to
  All runs only.
- Columns, headers lowercase: `alias` (a run without one: its id without the `<flow>-` prefix,
  dimmed) `flow` `status` (the run's progress track, `progress.track_marks`, coloured by
  `styles.styled_track`: `✓` done colour, the run status's mark in its status style, `·` and the
  connectors after a mark that is not `✓` dim line colour, connectors after `✓` line colour; the
  status filter and sort use the run status) `node` (the last step's node; for a running run with
  that step open, `node 1m12`) `created` `updated` `↺` (rounds: the most executions, i.e.
  distinct task ids, of any one node) `time` (the steps' durations, `waiting` rows left out; an
  open step counts only while the run is running) `$` (the calls' `cost_usd`, `-` without any).
  The track needs each run's flow graph: the TUI loads each flow (name, folder) once per session
  (`tui.flow_graphs.FlowGraphs`) and remembers a flow that cannot load; such a run's track has
  the nodes it went through, in step order (`overview.step_order_graph`).
- Cells are updated in place, keyed by run id; the table is rebuilt only when its rows or their
  order change, keeping the cursor on the same run. The overview is not read while another screen
  (a run, a popup) is on top; it is read again as soon as it shows.
- Title bar: waiting, running, failed (failed + dead) counts on one line, on the bar's middle
  row at the right edge, each part in its status style, plus asleep when there is one.
  Status order and marks (`● ▶ ✗ ✓ z`) have one source: `overview.STATUS_ORDER`/`STATUS_MARKS`.
  Summary strip over the runs created in the period (Needs attention: 7 days; All runs: its age
  filter): runs by outcome, agent time (calls' durations), cost, gates answered (merged gate rows
  as in `show`), the slowest node on average and the run with the most rounds.
- Progress track (`src/floop/progress.py`, pure): `track_marks` takes the flow's own nodes and
  edges (as `run_graph.flow_graph` gives them, so the back edges are the run screen's). A done
  run is one `✓`: its marks would show the branches it did not take as `·`. Other runs get
  one mark per node in the run screen's graph order (`track_order`), from the node's latest
  execution: `✓` done, `✗` failed or killed (`z` for killed in an asleep run: sleep closes open
  steps as `killed`), the run status's mark for an open step (`✓` never), `·` not executed. A
  node is `·` too when a forward ancestor (along edges that are not back edges) started its
  latest execution after the node's latest started: after a loop goes back, the nodes after it
  show the current pass only. But the node keeps its mark when a node off its path (neither a
  forward ancestor nor a forward descendant) started after that ancestor: the run left the
  node's path (a loop head went on to its exit, or to another branch). Siblings of a fan-out
  are not ancestors of each other. If no node has the status mark, the node of the last step on
  the track (the first node, with none) gets it; without nodes (a flow that cannot load, no steps), the track
  is just the status mark. `track_text`: the track's cells (`track_cells`), up to 6 joined by
  `─` (`✓─✓─▶─·─·─·`), more side by side. At most 12 cells: with more marks, `track_cells`
  splits them in order into 12 buckets as even as possible (earlier buckets get the extra mark)
  and shows each bucket's most important mark: the run status's mark (`progress.status_mark`),
  then `✗`, then any other mark, then `·`, then `✓`. `styles.styled_track` styles the same cells.
- `a` answers a waiting run: `engine.waiting_gate` gives the payload and the schema;
  `gate_form.form_fields` makes `Literal` fields radio buttons (the default, else the first,
  selected) and the others text inputs (`ctrl+e`: `$VISUAL`, else `$EDITOR`, else `vi`, named in the form's hint; a priority key, as a text input binds `ctrl+e` itself; newlines shown as `⏎`).
  For a union schema (§5) only the fields of the chosen decision show; focus and `ctrl+e` use the
  visible fields, and the answer holds only them. A required text field is marked `*`, a
  non-empty default is the placeholder, and an empty required field gives a notice. The TUI
  keeps a draft per gate in memory (key: run id and the gate payload): `esc` or a refused answer
  keeps it, and `a` reopens the form with the same decision and values (hidden fields too). The
  draft is cleared when the answer succeeds, when the run's gate changes, or when the TUI quits.
  `r` only for failed or dead runs, `d` refuses a running run (use `floop delete --force`); the
  delete popup names the sandboxes it removes (`deletion.sandboxes_for_delete`, found in a thread
  as `sbx ls` can be slow: `checking…` until then, `unknown (<error>)` when sbx fails). Each confirms
  once (`enter`), `esc` cancels. When `a` or `r` fails because the flow changed (exit 3), a popup
  asks "continue anyway?"; `enter` reruns the same command with `--accept-flow-change` only (never
  `--force`: a live process is not taken over from the TUI), `esc` leaves the run unchanged.
- **The run screen** (`enter` on a row; `esc` back; `src/floop/tui/run_screen.py`, pure parts in
  `run_graph.py` and `run_detail.py`). Header: alias, flow, status, rounds, time, cost, then the run's progress track (`progress.track_marks` on the loaded graph, styled as in the overview, refreshed each tick) and the header keys. Left, the
  graph as a list built from the flow's `get_graph()` (loaded from the run's `flow_dir`; a flow
  that cannot load shows the nodes the run went through): nodes in a depth-first order (after a
  node comes its successors along the chain before a sibling starts, so each chain is one block;
  a node is always after its forward predecessors, a depth-first walk finds the back edges;
  siblings follow the order of `get_graph().nodes`, the flow's `add_node` order, as LangGraph
  sorts a node's conditional edges by name: a flow declares its nodes in run order), a
  back edge drawn as a bracket from its target to its source with a `↺ source → target` line, one
  bracket column per loop (two at most: the innermost loop has the inner column, the others share
  the outer one), in the sibling column the targets of a fan-out of unconditional edges as
  siblings (`┌ ├ └`, they run together) and the targets of a node's conditional edges (two or
  more) as alternatives (`? `, one of them runs; the sibling mark wins), one mark per execution
  (`✓` done, `●` running or
  waiting, `✗` failed or killed; past 8, a count and the last 6), `gate` on a node that waited,
  the elapsed time on a running one; nodes the run has not reached are dim. A `◆ run` entry comes first. The cursor starts on the
  running node, the open gate, the failed node, or the last one.
- Focus: the left pane (graph or timeline) has it when the screen opens, with its border in the
  focus colour: `↑`/`↓` pick a node, `←` does nothing, `→` or `enter` move the focus to the
  details on the right (their border takes the focus colour). There `↑`/`↓` scroll, `←`/`→` pick
  the tab (no wrap: `←` on the first tab gives the focus back to the left pane, `→` on the last
  does nothing), `enter` expands the commands and `esc` gives the focus back; `esc` on the left
  pane leaves the screen. The other keys work from either side.
- `t` flips the left pane between the graph list and the timeline: one line per execution in run
  order (`run_graph.timeline`: node, round, mark, duration; a gate's wait and its answer are one
  line), ending, while the run runs or waits, with a `next: a` line per current node (several
  with parallel branches; `run_graph.next_lines`: its successors from the graph edges, back edges
  too, `a | b` for conditional targets, `end` for the end). Selecting a line selects that node and
  round on the right; the 1-second tick adds new executions at the bottom and keeps the cursor on
  its line (or follows the last execution when it was on it).
- Right, one pane titled with the selected node; with more than one round, `step - Round 1 of 2`
  and a grey `[ ] round` hint (`run_detail.panel_title`). Under its tabs, the round's state
  (`✓ done 4.2s`, `● 3.0s`, `● waiting for an answer, …`; `run_detail.execution_state`). The
  tabs (`←`/`→`): `gate` first for a gate (its message and artifact paths while it waits, else what the answering execution wrote), `trace` first for a node with
  agent calls (each call's stream-json transcript, formatted like `show --call`, under a
  `── call NNN` line), then `commands` (the execution's commands as in `show`, joined on the task
  id, and the agent's Bash commands from its trace as `agent $ …`; `enter` in the details adds
  the last 200 lines of each command's log), `state` (what the execution wrote, `node_writes`) and `files`
  (strings in what it wrote that name a file in the run folder, with sizes). `◆ run` has `log`
  (`run.log`), `files` (everything under `artifacts/`) and `state` (the latest checkpoint). The
  execution that failed starts with the run's error. `[`/`]` pick the round (an execution: a task
  id; rows without one count by row).
- Both screens' key lines list only the keys that apply: the overview's follow the selected
  row's status (`a` waiting, `r resume` failed or dead, `r wake` asleep, `d` not running, `w` when
  a run waits, `z` running, `Z` when one runs (overview only), `W` when one is asleep), the run
  screen's also the node and the focus (`↑/↓ node  → details` on the left pane, `↑/↓ scroll
  ←/→ tab  esc graph` in the details; `[ ] round` with more than one round, `enter expand` on a
  commands tab with a command log while the details have the focus, `g` when the flow loads).
  Razvan: `←`/`→` for tabs (most nodes have one round), and no key shown that does nothing.
- URLs (`run_detail.url_spans`) in any tab are drawn underlined and coloured (`styles.LINK`) with
  an OSC 8 link, and a click on one opens it with the opener of `graph --open`.
- The panel is a `LinkLog` (`tui/link_log.py`, a `Log`; capped at 5000 lines) updated every
  second with only the lines that are new; it follows the end unless scrolled up. Logs and traces are read incrementally
  (`run_detail.Tail`), and a log or trace keeps only its last 5000 lines in memory. A tab's lines
  are built again when the execution's data changes (the run's status, its steps, commands and
  calls, the writes read), keeping what is already shown. `node_writes` is read in a thread, on
  its own connection, and again only when the run has more steps than at the last read. The pure
  rules (title, error, open gate, calls of an execution) are in `run_detail.py`; one
  `step_rows.executions` counts executions everywhere (a row without a task id is one of its own,
  `seq:<n>`).
- `a`, `r` and `d` work on the screen's run as in the overview (after a delete the screen
  closes), `w` shows the next waiting run, `g` writes `<home>/graphs/<run>.html` with the flow's
  Mermaid graph and the selected node highlighted (`classDef current`) and opens it with the
  opener of `graph --open`.
- `o` opens a file of the tab: the run entry's `files` tab, a node's `files` tab, or the `gate`
  tab of the open gate (its artifacts, pages first). A picker popup (`FilePickerScreen`, an
  `OptionList`, also for one file) lists the files as the tab shows them; `enter` opens, `esc`
  closes. The pure `file_open.open_command` decides: text suffixes (`.md .mdx .txt .patch .diff
  .log .json .jsonl .toml .yaml .yml .py .sh`, any case, or none) go to `$VISUAL`/`$EDITOR`/`vi`
  with the TUI suspended, read-only (`-R` for `vi`, `vim`, `nvim`, `view`; any other editor gets
  a `0444` copy in a temp folder, as an artifact is write-once); everything else to the opener in
  a thread (`App.run_opener`, shared with `g`). A missing file, a missing editor or a failing
  opener is a notification. `o open` is in the keys line only when the tab has files. In the
  gate answer form `ctrl+o` opens the same picker with the gate's artifacts (hint shown only
  when there are any).
- `z` (overview row or run screen) puts one running run to sleep: the same popup and screen,
  with `floop sleep <run>`, following that run only; its end line is `<run> is asleep: r wakes
  it`. `Z`/`W` are on the overview only.
- `Z` (sleep every running run) and `W` (wake every asleep one) ask in the usual popup, then
  open one screen (`src/floop/tui/sleep_screen.py`) that starts `floop sleep` / `floop wake` in
  its own session (output discarded: leaving the screen or quitting the TUI does not stop it)
  and follows the gathered runs in factory.db every half second: each run's status, a progress
  bar of the runs that settled (sleep: no longer running; wake: no longer asleep, or skipped
  because its flow changed, which the screen checks like `wake`), and at the end `All runs
  asleep: safe to close the lid` / `All runs awake` (or which runs were skipped). `r` on an
  asleep run wakes it alone (`resume --detach`).
- Tested with Textual's headless pilot on a real `FLOOP_HOME` holding toy runs; the layout is
  checked by eye from `save_screenshot()`.

- **Never** use LangGraph's `draw_mermaid_png()` default: it sends the graph to the mermaid.ink web
  service. Everything stays local.
- ASCII drawing (`draw_ascii()`, grandalf) is not used: on a graph with cycles it has no arrowheads
  and the back edges look like forward edges (spike 15).
- Run ids look like `toy-20261109-153012-a1b2` (flow, local time, 4 hex). The run id is also the
  LangGraph `thread_id`.
- Run aliases: a run has an optional short name (`runs.alias`, a unique index; runs from before
  have none). Format: lowercase letters, digits, `.`, `_`, `-`, starting with a letter or digit,
  at most 40 characters; stored and looked up lowercase. It comes from, first that applies:
  `--alias`; the flow's `alias(args)` (lowercased; still invalid is a flow bug: the run refuses to
  start with an `error:` naming the flow); else none: the run is known by its id only and shows
  `-` (Razvan: an id-like alias next to the id adds nothing). An alias any existing run has
  (whatever its status) refuses the run: exit 1, `error: alias <alias> is taken by run <id>;
  choose another with --alias`, no row or folder; there are no `-2` suffixes. The insert relies on the unique index, so two runs started
  at once cannot both get an alias. Deleting a run frees its alias. `show`, `respond`, `resume` and
  `delete` accept a run id or an alias: an exact id first, then an alias; unknown stays
  `error: unknown run <ref>`. `src/floop/aliases.py` holds the pure rules.
- Exit codes: 0 when the run stops at a gate or is done, 1 when it failed or a command refuses,
  2 for a missing or invalid `config.toml` (one `error:` line, no traceback).
- Steps: every node execution is a row in a `steps` table (node, start, end, status: `done`,
  `waiting`, `failed`, or `killed` for a step whose process died), filled from LangGraph's
  `stream_mode="tasks"` events. It feeds the per-step log line and `show`. Each row carries
  the event's task id (`task_id`, nullable for older runs): a failed or killed attempt and its rerun,
  and a gate's `waiting` row and the rerun that answers it, share one. `node_state.node_writes`
  reads what each task wrote (the state keys among the checkpoints' `pending_writes`) from the
  checkpoint history without importing the flow (spike 23).
- LangGraph's recursion limit is set to 10 000 supersteps: flows bound their own loops, and the
  default of 25 is too low for a review loop.
- Agent activity: the runner writes each stream event that has a label (`started`, `thinking`,
  `writing`, `Bash: mvn -B -q test`, `Edit: LibraryCli.java`, `finished`) with its time onto the
  call's row. `show` prints `implement r2, 12s ago: Bash: mvn test` while the run's
  last call has not finished, including for a dead run. This answers "is it stuck or working?"
  without a timeout: **agent calls have no wall-clock timeout** (they are bound later by budget
  and turns, issue #11).
- `run` flushes every log line, so piped output (`| tee`) shows progress as it happens.
- Crash detection: a running process writes its pid and a heartbeat to SQLite (every 5 s).
  `status` marks a run **dead** if the pid is gone or the heartbeat is older than 30 s. Nothing is
  deleted automatically. A failing database (e.g. locked for more than the 30 s busy timeout)
  only skips a beat, with a `warning: heartbeat of run <id> failed: …` line on stderr.
- `resume` refuses a run that is still running, waiting at a gate (use `respond`) or done.
- Taking over a run is atomic: the claim is a compare-and-set on the (status, pid) the command
  checked. When two `respond` or `resume` commands race, the loser stops with an error and changes
  nothing. `respond` checks the flow hash before it imports the flow.
- The claim (in the engine, so also for `resume --detach` and `wake`) refuses a `running` run
  whose pid is alive, whatever its heartbeat: `error: run <id> is still running in pid <pid>
  (its heartbeat may only be late, e.g. after the laptop slept); if pid <pid> is not floop, take
  the run over with --force`. A dead heartbeat alone is not proof: a suspended process (a laptop
  asleep) is alive and continues on wake. `--force` takes the run over anyway (`--accept-flow-change` does not), for a pid that
  another program got after a reboot, or a floop process you know is stuck.
- Only the process that claimed the run last writes to it: its status, heartbeat, step rows
  and the closing of open commands and calls carry `AND pid = <own pid>`. A process that finds
  its run claimed by another one (a heartbeat or a step row that changes nothing) stops: it kills
  its own commands and agents, as a sleep does, writes nothing more and exits 1 with `error: run
  <id> was taken over by another process; stopped`. Its last finished node may still add a
  LangGraph checkpoint before it notices (at most one heartbeat, 5 s, plus the 2 s a sleep
  waits): the new owner's claim kills its agents at once, so this is rare.
- factory.db has a schema version (`PRAGMA user_version`). `db.MIGRATIONS` lists the steps in
  order (step i goes from version i to i + 1; only ever appended). Version 1 brings any file from
  before versions to the current tables. Opening a database runs the missing steps in one `BEGIN
  IMMEDIATE` transaction, so two processes opening an old file at once both succeed; a file of a
  newer version is refused. A connection is opened per command or thread and closed after use
  (`db.connect`).
- `graph --open` writes `<home>/graphs/<flow>.html` and runs the opener: `opener` in
  `config.toml`, else `open` on macOS, `wslview` on WSL, `xdg-open` on other Linux. mermaid.js is
  vendored in the package (`src/floop/vendor/`, version in its README) and copied once to
  `<home>/graphs/mermaid.min.js` (again when its size differs); pages load it with a relative
  `<script src="mermaid.min.js">`. Nothing is loaded from the network (a unit test checks the page).
- The pid is that of the Python process running the flow (`os.getpid()`), not of a wrapper such as
  `uv run`: killing a wrapper leaves its child running (spike 16).

## 7. Agents

### Interface

```python
result = ctx.agent.run(
    role="reviewer",            # the profile flows/<flow>/agents/reviewer.toml
    prompt="prompts/reviewer.md",  # the flow's prompt file, relative to the flow folder
    inputs={...},               # rendered into that prompt
    cwd=worktree,
    session=Session.new() | Session.resume(id),
    output_schema=ReviewVerdict | None,  # optional pydantic model
    round=2 | None,             # optional label for the calls row and file names
    compact="never" | "always" | "auto", # per call, chosen by the flow (milestone 4)
)
# → AgentResult(output, session_id, transcript_path, cost_usd, duration_s)
```

- `ctx.agent` is an `AgentRunner` on the `FlowContext` (`None` when the graph is only drawn). It
  must be called inside a node: the node name for the `calls` row and file names comes from
  LangGraph (`get_config()["metadata"]["langgraph_node"]`).
- The prompt is the flow's prompt file (`prompt`, required, a path relative to the flow folder),
  rendered with `string.Template` (`$name`, `${name}`, `$$` for a literal `$`). A prompt outside
  the flow folder or missing is a `ProfileError` at the call, before any agent starts. A missing
  input, an unused input and a bare `$` (`$5`, `$(cmd)`) are all errors naming the prompt file,
  so typos fail loud; every prompt gets exactly the inputs it uses. Inputs are strings.
- The flow, not the profile, decides which prompt a call sends: a full one for a new session, a
  short follow-up for a resumed one. `ctx.agent.was_compacted(session_id)` is true when the
  session's last finished call was a compact (auto, before a gate, after a sleep), so the flow
  can send the full prompt again as the first call after a compact (implement-review does).
  The runner's own resumes (interrupted call, schema retry) are unchanged.
- `round` means nothing to the factory; it only labels the row and the file name.

- `output_schema` is optional. When given, the output is validated; on failure the adapter resumes
  the same session once with "your output did not match the schema: <error>". A second failure
  fails the step. When not given, the agent returns free text. The retry is a normal call with its
  own row and `.jsonl`; `AgentResult` reports the last call's session and transcript and the cost
  of both.
- Claude: the pydantic model's JSON schema goes to `--json-schema`; the object comes back in
  `result.structured_output`. The CLI retries invalid `StructuredOutput` calls itself, but when
  they all fail it still ends with `subtype: success, is_error: false` and
  `structured_output: null` (spike 2). So a missing `structured_output` counts as a schema failure,
  and the object is always validated again with pydantic.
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
# flows/examples/implement_review/agents/reviewer.toml
adapter   = "claude"               # default
model     = "sonnet"
isolation = "workspace-readonly"   # a name; ~/.floop maps it to an executor

[tools]                            # generic core, every adapter must map these
allow = ["Read", "Bash(git diff:*)", "Bash(git log:*)"]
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

- The profile is a strict pydantic model: an unknown key anywhere (a typo such as `[tols]`) is
  an error, not ignored. `model` and `isolation` are required; paths are relative to the
  flow folder. A profile says how a role runs, never what it is asked: `prompt`, `resume_prompt`
  and `compact_prompt` are unknown keys (an old profile fails to load, naming the key). `claude.settings` is a JSON file; `claude.permission_mode` defaults to `dontAsk`.
- Claude mapping (spikes 1–10):
  - Always: `-p --output-format stream-json --verbose --model <m> --permission-mode <mode>`,
    stderr captured separately (the CLI prints warnings there, e.g. login expiry). The prompt goes
    on **stdin** (the call's `prompt.md` file), not in argv: Linux caps a single argument at
    128 KiB and a reviewer prompt with a diff can be bigger; it may also start with `-`. A file as
    stdin ends at once, so the CLI does not wait for more (with an open, empty stdin it waits
    3 s). `/compact` works on stdin too. `--session-id <uuid>` for a new session, `--resume <id>`
    otherwise.
  - `tools` → `--allowedTools` / `--disallowedTools` (`Bash(git diff:*)` and `Bash(git diff *)`
    both work). Claude Code auto-approves shell commands it classes as read-only (`ls`, …) even
    when they are not allowed, so `allow` is not a whitelist; what must never run goes in `deny`
    (deny wins even over `bypassPermissions`). Each tool is its own argv element after the flag,
    so `Bash(git diff *)` stays whole. `--permission-mode` is always passed explicitly,
    because the sbx image's own settings default to `bypassPermissions`. Denials come back in
    `result.permission_denials` and are stored on the call row.
  - `mcp` → generated `--mcp-config` + `--strict-mcp-config`, always (also when `servers = {}`;
    without `--strict` the account's claude.ai connectors load too).
  - `skills.dirs` → one generated folder per call (`<dir>/skills/<name>/SKILL.md`), passed with
    `--plugin-dir`. Each entry is one skill folder (with a `SKILL.md`), copied in under its own
    name. The generated folder is called `plugin`, so skills are namespaced `plugin:<skill>`.
  - The user's `~/.claude` is excluded with
    `--setting-sources project,local --settings <generated file>`, where the generated settings
    hold `claudeMdExcludes: [<agent home>/.claude/CLAUDE.md]` and `autoMemoryEnabled: false`.
    `--setting-sources` alone is not enough: the user CLAUDE.md loads together with the project
    one. `claude.settings` from the profile is merged into that same generated file; the
    factory's keys win, and `permissions.additionalDirectories` is dropped (extra folders are an
    executor decision, like `--add-dir`). Claude Code's
    bundled skills and `@builtin` plugins always remain. `--bare` is not usable (API key only, no
    subscription login).
  - The `project` source also loads the target repo's `.claude/settings.json`, `.claude/skills/`
    and `CLAUDE.md`. **This is accepted as part of the project's context:** a repo can add skills,
    hooks and permission allows to a role. "Only these skills load" and the refuse-to-run rule
    cover what the profile itself sets, not what the project adds. Reasons: the executor is the
    security boundary, and under sbx the agent's environment (its `~/.claude`, the installed
    skills and tools) is set up per sandbox, not taken from the host user.
- **An adapter that cannot honour a profile setting refuses to run** instead of silently ignoring
  it. Every profile in the flow's `agents/` folder is checked when a run starts, so the run
  refuses to start (exit 1, one `error:` line naming the profile file) instead of failing at its
  first agent call. Each call checks its profile again (a flow may change while a run is paused),
  before a `calls` row, a file or a process exists. The Claude adapter refuses:
  - `adapter` other than `claude`;
  - a tool outside its vocabulary: `Bash Edit NotebookEdit Read Skill Task WebFetch WebSearch
    Write`, `Name(pattern)` of one of those, or `mcp__<server>[__<tool>]` for a server the profile
    declares. Claude Code ignores unknown names silently, and 2.1.319 has no `Grep` or `Glob`
    tool, so those are refused;
  - a `permission_mode` that is not one of the CLI's choices (`acceptEdits auto
    bypassPermissions manual dontAsk plan`);
  - any `extra_args` flag outside an allowlist (`--effort --append-system-prompt --system-prompt
    --fallback-model --max-budget-usd --disable-slash-commands
    --exclude-dynamic-system-prompt-sections`). Other flags can change the session, load plugins
    (even remote ones with `--plugin-url`), add directories or undo the `~/.claude` exclusion.
    Elements not starting with `-` are values; attached short flags such as `-rX` are refused;
  - a settings file or skill folder outside the flow folder (absolute or `..`): the host
    reads these and hands them to the agent, so a profile could otherwise leak any host file into
    a sandbox;
  - a symbolic link anywhere inside a skill folder (the error names the profile, the skill
    folder and the link): the copy for the call would follow it to any host file;
  - an MCP server without `command` or `url`, a missing settings file or `SKILL.md`, a
    settings file that is not a JSON object, two skill folders with the same name;
  - an `isolation` name that `config.toml` does not define.
- Generated per-call files (MCP JSON, settings, skills) are copied to a fresh location **outside
  the project folder** before every call (`sbx cp` for sbx), so an agent cannot edit the config its
  next call reads through the workspace. In a reused sandbox the agent can still change what its
  next call runs (see the sbx limits in §8).

### Compaction

- Per agent call, chosen by the flow (useless for a reviewer, which is always fresh):
  `ctx.agent.run(..., compact="never" | "always" | "auto")`. `auto` compacts right after the
  call, while the prompt cache is still warm, when the call's context is at least
  `compact_above_tokens` (config, default 150 000). Absolute tokens, not a share of the window:
  models report 1M-token windows, so a percentage would trigger far too late.
- Before a human gate (answered maybe hours later, cache cold) a flow calls
  `ctx.agent.compact_before_gate(role, session_id, cwd, round, workspace=)`: it compacts when the session's
  last known context is at least `compact_before_gate_above_tokens` (config, default 50 000) and
  returns the session id to resume next. Small sessions are cheap to resume cold and lose nothing
  to a summary. The runner cannot see what node comes next, so the flow places this call (in
  implement-review: a `compact` node before `render`).
- A `calls` row has the `task_id` of the node execution that made it (from
  `get_config()["metadata"]["langgraph_checkpoint_ns"]`, `<node>:<task id>`), the same id as its step's.
- A compaction is its own `calls` row (`kind = compact`, prompt `/compact`); it fails if the
  stream has no `compact_boundary` event. The returned session id goes into the checkpoint.
  Compaction is best-effort: a failed one keeps the uncompacted session instead of failing the
  node (the row records the failure). A run killed during the compaction that follows a
  `compact="auto"` call reruns that call on resume (its row is `done`, not interrupted).
- Claude: `claude -p "/compact" --resume <id>` works headless and keeps the session id (spike 4).
  Its outcome is in the `system/compact_boundary` event (`compact_metadata.pre_tokens` /
  `post_tokens`); its `result.usage` is all zeros.
- Context size: the **last `assistant` event's** `usage`
  (`input_tokens + cache_read_input_tokens + cache_creation_input_tokens`), stored on the call
  row as `context_tokens`; for a compaction its `post_tokens`. `result.usage` adds up all turns
  of the call and is only good for cost (spike 5).

### In-flight calls (crash in the middle of an agent call)

- For a new session the factory generates the UUID itself, writes
  `{run, node, round, session_id, started_at}` to a `calls` table (outside LangGraph state), and
  only then starts the CLI with `--session-id <uuid>`. So no window exists where a call runs
  without a row. For a resumed session the row is written before starting with `--resume <id>`.
  After the call the adapter checks that a new session's first stream-json event carries the
  requested id (every event carries it), and stores the id the `result` reports (spikes 1, 3).
  The check runs after the process ends; a wrong id only means a CLI that ignored `--session-id`.
- The agent process runs in its own process group, and its pid goes on the `calls` row. A killed
  flow process leaves its children running (spike 16), and so does the agent's own shell child
  when only `claude` is killed. So when `resume` or `respond` claims a run, the engine marks the
  run's unfinished calls `interrupted` and kills each leftover's **process group**. If the pid is
  alive it must be our agent, not a reused pid: a group leader whose command names `claude` and
  that started between 2 s before and 30 s after the call's start (`ps -o etime=` has whole
  seconds; the 30 s cover writing and, in sbx, copying the call's files), so a `claude` started
  later (an interactive session after the crash) is left alone. If the pid is gone, its group (the
  agent's children) is killed anyway: a group id cannot be reused while the group exists.
- Killing the host `sbx exec` process (TERM or KILL) does **not** stop the command inside the
  sandbox. So the executor tags every `sbx exec` (`-e FLOOP_TAG=<uuid>`) and kills, inside the
  sandbox and as root, every process whose environment carries the tag (children inherit it).
  The tag goes on the `calls` row (`kill_ref`), so the engine's claim kills a leftover agent
  inside the sandbox too. After every agent call (also a normal end) the call's tagged processes
  are killed, so nothing the agent started in the background lives on in the reused sandbox.
  Limits: a process started with a reset environment (`sudo`, `env -i`, a container) loses the
  tag and escapes the kill (checked: the stock template's sudoers has `env_reset` and does not
  keep the tag, spike 27); and the kill helper (30 s timeout, never raises) can fail, which
  leaves the agent running until the sandbox stops (the failure is printed on stderr: `floop:
  could not kill …`). Killing every non-infrastructure process instead is not done: parallel
  calls and commands share a sandbox, and the escape it would close is not the only one (see the
  sbx limits in §8). The agent is root in its sandbox, so the sandbox boundary, not the kill, is
  what contains it.
- Ctrl-C during a call kills the agent's process group (it is not in the terminal's foreground
  group, so it never sees the SIGINT itself) and marks the call `interrupted`. `floop sleep`
  does the same from the run's own process, then compacts the session (§6 "Sleep and wake").
- When a node reruns, the agent helper looks at the role's calls in that node and round, newest
  first, skipping interrupted continuations that never did anything (no event besides `init`);
  if it reaches an interrupted call that did real work, it **continues that session** (`--resume`, spike: a session
  killed mid-call resumes with its id and context) with "You were interrupted before you
  finished. Check the current state of your work (for example `git status`), then finish the task
  from your earlier instructions." instead of the flow's prompt. A finished call, or none with
  real work, means the flow's call starts normally. Limit: the rule assumes one call of a role
  per node and round; a node that calls the same role twice in one round should pass different
  `round` labels.
- The worktree is never reset automatically. Leftover edits are kept and the agent is told.
- Deterministic nodes are safe to rerun (a commit step first checks whether its commit exists;
  a killed step may rewrite its artifacts, §4).
- The raw stream-json of each call is written to `runs/<run>/calls/NNN-<node>[-r<round>].jsonl`
  (NNN = the call's number in the run), stderr next to it as `.stderr`, and the generated config
  files in `.config/`. The DB keeps one small row per call (`calls`: node, round, role, kind
  (`call` | `compact`), session id, resumed, pid, times, status (`running`, `done`, `failed`,
  `interrupted`), exit code, cost, turns, permission denials, error, context tokens, last
  activity, cwd and workspace). This gives
  the per-agent trace view (`show <run> --call N`).
- A call fails (`AgentError`, row `failed`, the step fails) when the CLI exits non-zero (the
  error holds the stderr tail), there is no `result` event, `is_error` is true, or a new
  session's first event carries a different session id.

## 8. Executors and isolation

### Two layers

- **Executor / sandbox (hard boundary):** which host folders exist, the network policy, its own
  `$HOME` and `~/.claude`. Survives a misbehaving agent. Everything security-related goes here.
- **Agent profile (soft boundary, enforced by the agent CLI):** tools, MCP, skills, hooks. Role
  discipline, not security.

### Executor interface

```python
class Executor(Protocol):
    agent_home: Path            # $HOME as the agent sees it
    def ensure_ready(self) -> None: ...
    def run(self, argv, cwd, env=None, stdin=None, timeout=None) -> Completed: ...
    def spawn(self, argv, cwd, stderr_path, env=None, stdin_path=None) -> Popen: ...
    def kill(self, proc) -> None: ...          # a spawned command and all it started
    def kill_ref(self, proc) -> dict | None: ...  # what kill_leftover() needs after a crash
    def stage(self, folder, name) -> Path: ...    # per-call files, outside the workspace
```

- An executor is bound to a **workspace**: the host folder it mounts. Commands run in it or
  below (`cwd` outside it is an error). Flows pass it: `ctx.executor(isolation, workspace)`,
  `ctx.agent.run(..., workspace=)` (default: `cwd`). implement-review uses the project, because
  a worktree needs the project's `.git`. A workspace that is `$HOME` or above it (`/`,
  `/Users`), that contains the factory home, or that is inside it (other runs' artifacts and
  call configs), is refused.
- **floop's own code is never writable by agents.** That code is every `.floop/` folder the walk from the
  workspace finds (project flows and the personal choices file), the `.floop/` of each trusted
  project (for a workspace above a project), each general flow folder (resolved: a link into a
  repo hides its target), the floop package folder (`Path(floop.__file__).parent`) and `sys.prefix` (the Python environment
  floop runs in): the host imports and runs it unsandboxed (`list`, `tui`, `resume`), and the
  flow hash does not cover all of it. A read-write sbx sandbox whose workspace contains any of
  them mounts it read-only at the same path (outermost paths only, after the protected `.git`
  paths, before `mounts_readonly`); they are part of the sandbox name, like `mounts_readonly`.
  This is what dogfooding needs: the floop repo is a read-write project that holds `.floop/flows/`,
  `src/floop` (installed `--editable`) and `.venv`, while agents work in
  `<project>/.worktrees/<run>`, which is none of these. `local` cannot make anything read-only,
  so it refuses such a workspace (`ExecutorError`: use an sbx isolation profile), like it
  refuses `hidden`. Every project with a `.floop/` holds floop code, so it needs an sbx profile. Tests are not affected: their workspaces are temp folders. A workspace that
  *is* such a path or is inside one is refused too (`local`, and sbx read-write).
- `run` captures output (tests, git) and also streams it: stdout and stderr are read in two
  threads, line by line, into the log file of the command (below) as they arrive, so a 15-minute
  test run can be followed with `tail -f`. `Completed` still returns both complete and separate.
  `spawn` is the streaming form for agent calls: stdin from
  a file (or empty), stdout a text pipe read line by line, stderr to a file, own process group.
- **Command records.** `executor_for(config, isolation, workspace, commands=None)` takes an
  optional `CommandLog` (`command_log.py`); `FlowContext.executor` and `AgentRunner._prepare` pass
  one for the run. With it, every `run` (local and sbx) gets a row in the `commands` table
  (`run_id, seq, node, task_id, argv, cwd, started_at, ended_at, status, exit_code, log`; `seq`
  from 1 per run) and a log `runs/<run>/commands/NNN-<node>.log` holding stdout and stderr in
  arrival order, flushed per line. `argv` is the command as the caller gave it, not the
  `sbx exec` wrapper. The sbx executor also records its own `sbx create`, the git identity sync
  (`sbx exec … git config`), and `stage`'s `mkdir` and `sbx cp`; not the queries (`sbx ls`,
  `sbx secret ls`) nor the kill helper. `spawn` is not recorded: an agent call has its `calls`
  row and stream. Status: `running`, `done` (any exit code), `timed out`, `interrupted` (Ctrl-C,
  a sleep, or any other exception). The node and task id come from LangGraph's `get_config()` (`-` and no
  task id outside a node); each command opens its own DB connection, so parallel branches
  record at once. A resume or respond claim closes a dead process's open command rows as
  `interrupted`. Without a `CommandLog` (tests, `delete`'s sandbox removal) nothing is recorded.
- `ctx.executor()` calls `ensure_ready()`, like the agent runner does before each call.
- `run` always has a timeout (seconds; `None` means the executor's default from
  `command_timeout_min` in `config.toml`, 10 min when unset). A flow can pass its own per command
  but cannot switch it off. The command runs in its own process group, and on timeout the whole
  group is killed (Maven forks a JVM that would otherwise keep running and holding the output
  pipe); the step fails with `<cmd> timed out after N min` and the run can be resumed. `spawn`
  (agent calls) has no timeout.
- `local`: plain subprocess with the host env. No isolation. For debugging the factory.
- `sbx`: `sbx exec -w <cwd> -e FLOOP_TAG=<uuid> [-e K=V] [-i] <name> -- argv…`. Docker Sandboxes
  microVM (Debian, user `agent` with passwordless sudo, inside the VM only); mounts the
  workspace; the global sbx network policy applies. Exit codes pass through; sbx's own failures
  are 125 (no such sandbox, could not run) and 127 (command not found), and 125 is reported as an
  executor error. `sbx exec` starts a stopped sandbox by itself (about 1.4 s; 0.1 s when
  running), so `ensure_ready` only creates a missing sandbox (spike 12). sbx does not read flags
  after the sandbox name; the `--` makes that explicit (spike 27).
- Sandbox name: `floop-<workspace folder name>-<hash>-<isolation name>`, the hash over workspace
  path, isolation name, mount, template, `mounts_readonly`, `hidden` and the floop code it
  mounts read-only (above): profiles whose readable
  names collide never share a sandbox, and a changed template, read-only mount or hidden path gets a fresh one (the old one is removed by `floop delete`, see its section). `ensure_ready`
  checks the global `anthropic` secret, then runs `sbx create --skills off [-t <template>]
  claude <workspace>` if the sandbox is missing (`--skills off`: otherwise sbx mounts its shared
  skills store into the agent's `~/.claude/skills`). An existing sandbox must have exactly the
  mounts we would create (`sbx ls --json`), otherwise the run fails telling you to `sbx rm` it.
  A sandbox made before `.git` protection (below) has other mounts and must be `sbx rm`'d once.
  Read-write sandboxes also mount `<workspace>/.git` again, read-write, at its own path
  (`pinned_git_dir`), then `<workspace>/.git/hooks` and `<workspace>/.git/config` read-only
  (`protected_git_paths`; only when `.git` is a folder, a missing `hooks` is created first;
  spikes 22, 27). Why: the host user's own git would otherwise run what an agent wrote there
  (hooks, `core.fsmonitor`, `core.hooksPath`, aliases, filter drivers) at their next `git
  checkout` or `git commit`. The `.git` mount is needed because a mount point cannot be renamed:
  without it, an agent could `mv .git` away (protected mounts and all) and put a `.git` with its
  own hooks and config in its place (spike 27; it holds for root, also after unmounting). Normal
  git work in the sandbox is unaffected. **`.git/commondir`**: in a main repository it
  redirects git to another folder's config and hooks (git 2.54, spike 27), and `.git` must stay
  writable. A read-only mask over the missing file is not possible: sbx creates an empty file on
  the host for it, and an empty `commondir` breaks every git command. So `ensure_ready` refuses
  a workspace whose `.git/commondir` exists (`check_no_commondir`, `ExecutorError`), on every
  call, also for a sandbox that is ready: the call after a planting agent fails, before floop's
  own host git (`host_git_config`) runs. Host code that runs git in the main checkout should
  call `check_no_commondir` first. Not covered: the user's own git at the terminal between an
  agent call and the next check; other files under `.git` (`info/attributes`, `info/exclude`,
  `worktrees/<name>/*`, `modules/<name>/*` of submodules, refs) stay writable. Attributes can
  only name filter drivers, which must be defined in the (protected) config; `config.worktree`
  is only read when `extensions.worktreeConfig` is set in it. Git run on the host inside a
  linked worktree (`.worktrees/<run>`) is never safe: its `.git` file, and the `commondir` and
  `gitdir` it leads to, are all agent-writable. A workspace whose `.git` is a file (linked
  worktree, submodule) gets no extra mounts: its git folder is outside the workspace and not
  mounted. A sandbox made before a change of these mounts has other mounts and must be
  `sbx rm`'d once.
  Ready sandboxes are cached per process.
- **A parent folder of repos** (Acme, Trellis: a folder holding several repos, not a repo
  itself) gets a **read-only** sandbox only, for the agents that read across repos. A writing
  agent works in one repo, in that repo's own sandbox (its template, its `.git` protection). So a
  read-write sandbox on a workspace that holds other repos is refused (`ExecutorError` naming
  them: give each repo its own project; a folder of repos gets a read-only sandbox): their
  `.git` would not be protected. Other repos are `.git` folders (not files, not symlinks) up to
  three folders below the workspace (`nested_git_dirs`: a folder of repos, a vendored repo),
  without looking into `.git`, `.worktrees`, `node_modules`, `.venv` or `target`, and without
  following symlinks. The check runs when the sandbox is first made ready in a process. Three generic settings
  of the `[project."<path>"]` table (below) give a repo sandbox what it needs from outside:
  `mounts_readonly`, `add_dirs`, `hidden`.
- Commits happen in the sandbox, so on its first use in each floop process
  `ensure_ready` sets `git config --global user.name/user.email` in the sandbox to the host
  user's identity for that workspace: `git -C <workspace> config --global --includes`, so
  `includeIf "gitdir:…"` identities apply but the repo's own config (which an agent can write)
  does not. A failed attempt or a changed identity heals on the next run. A value the host lacks
  is left unset; a commit then fails with git's own message.
- **Templates are per project**, so a project gets only the toolchain it needs. `config.toml`
  `[project."<path>"] template = "<tag>"`; a project without a table uses the stock sbx `claude`
  image (Debian, git, Python 3, `uv`; a sandbox in about 25 s), which is all a Python project
  needs. `just sbx-template java` builds `floop-java:latest`: the stock image + JDK 25 +
  Maven + Java's CA store (without `update-ca-certificates -f` Maven cannot download through the
  sbx proxy) + a Maven cache warmed on the committed `demo/` (`git archive HEAD demo`: agents can
  write the working tree, and every sandbox from the template shares the cache); a sandbox from
  it takes about 10 s (installing
  JDK + Maven per sandbox took 3:45). Other stacks get their own `sbx-template <stack>` when a
  project needs one; a user's own stack uses `sbx-template custom <script> <tag>` (the script runs
  as root in the stock image). Any image name works in `template`. Rebuild a template to update
  it. A template is a sandbox setting, so it is chosen in `config.toml`, never by the repo.
- `stage` for sbx: `sbx cp` the call's generated config folder to
  `/home/agent/floop-call/<run>-<call>-<random>/`, a fresh folder per call. The random part matters:
  the agent is root in its sandbox and could otherwise create the folder ahead of time, and
  `sbx cp` would copy into it, next to a planted `settings.json`.
- **Limit of a reused sandbox (sbx limits).** A sandbox is reused across calls and runs of its
  (workspace, isolation profile), and its file system outside the mounts persists. The agent is
  root there (passwordless `sudo`), and even without `sudo` it owns the `claude` it is started
  with (`/home/agent/.local/bin/claude` and the version folder it links to belong to `agent`;
  spike 27). So an agent can change what a later call in the same sandbox runs: replace
  `claude`, or leave a process that escaped the tag kill. A fresh staged config does not
  prevent that. What it cannot change: anything on the host outside its mounts, the read-only
  mounts, or the host-side settings of the next call. Treat calls that share a sandbox as one
  trust domain; a role that must not be influenced by another role's agent needs another
  isolation profile (another sandbox). Removing the sandbox (`sbx rm`, `floop delete`) resets
  it.
- sbx login: one global `anthropic` service secret (`sbx secret`) serves all sandboxes. Inside, the
  token is a placeholder that the sbx proxy swaps for the real one, so agents cannot read it. No
  `/login` per sandbox; `ensure_ready` checks that the secret exists (spike 10).
- `docker` (later; required for WSL, where sbx is not documented to run, spike 13):
  `docker exec …`.
- **Executors mount the project at the same absolute path**, so no path translation exists anywhere
  (confirmed for sbx, spike 14). The sandbox's `$HOME` is not the host's (`/home/agent` in sbx),
  so per-call files go to a sandbox-side path such as `/home/agent/floop-call/<call>/`.
- **Everything that executes project code goes through the executor**: agent calls, tests, and git
  commands (an agent can write `.git/hooks/*` or `core.fsmonitor`; host git would run them). When
  the host must run git itself, it uses `git -c core.hooksPath=/dev/null -c core.fsmonitor=false -c commit.gpgsign=false -c
  tag.gpgsign=false`. Signing is off because stdin is closed and gpg cannot ask for a passphrase;
  a user who needs signed commits signs when merging the PR. These settings live in one place, `floop.git.GIT_SAFETY` (as flags: `SAFE_GIT`); `run_git`,
  `host_git_config` and host tools use it. `floop.git.run_git(executor, cwd, *args)` always adds
  all four, also inside an executor. The shell scripts (`demo_reset.sh`, `sbx_template.sh`) repeat
  the first two flags.
- Deterministic steps get their executor with `ctx.executor("<isolation name>", workspace)`, mapped by
  `config.toml` exactly like agent profiles; a flow never picks an executor itself.
- Claude Code's own sandbox (Seatbelt on macOS, bubblewrap on Linux) is an **adapter option**, not
  an executor; it can combine with any executor.

### Trusted host tools

A flow step that must use the user's own logins (`gh`, `acli`, `git push`) cannot run in a sandbox.
`ctx.host_tool(argv, cwd, stdin=None, env=None, timeout=None) -> Completed` runs such a tool on
the host. It is not for project code: builds, tests and scripts of the repo go through an executor.

- **Allowed** only when `argv[0]` is exactly one of `host_tools` in `config.toml` (default: none),
  otherwise `ExecutorError` ("`curl` is not a host tool; host_tools in config.toml lists: ..."),
  before anything runs. `host_tools` holds bare names (no `/`).
- **Resolved** with `shutil.which` over `PATH` with relative entries (`.`, empty) dropped, and
  also entries inside any `[project]` path of `config.toml` or inside `cwd` (unless `cwd` is
  `$HOME` or above; direnv or mise add `<repo>/bin` or `node_modules/.bin`), so a file an agent
  wrote into a project is never the tool.
  The absolute path runs.
- **Environment:** the host's (logins, `SSH_AUTH_SOCK`), plus the caller's `env`, plus git safety
  that nothing overrides (`GIT_CONFIG_COUNT`, `GIT_CONFIG_KEY_n`/`VALUE_n`: `core.hooksPath=/dev/null`,
  `core.fsmonitor=false`, `commit.gpgsign=false`, `tag.gpgsign=false`), so a git that `gh` or
  `git` starts runs no repo hook or fsmonitor and never signs. The
  project's `[project] env` is not added.
- **`git fetch`** goes through `floop.git.host_fetch(ctx.host_tool, project, *args)`, with the same
  safety as `host_push` (below).
- **`git push`** goes through `floop.git.host_push(ctx.host_tool, project, *args)` (for example
  `host_push(ctx.host_tool, project, "-u", "origin", branch)`); all other git stays on the
  executor. Never `ctx.host_tool(["git", "push", ...], cwd=worktree)`: a worktree's `.git` file
  and the `commondir` it leads to are agent-writable and decide which config git reads, and
  that config can set the ssh program, a credential helper, `url.*.insteadOf` or an `ext::`
  remote, all run on the host with your logins. `host_push`:
  - runs `git --git-dir=<project>/.git push <args>` with cwd `<project>`, so no worktree is read;
    the remote name resolves in `<project>/.git/config`, which read-write sandboxes mount
    read-only;
  - refuses (`GitError`, before anything runs) when `<project>/.git` is not a folder (or is a
    link) or `<project>/.git/commondir` exists;
  - adds `-c` flags (`PUSH_SAFETY`): `protocol.allow=never` with only `https` and `ssh` allowed,
    and `file`, `ext` and `fd` named `never` too (a `protocol.<name>.allow` in a config file
    beats `-c protocol.allow=never`, tested with git 2.54), `core.sshCommand=ssh`,
    `core.askPass=` (empty: no repo-chosen password program);
  - credential helpers: `-c credential.helper=` empties the helper list of every scope (system,
    global, repo, and the `credential.<url>.helper` ones too, tested), then each
    `credential.helper` / `credential.<url>.helper` entry of the user's **global** config
    (`git config --global --includes`, in order, resets included) is added back with `-c`. So
    `gh auth setup-git` (which writes `credential.https://github.com.helper`) keeps working, and
    the repo's helpers never run. A helper set only in the system config (Xcode's
    `osxkeychain`) is not used: set it in `~/.gitconfig`. `GIT_CONFIG_NOSYSTEM` is not needed:
    the system config is not agent-writable, and the reset already drops its helpers.
  - `git` must be in `host_tools`; the push is recorded like any host tool.
- **cwd:** any existing absolute folder; not bound to a workspace.
- **Run** by `run_captured`: own process group, streamed output, killed by Ctrl-C, a sleep or the
  `timeout` (default `command_timeout_min`; `ExecutorTimeout`). A non-zero exit is returned.
- **Recorded** like executor commands (a `commands` row and log), with `where = host` (executor
  commands record the sandbox name or `local`); `show` prints `host` before the argv.
- **No secrets in argv:** argv and output are logged as they are. The tools read their own login.
- Only available during a run (`ValueError` when the graph is only drawn).

### Isolation profiles

- A role's profile names an isolation profile (`isolation = "workspace-readonly"`).
  `~/.floop/config.toml` maps the name to a concrete executor per machine:

  ```toml
  min_executor = "sbx"    # refuse anything that resolves to "local" (top level, before the tables)

  [isolation.workspace-readwrite]
  executor = "sbx"        # on WSL: "docker" (later)

  [isolation.workspace-readonly]
  executor = "sbx"
  mount    = "readonly"

  [project."~/scratch/floop-demo"]          # a Java project
  template = "floop-java:latest"
  env = { UV_PROJECT_ENVIRONMENT = ".venv-sbx" }   # variables for every command of the project

  [project."~/Repos/Acme/acme-bff"]   # one repo of a folder of repos
  template = "floop-java:latest"
  mounts_readonly = ["~/.m2/repository", "~/Repos/Acme/CLAUDE.md", "~/Repos/Acme/.claude",
                     "~/Repos/Acme/acme-lib"]
  add_dirs = ["~/Repos/Acme"]
  hidden = [".env"]

  [project."~/Repos/Acme"]                # the parent: used with a readonly profile only
  template = "floop-java:latest"
  add_dirs = ["~/Repos/Acme"]
  ```

- Project keys for what a sandbox sees (settings repeat per repo; inheriting them from a parent
  table is left for later):
  - `mounts_readonly`: list of absolute or `~` paths outside the project, mounted read-only at
    the same path, in the order given, after the workspace and the protected `.git` paths (for
    `mount = "readonly"`, after `<workspace>:ro`). Files or folders; a folder is live (a worktree
    created on the host later is visible). Each must exist when the sandbox is created
    (`ExecutorError` naming it). Config errors: `/`, `$HOME` or above, the floop home or a path
    containing or inside it, a path containing the project or inside it. No effect on `local`.
  - `add_dirs`: list of absolute or `~` folders, passed as `--add-dir <path>` on every agent call
    of the project, on both executors (the extra directories of a call are an executor decision,
    never a flow's; Claude Code loads `<parent>/.claude/skills` only that way). In a sandbox an
    added folder shows only what is mounted, so each entry must be the project, a folder above
    it, or contain a `mounts_readonly` path, else a config error. Not part of the sandbox name.
  - `hidden`: list of paths, each relative to the project (no `..`, not `.`) or absolute inside
    a `mounts_readonly` path. Each must exist when the sandbox is created (a mask over a
    missing path would create it on the host). A file is masked by
    `<floop home>/masks/empty-file`, a folder by `<floop home>/masks/empty-dir` (never written
    to), mounted `<mask>:<path>:ro` after every other mount: the agent reads it empty and cannot
    write it, in both mount modes. Exact paths, no globs: mounts are fixed at creation. A project
    with `hidden` on the `local` executor is refused, since local cannot hide anything.
    `expected_mounts` and the sandbox name include the masks.
- Keys: `executor` (`local` | `sbx`), `mount` (`readwrite`, default, | `readonly`; sbx only:
  `local` cannot make anything read-only, so `readonly` on `local` is a config error). A
  `[project."<path>"]` table (absolute or `~` path) has `template`, `env` and the three keys above; it applies to the
  workspace that is the same folder (symlinks and, on macOS, letter case do not matter). Two
  tables for one folder are a config error. `env` is a table of string to string: keys are valid
  variable names and not `FLOOP_*` (the factory's own, e.g. `FLOOP_TAG`); anything else is a config
  error. Like every security-relevant setting it comes only from config.toml. Every command an
  executor runs for the workspace (agent calls, tests, git) gets it; the factory knows nothing
  about the variables, and a relative value is resolved by the program that reads it, against the
  command's cwd (e.g. `UV_PROJECT_ENVIRONMENT = ".venv-sbx"` keeps the sandbox's Linux venv apart
  from the host's). Precedence, lowest first: host environment (local only), the project's `env`,
  the `env` the caller passes to `run`/`spawn`, and for sbx `FLOOP_TAG`. The sandbox name does not
  depend on `env`. `env` never holds secrets: it is plain text in config.toml and its values
  are on the `sbx exec` command line, visible in `ps`. Secrets for project commands are not
  properly handled yet. Network rules per profile are not there yet (issue #13); every sandbox
  follows the global sbx policy.

- `mount = "readonly"` in sbx: the primary workspace cannot be `:ro`, so the sandbox gets an empty
  read-write scratch folder as its primary workspace and the project as an extra `:ro` mount at the
  same path. git and `claude -p` work there; writes fail (spike 11). Not tested yet: sbx can also
  make a single file `:ro` inside a read-write workspace, which could protect `.git/hooks` and
  `.git/config` in read-write sandboxes.

- Any other executor is a config error (exit 2). An isolation table with an unknown key is an
  error too, so a typo can never silently drop isolation.
- One sandbox per **(project, isolation profile)**, created when first needed and reused.
  Not per call (too slow).
- Unknown isolation name, or an executor below `min_executor` (`local` < `sbx`) → the run
  refuses to start: every agent profile is checked at start. A deterministic step's isolation
  name is only known when the step asks for it, so that step fails instead.

## 9. Configuration

- The factory home is `~/.floop/`, or `$FLOOP_HOME` when set (tests use this to get a
  throwaway home). `trusted.json` in it records the trusted projects (§4).
- `command_timeout_min = <minutes>` (optional, default 10): see §8.
- `allow_any_shell_on_local = true` (optional, default false): see §10 Profiles.
- `compact_above_tokens` (default 150 000) and `compact_before_gate_above_tokens` (default
  50 000): see §7 Compaction.
- `host_tools = ["gh", "git"]` (optional, default `[]`): bare names of the trusted tools
  `ctx.host_tool` may run on the host; see §8.
- `min_executor` (default `local`) and `[isolation.<name>]` tables: see §8.
- `model_override = "<model>"` (optional) makes every agent call use that model instead of its
  profile's. Tests set it to `haiku`; real runs leave it out.
- Everything in the factory home (`config.toml`, `factory.db`, `runs/`). Nothing security-related
  in a project or a flow.
- **`config.toml` is written by the user, never by floop.** `just setup` (`scripts/setup.sh`, the
  first step after cloning, safe to rerun) checks tools and logins, runs `uv sync` and loads the
  file with `load_config`. When the file is missing it prints `docs/setup-agent.md` (what to ask
  the user, the safe defaults) and stops; a generated starting config would put security settings
  in place without the user deciding them. With a valid file it runs `floop list` and a `toy` run
  (no LLM, no sandbox), then deletes that run.
- Paths via `pathlib` / `Path.home()` only. Nothing macOS-only on the host side.
- On WSL, warn when a project is under `/mnt/c/…` (slow git, odd permissions).

### Storage layout

```
~/.floop/
  config.toml
  factory.db                     # runs, steps, calls (1 row per agent call), commands (1 row
                                 # per executor command), LangGraph checkpoints
  graphs/<flow>.html             # written by `graph --open` (the TUI's `g`: graphs/<run>.html)
  graphs/mermaid.min.js          # the vendored mermaid.js the pages load, written once
  sandboxes/<sandbox>/           # empty primary workspace of a readonly sbx sandbox (the project
                                 # is mounted read-only next to it); the only home folder mounted
  runs/<run-id>/
    calls/003-implement-r2.jsonl # raw stream-json of one agent call
    calls/003-implement-r2.stderr
    calls/003-implement-r2.config/ # generated settings.json, mcp.json, plugin/skills
    calls/003-implement-r2.prompt.md # the rendered prompt
    commands/003-verify.log      # live stdout+stderr of one executor command (row in `commands`)
    artifacts/…                  # flow-registered, write-once files
    run.log                      # stdout+stderr of detached processes (`--detach`), appended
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
    route: approve OR round limit reached → compact → render review.md → human check (gate)
           else → implement
human check: approve → done | reject + note → implement | abort → stop
```

- Args: `--project`, `--plan`, `--key`, `--test-cmd` (required; the flow assumes no stack, e.g.
  `mvn -B -q test` or `uv run pytest -m unit`), `--test-timeout-min` (default 15), `--base`
  (default `main`), `--max-rounds` (default 3). The implementer's prompt names the test command.
- Max 3 rounds. After a human reject the round counter continues but the limit resets (3 more
  rounds).
- `--project` must be the top level of a git repository; `--project` and `--plan` are stored as
  absolute paths. `--key` may only hold letters, digits, `.`, `_` and `-`; `--max-rounds` ≥ 1.
- Branch `floop/<KEY>-<run id without the flow name>`, created from `--base` (an existing branch of
  that name is an error). Setup adds the worktree folder to the project's `.git/info/exclude`
  (appended through the executor, since `.git/info` is agent-writable; a symlinked exclude file
  is refused) if
  it is not ignored, and reuses an existing worktree when it reruns, but only if that folder is
  really the worktree on the expected branch (a plain folder would make git fall back to the main
  checkout).
- Diffs use `--no-ext-diff --no-textconv`, so repo config cannot run code through diff drivers.
- The implementer calls use `compact="auto"`; the `compact` node before `render` (also on the
  blocked path) runs `compact_before_gate` on the implementer session.
- verify runs `sh -c <test-cmd>` through the executor and writes `test-rN.txt` (output and exit
  code); a failing test run still goes to review. `--test-timeout-min` (default 15) bounds it; a
  timeout fails the step. commit stages everything (`git add -A`, so
  build output that is not gitignored gets committed too) and commits `<KEY>: round N`; no
  changes → no commit; a rerun finds an existing commit with that message.
- The implementer gets the plan only in its first (new) session. The reviewer gets the plan, the
  diff (inline up to 60 000 characters; the full diff is `diff-rN.patch`), the test command, the
  test result with the output (all of it up to 20 000 characters, else the first quarter and the
  rest from the end around a "characters left out" line), and the ledger. Its prompt has a Tests checklist: planned
  tests exist, are meaningful and are run by the test command; warnings in the output are findings.
- approve → `finish` commits anything left uncommitted (an approved blocked round) as that
  round's commit, removes the worktree and keeps the branch (if removal fails the worktree is
  kept). abort → END, keeping branch and worktree for inspection.
- Profiles: implementer `Read Edit Write Bash` (any shell command: in sbx the sandbox is the
  boundary), denying `git commit/push/reset/checkout/switch/rebase/stash` and the web (role
  discipline, not security: `git -C . commit` gets past a prefix deny; the flow commits). The
  factory refuses a profile that allows any shell command on the `local` executor (this
  machine) unless `config.toml` sets `allow_any_shell_on_local = true` (tests do). "Any shell
  command" means `Bash`, `Bash(*)`-like patterns, permission mode `bypassPermissions` or `auto`,
  or the same in the profile's settings file. It is a guard against accidents, not a sandbox:
  `Bash(python:*)` is just as wide and is not caught; and the project's own
  `.claude/settings.json` (loaded as project context, §7) can widen permissions too. Reviewer `Read Bash`
  (a shell to search the code; Claude Code has no Glob or Grep tool) in a read-only sandbox,
  denying edits and the web.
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
- Ids are `F1, F2, …`. Implementer responses apply only to `open` findings. Reviewer updates:
  `accept` (rejected → accepted), `dispute` (rejected → disputed), `reopen` (fixed → open); any
  other combination is ignored. Accepted and disputed are frozen.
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
- **E2E (`-m e2e`)**: `floop run implement-review` against a tiny scratch repo on Haiku
  (local executor), to the gate, then `respond`.
- **Slow (`-m slow`)**: the Haiku durability e2e tests (kill -9 / Ctrl-C during a call, then
  `resume`), about a minute each.
- **Sbx (`-m sbx`)**: real Docker Sandboxes from the stock image (the demo e2e maps its
  project to the `floop-java` template; `FF_TEST_SBX_TEMPLATE` overrides it): the executor, an agent that cannot read outside its
  project, kill -9 + resume killing the agent inside the sandbox. Tests only remove sandboxes
  that mount their own temp folders. `just e2e-tests` runs slow + sbx (about 3 min).
- **Demo (`-m demo`, `just e2e-demo`)**: implement-review on a fresh copy of `demo/` in sbx on
  Haiku: to the gate, reject with a note, approve.
- Slow, sbx and demo tests are excluded from the default run (`addopts` has
  `-m "not demo and not slow and not sbx"`).
- Scenarios like "revise twice, then approve" are covered by unit tests on the route functions and
  the ledger, not by a scripted fake agent.

## 12. Tech stack

Python 3.12+ (`uv python pin`), `uv` with a committed lockfile, LangGraph +
`langgraph-checkpoint-sqlite` pinned exactly, Textual pinned exactly (`floop tui`), `typer`, `pydantic` v2, `tomllib`, `pytest` with
markers, `ruff`, `just`.
