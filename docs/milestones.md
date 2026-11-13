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

## 6. Parallel steps, parent context, project test commands (to refine and confirm)

**Status: a first outline (2026-11-13). Still to be refined and confirmed with Razvan before
work starts.**

Goal: the factory pieces a multi-repo flow needs. The multi-repo work itself is a separate flow
(below), not part of the factory: Razvan (2026-11-13) wants flow-factory to run from a parent
folder like `Trellis/` (11 git repos, mixed stacks, a shared `CLAUDE.md`, `.claude`, `.agents`,
not itself a repo) and change several repos in one run.

### Factory pieces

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

### The multi-repo flow (after this milestone)

- The plan names the repos and gives each its part.
- One implement-review loop per repo, in parallel: implementer, tests, reviewer, each repo in
  its own worktree, branch and sandbox (so its own template: Node for `console`, Python for
  `agents`).
- When every repo's loop is approved, a cross-repo reviewer reads all diffs together (APIs that
  no longer match, deploy order); its findings go back to the loops of the repos concerned.
- One human gate at the end, with every repo's result.

### Open

- Agents in different repos do not see each other's changes while they work; only the
  cross-repo reviewer catches a mismatch. Is that enough for Trellis tickets, or do repos that
  depend on each other need to see each other's work?
- Who picks the repos when the plan does not: the user at `run`, or the implementer.
- One verdict when one repo's tests fail (guess: the round fails, as for one repo today).
- Parent context: read-only mount or staged copy.
