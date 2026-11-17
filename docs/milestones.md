# flow-factory: milestones

Vertical slices. Each milestone runs end to end and is built test-first. A milestone is done
only when every "done when" check passes and the test output is clean.

## 0. Spikes

Throwaway scripts in `spikes/` (not part of the package). Record each result in `spikes.md`
(command, output, conclusion). Update `design.md` where a result changes a decision.

Done when: every row in `spikes.md` has a result.

## 1. Skeleton (no LLM)

`uv` project, `~/.flow-factory/config.toml` loading, SQLite, the CLI (`run`, `status`, `show`,
`respond`, `resume`, `graph`), flow discovery from `flow_paths` with `Args` → CLI options, and a
**toy flow with only deterministic steps, a loop and one gate**.

Done when:
- `flow-factory run toy …` runs to the gate and exits; `status` shows it waiting.
- `respond` with a valid answer continues it; an invalid answer is rejected with the schema error.
- Killing the process mid-flow (`kill -9`) and running `resume` continues from the last
  checkpoint; `status` showed it as dead before.
- A changed flow folder makes `resume` warn and require `--force`.
- `graph toy` prints Mermaid; `graph toy --open` opens a local HTML page with no network access.

## 2. Local executor + Claude adapter

`Executor` protocol + `local` executor. Claude adapter: profile → CLI flags, stream-json parsing,
the `calls` table and per-call `.jsonl`, optional `output_schema` with one retry, session
new/resume.

Done when:
- One real Haiku call with a schema returns a validated object; its row and `.jsonl` exist.
- A profile setting the adapter cannot honour makes the call refuse to run.
- `show <run>` lists the call; `show <run> --call N` prints its trace.

## 3. `implement-review` flow (on `local`)

The flow from `design.md` §10: setup, implement, verify, commit, review, ledger, route, render,
human check.

Done when:
- Unit tests cover ledger rules and every route (approve, round limit, reject resets the limit,
  blocked).
- A real run on the demo project (`just demo-reset`, Haiku) reaches the human check with a
  `review-r*.md`.
- `respond --set decision=reject --set note=…` sends it back with the note; `approve` ends it with
  the branch kept.

## 3.5. Agent activity + command timeouts

The running agent call records its last stream event; deterministic commands run through the
executor get a timeout. Agents get no timeout (budgets and turn limits are in `improvements.md`).

Done when:
- While an agent call runs, `status` and `show <run>` show its last activity (age + a short
  label such as `Bash: mvn -B -q test`); a dead run shows the last activity it had.
- A command through the executor that outlives its timeout is killed with its whole process group
  (a forked grandchild does not survive) and the step fails with "timed out after N min"; the run
  can be resumed.
- `config.toml` `command_timeout_min` sets the default (10 when unset); a flow can pass its own
  per command; `implement-review --test-timeout-min` sets the test command's.

## 4. Durability + compaction

Heartbeat and dead-run detection, resume of an in-flight agent call (continue its session),
idempotent deterministic steps, compaction (`never | always | auto`).

Done when:
- `kill -9` during an implement call, then `resume`, continues the same Claude session and the
  run completes without redoing finished rounds.
- `auto` compaction runs before a gate and the next resume uses the compacted session.
- A step killed after writing an artifact reruns on `resume` and overwrites that artifact with
  different content; a step that was not killed still cannot overwrite one.

## 5. sbx executor + isolation profiles

`sbx` executor, isolation profiles in config, one sandbox per (project, profile), `min_executor`
floor, per-call config files copied into the sandbox, git through the executor.

Done when:
- E2E: `implement-review` runs in sbx against the demo project to the gate and through
  `respond` (the sandbox needs JDK 25 + Maven).
- A run whose profile resolves below `min_executor` refuses to start.
- An agent in the sandbox cannot read a file outside the project (checked by a test).

## 5.1. Sandbox templates per project

A project's template comes from `config.toml` `[project."<path>"]`; other projects use the stock
image (Python + uv). Templates carry toolchains only; the git identity is synced in.

## 5.2. Dogfooding prep

`implement-review` stops assuming Java, so it can run on flow-factory itself.

Done when:
- The implementer may run any shell command except `git commit/push/reset/checkout` (the sandbox
  is the boundary). A profile that allows unrestricted `Bash` refuses to run on `local` unless
  `config.toml` sets `allow_any_shell_on_local = true`.
- `--test-cmd` is required (no Java default).
- flow-factory's unit tests pass in a sandbox from the stock image.

## Dogfooding

From here on, flow-factory runs in a sandbox on its own repo, taking items from
`improvements.md`.

## 6. A TUI to manage runs (to refine and confirm)

**Status: added by Razvan on 2026-11-16; on 2026-11-17 he split it from the web UI (now
milestone 8) and put it before the multi-repo flow. To be refined.**

Goal: manage everything without remembering run ids and commands, from the terminal.

- **A TUI** (`flow-factory ui`, a guess at the name) over the same SQLite state and run folders:
  the runs (running, waiting on you, failed, done), answering gates, following an agent's
  activity, opening artifacts and transcripts. No server and no background service: it is one
  more foreground command, reusing what `status`, `show`, `respond` and `delete` already do.
  Library: Textual is my suggestion (Python, and its headless test driver runs the real app).
- **Run aliases**: a short, readable name for a run (given at `run`, or made from the flow and
  `--key`), accepted wherever a run id is today and shown in `status`.
- **Detached runs**: `run --detach` runs in the background and logs to a file; the TUI is where
  you follow and answer them.

Aliases and `--detach` were in the combined UI milestone; keeping them here (not in the web UI)
is my call, as the TUI is where they are first needed.

## 7. A multi-repo flow: plan, implement, review (to refine and confirm)

**Status: redefined by Razvan on 2026-11-16. Still to be refined and confirmed with him before
work starts.**

Goal: figure out, then build, a flow for work that spans several repos under one parent folder,
like `Trellis/` (11 git repos, mixed stacks, a shared `CLAUDE.md`, `.claude`, `.agents`, not
itself a repo), in three stages: **plan, implement, review**. One run may change several repos.
The multi-repo work is a flow, not part of the factory; the factory gets only the generic
pieces the flow needs.

### The flow (first sketch)

- **Plan.** A planning agent reads the ticket and the parent folder and writes a plan that names
  the repos and gives each its part. A human gate approves the plan or sends it back with a
  note. The user may also name the repos at `run`.
- **Implement.** One implement-review loop per repo, in parallel: implementer, tests, reviewer,
  each repo in its own worktree, branch and sandbox (so its own template: Node for `console`,
  Python for `agents`).
- **Review.** When every repo's loop is approved, a cross-repo reviewer reads all diffs together
  (APIs that no longer match, deploy order); its findings go back to the loops of the repos
  concerned. One human gate at the end, with every repo's result.

### Factory pieces it needs

1. **Steps that run at the same time.** A flow may fan out (LangGraph `Send`) to several agent
   calls at once. The engine must handle it: call numbering, `status` activity, `show`, durable
   resume, and Ctrl-C / kill with several calls open (see `tmp/milestone-4-deferred.md`, parallel
   Ctrl-C). Tested with a toy flow that fans out.
2. **The parent's context for an agent working in one repo.** An agent works in its repo's
   worktree, so the parent's `CLAUDE.md`, `.claude` and `.agents` reach it another way (mounted
   read-only, or staged like the per-call config). Which one: to decide.
3. **Test commands from config.** `[project."<path>"] test_cmd = "..."` next to `template`, so
   runs need no `--test-cmd` (it stays as an override). For a parent folder, one script that is
   called once per changed repo, told which repo (argument and environment variable, its
   worktree as the working folder), and picks the right command.

### Improvement in this milestone: responses from files in the codebase

The flow also gathers a human's responses from files in the codebase, not only from `respond`,
ideally **deterministically** (a step that parses them, not an agent that reads them). My reading,
to confirm with Razvan: you answer by writing in the files themselves (notes in the plan or
review file, or marked comments in the code), and a deterministic step collects them into the
gate's answer. This takes over the "Answer gates from a file" item from `improvements.md`.

### Open

- Agents in different repos do not see each other's changes while they work; only the
  cross-repo reviewer catches a mismatch. Is that enough for Trellis tickets, or do repos that
  depend on each other need to see each other's work?
- Who picks the repos when neither the plan nor the user names them: the planner, or the
  implementer.
- One verdict when one repo's tests fail (guess: the round fails, as for one repo today).
- Parent context: read-only mount or staged copy.
- Responses from files: which files, and what marks a response (a heading, a comment tag, a
  fenced block), so that parsing them needs no agent.

## 8. A web UI to manage runs (to refine and confirm)

**Status: split from the TUI by Razvan on 2026-11-17. To be refined.**

Goal: the same management as the TUI in a browser, where rich content reads better: rendered
review markdown, side-by-side diffs, the run graph (mermaid is vendored), links to artifacts.
It needs a local server, which the design so far avoids ("no background service in v1"), so
that decision comes first: who may reach it (it can answer gates), and whether it is a
daemon or started on demand.

- Candidates from `improvements.md`: the daemon + web UI inbox, `show <run> --open` with the
  current node highlighted.
- Reuse the functions the CLI and the TUI call, so the web UI adds views, not logic.
