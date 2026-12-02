# floop: milestones

Vertical slices. Each milestone runs end to end and is built test-first. A milestone is done
only when every "done when" check passes and the test output is clean.

## 0. Spikes

Throwaway scripts in `spikes/` (not part of the package). Record each result in `spikes.md`
(command, output, conclusion). Update `design.md` where a result changes a decision.

Done when: every row in `spikes.md` has a result.

## 1. Skeleton (no LLM)

`uv` project, `~/.floop/config.toml` loading, SQLite, the CLI (`run`, `status`, `show`,
`respond`, `resume`, `graph`), flow discovery from `flow_paths` with `Args` → CLI options, and a
**toy flow with only deterministic steps, a loop and one gate**.

Done when:
- `floop run toy …` runs to the gate and exits; `status` shows it waiting.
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

`implement-review` stops assuming Java, so it can run on floop itself.

Done when:
- The implementer may run any shell command except `git commit/push/reset/checkout` (the sandbox
  is the boundary). A profile that allows unrestricted `Bash` refuses to run on `local` unless
  `config.toml` sets `allow_any_shell_on_local = true`.
- `--test-cmd` is required (no Java default).
- floop's unit tests pass in a sandbox from the stock image.

## Dogfooding

From here on, floop runs in a sandbox on its own repo, taking items from
`improvements.md`.

## 6. A TUI to manage runs

**Status: confirmed by Razvan on 2026-11-17, from the visual plan
`tmp/milestone-6-tui-visual-plan.html` (not committed; its decisions are below).**

Goal: manage everything without remembering run ids and commands, from the terminal.

### Decisions

- **`floop tui`** (Textual) is an interface only: it never runs a flow. It reads SQLite and the
  run folders, and answering, resuming and deleting start a **detached** floop command. Closing
  the TUI, or a bug in it, never touches a run. Starting a run stays on the command line (often
  an agent running `run --detach`).
- **Two screens.** The overview has two tabs, **Needs attention** (waiting, running, failed and
  dead runs, by status then oldest update, no age filter: a failed run stays until it is resumed
  or deleted) and **All runs** (filter, sort, search). Columns include created and updated times
  and "cost". Counts of waiting, running and failed runs are always in the title bar.
- **The run screen**: a navigable graph on the left, the selected node's tabs on the right
  (**trace, commands, state, files**; **gate** and **log** where they apply), switched with
  `←` and `→` (Razvan, 2026-11-18, also for the overview's tabs; `[`/`]` pick a node's round,
  first planned on the arrows). The graph is a compact list drawn by floop from LangGraph's nodes and edges (not
  its ASCII art): loops as a ↺ note, branches that run together as siblings, a marker per round,
  room for per-repo copies once milestone 7 records them. The cursor starts on the node that
  matters (running, the open gate, the failed one, or the last); `←`/`→` pick a node's round;
  empty tabs are greyed in place. A running node's tab follows live. An agent node's commands
  tab includes the agent's own shell commands, from its trace.
- **Answering a gate** is a lazygit-style popup on `a`, from anywhere on a waiting run's screen
  or its row in the overview. The form is built from the gate schema (choices as radio buttons,
  text as a box, `ctrl+e` for the editor); `enter` starts `floop respond <run> --detach --set …`
  with no second confirmation. Delete and resume confirmations use the same popup.
- **Run aliases**: `run --alias`, else a default a flow may derive from its args
  (implement-review: its key), else none (the run shows its id only). An alias that is taken refuses
  to start the run, with an error naming the run that has it (Razvan, after the visual plan's
  `-2` suffix). An alias is accepted wherever a run id is, and shown in `status`.
- **`--detach`** on `run`, `respond` and `resume`: prints the run id and returns at once; the
  run's output goes to a log in its run folder. Agent-friendly.
- **Command output is written as it comes**, for every command an Executor runs (local and sbx),
  tests included, to a log in the run folder.
- Textual, refreshing about once a second.
- **Not in this milestone**: starting a run from the TUI, desktop notifications (in
  `improvements.md`), the web UI (milestone 8) and charts, per-repo copies in the graph (the data
  comes with milestone 7).

### 6.1. Groundwork (no TUI)

Dogfooded with implement-review, like FF-1 to FF-10.

- `--detach` on `run`, `respond` and `resume`.
- Run aliases.
- Command logs written live for every Executor command, local and sbx.
- Per-node "state written", from LangGraph's checkpoint history (spike 23): the engine records the
  task id on `steps` and `calls`, `show` prints `wrote:` per step and `show --node/--round` the values.
- All of it visible through `status` and `show`.

Done when:
- `floop run <flow> … --detach` prints the run id and returns while the run goes on; `status`
  shows it running, then waiting or done; its output is in the run folder. `respond --detach`
  and `resume --detach` do the same.
- A run started without `--alias` gets its flow's default alias (implement-review: the key), or
  none; `--alias` overrides it; a taken alias refuses to start with an error
  naming the run that has it. `show`, `respond`, `resume` and `delete` accept
  the alias; `status` shows it.
- While a test command runs, its output grows in a log file in the run folder, through the local
  executor and through sbx.
- `show` tells, per step, which state keys it wrote, also for parallel branches and loops
  (release-notes, implement-review), and the command logs it produced.

### 6.2. The overview screen

`floop tui` with Textual: Needs attention / All runs, the summary strip, the title counts;
answer (the popup form), resume and delete from the list; refresh from SQLite about once a
second. First version built by Claude and checked with screenshots (the flow's reviewer cannot
see a TUI); follow-ups go through the flow. Tested with Textual's headless driver on the real
app.

Done (2026-11-18), as described in `design.md` §6 "The TUI". Choices made while building it:
a run without an alias shows its id without the flow name (the overview has no RUN column); RND is
the most times any node ran; TIME leaves gate waits out; the summary strip covers the All runs age
filter (7 days on Needs attention); `f` opens a filter popup, `s`/`S` sort; delete refuses a running
run. `enter` (open the run screen) comes with 6.3.

### 6.3. The run screen

The graph (loops, branches, rounds, room for per-repo copies); the tabs (trace, commands,
state, files, gate, log), following live; `g` opens the browser graph with the current node
highlighted. Built like 6.2: a first version by Claude, checked with screenshots, then
follow-ups through the flow.

Done (2026-11-18), as described in `design.md` §6 "The TUI". Choices made while building it: the
graph orders nodes after their forward predecessors (plain breadth-first put `finish` inside
implement-review's loop); a node that ran more than 8 times shows a count and its last 6 marks;
the commands tab's `enter` expands every command's output at once; tabs with nothing in them say
so rather than being greyed. Per-repo copies wait for milestone 7.

### 6.4. Sleep and wake

A safe stop for the end of the day (designed in `improvements.md` on 2026-11-17, built right
after the TUI): `floop sleep` stops every running run where it is, `floop wake` continues them;
`Z` and `W` in the TUI with a screen that follows the runs until "All runs asleep: safe to close
the lid".

Done (2026-11-18), as described in `design.md` §6 "Sleep and wake" and "The TUI". Choices made
while building it: the run's own process stops it, on a request in factory.db, so Ctrl-C of
`floop sleep` or quitting the TUI changes nothing; the process kills its child processes
directly (commands and agents in parallel branches too: LangGraph waits for worker threads before
an interrupt surfaces); a run that reached a gate or its end meanwhile keeps that status. Asleep
runs stay in Needs attention, and `r` / `floop resume` wake one (Razvan, 2026-11-18).

## 6.5. Publish and install

**Status: after milestone 7 (Razvan, 2026-11-26: floop stays on this Mac for the Acme flow,
so a remote and an easier install can wait). Details to settle before starting.**

1. **Push to a remote repo.** Until now floop lived only on this machine (branches merged into
   `main` locally, no MRs). Push `main` to a remote and work through it from then on.
2. **An easier install.** Today it is `git clone`, then `uv tool install --editable .` (see
   `setup.md`). Offer a one-line install for someone who only wants to use floop, for example
   `uv tool install git+<remote>` or a published package, plus a first-run check like
   `just setup` (checks tools and config; it never writes `~/.floop/config.toml`, see design.md §9).

Open: which remote (GitLab or GitHub, which group, private or not); which install path (from
git, a package index, or both); what a first run sets up (config, sbx templates).

## 7. Personal workflows: Acme and Trellis

**Status: Acme confirmed by Razvan on 2026-11-27 (visual plan, 10 review rounds; plan in
`tmp/m7-acme-workflow-plan.mdx`, his usage analysis in `tmp/floop-workflow-analysis.md`).
Comes before 6.5. Trellis after Acme, still to refine.**

Goal: two flows Razvan uses in his daily work, one for Acme and one for Trellis. Both
projects are a parent folder holding several git repos with a shared `CLAUDE.md` and `.claude`
(the parent is not itself a repo), so one ticket may change several repos. The flows are
personal: what is specific to a project lives in its flow (in a flow folder of Razvan's own, on
`flow_paths`), not in the factory; the factory gets only generic pieces, each built and merged
as its own feature before the flow uses it.

### The Acme workflow

`Acme/` holds `acme-lib` (the shared library) and `acme-bff` (admin backend
with an Angular frontend), Java 25 and Spring Boot 3 on Maven. floop runs on Razvan's Mac, which
has no VPN to Acme's Nexus: his `mvn-acme` tool builds the master-pom and commons releases
from GitHub tags into `~/.m2`.

The flow, from a Jira key **or** a description (optionally an `acme-services` PR or ref):

1. Setup: worktrees off `origin/main`, the same branch name in both repos. Each repo works in
   its own sandbox; the parent folder gets a read-only one for the planner and cross-reviewer.
2. The domain services spec (`acme-services-api.json`, read with `gh` at the ref):
   `--spec none|whole|partial|future`. Partial: the planner picks the parts, Razvan confirms at
   the plan gate. Future: the planner drafts the parts into commons'
   `acme-services-api-future.json` and both repos work against mocks.
3. Plan (visual-plan) → human gate (iterate or approve).
4. An implement-review loop on commons, then on admin, with no human gate inside the loop:
   the flow's own copy of the loop, as a block in its flow folder (flows are not reused inside
   other flows; copies keep them loosely coupled); admin's tests run against the commons worktree's
   SNAPSHOT via `-Dacme-lib.version` on the command line (the pom is never edited for
   it). Then a cross-repo review of both diffs, then a human gate.
5. Push both branches and open both PRs at once. Admin's pom already points at the **next
   commons release** (never a SNAPSHOT), so its CI is red until commons is released; its PR
   body says so.
6. Commons: wait for CI green (red: CI-fix agent, push) and approval (review comments: listed
   with an argument each at a gate, Razvan picks which to fix, new commit), merge, check the last
   release did not half-fail (the 409 case), dispatch `release.yaml`, read the version.
7. Admin: bump the pom only if the release number differs (GitHub then dismisses the approval),
   else re-run the build; wait for CI green (CI-fix loop) and approval; **merge to main: the
   end**. Admin's release to tst stays Razvan's manual step.

GitHub work runs on the host with Razvan's `gh` login, never in a sandbox. Checks ignore
`PR Checks - Frontend` and `Notify Sentry of deployment`.

### Order of work (Acme)

1. **Spikes (done):** 24, Maven in a sandbox with the host `~/.m2/repository` mounted
   read-only as `-Dmaven.repo.local.tail`; 25, the parent's `CLAUDE.md` and skills in a per-repo
   sandbox.
2. **FF-17 sandbox per repo (done 2026-11-27):** in a `[project]` table of `config.toml` (never from a repo or
   flow): `mounts_readonly` (paths outside the project, `:ro` at the same path, part of the
   sandbox name hash), `add_dirs` (`--add-dir` on every agent call, so the parent's skills load),
   `hidden` (secret files masked by an empty read-only mount, refused on `local`). A read-write
   sandbox on a folder of repos is refused. No Acme template: floop-java is enough.
3. In parallel:
   - **FF-18 trusted host tools (done 2026-11-27):** `ctx.host_tool(argv, cwd)` for tools listed in `config.toml`
     `host_tools` (`gh`, `acli`), on the host with its environment, recorded and killable;
     anything else refused.
   - **Acme's `CLAUDE.md` and skills (done 2026-11-27)** rewritten for floop runs (Razvan's files, he reviews):
     the flow commits and pushes, worktrees per run, one agent per stage, Backlog dropped,
     `implement-cross-service-feature` retired or pointed at floop.
4. **Flow v1:** steps 1 to 5 above (ends with both PRs open); used on a real ticket.
5. **FF-20 external waits:** the `wait_for` + `floop poll` + `needs-input` design in
   `improvements.md`.
6. **Flow v2:** steps 6 and 7.
7. Later: the live `vplan` review session as the plan gate (v1 shows the static page).

Done when: one run goes from a Jira key to admin merged to main, with a red commons pipeline
fixed by the flow, the run shown In progress (not Action needed) while it waits on GitHub, and
no GitHub token or Nexus credential in any sandbox.

### The Trellis workflow

`Trellis/` holds 11 repos of mixed stacks (`console`, `agents`, `directory`, `trellis-builder`,
…) with a shared `CLAUDE.md`, `.claude` and `.agents`. First sketch, from 2026-11-16:

- **Plan.** A planning agent reads the ticket and the parent folder and writes a plan that names
  the repos and gives each its part. A human gate approves the plan or sends it back with a
  note. The user may also name the repos at `run`.
- **Implement.** One implement-review loop per repo, in parallel: implementer, tests, reviewer,
  each repo in its own worktree, branch and sandbox (so its own template: Node for `console`,
  Python for `agents`).
- **Review.** When every repo's loop is approved, a cross-repo reviewer reads all diffs together
  (APIs that no longer match, deploy order); its findings go back to the loops of the repos
  concerned. One human gate at the end, with every repo's result.

### Factory pieces both need

Settled by FF-17 (one sandbox per repo; the parent's context through `mounts_readonly` and
`add_dirs`). Still open for Trellis (see also `improvements.md`, "Trellis"):

1. **Steps that run at the same time.** A flow may fan out (LangGraph `Send`) to several agent
   calls at once. The engine must handle it: call numbering, `status` activity, `show`, durable
   resume, and Ctrl-C / kill / sleep with several calls open (commands in parallel branches are
   already killed and rerun on resume). Tested with a toy flow that fans out.
2. **Shared settings for many repos.** Eleven `[project]` tables repeat the same mounts;
   inheriting them from the parent folder's table is to decide.
3. **Test commands from config.** `[project."<path>"] test_cmd = "..."` next to `template`, so
   runs need no `--test-cmd` (it stays as an override). For a parent folder, one script that is
   called once per changed repo, told which repo (argument and environment variable, its
   worktree as the working folder), and picks the right command.

### Improvement in this milestone: responses from files in the codebase

The flows also gather a human's responses from files in the codebase, not only from `respond`,
ideally **deterministically** (a step that parses them, not an agent that reads them). My reading,
to confirm with Razvan: you answer by writing in the files themselves (notes in the plan or
review file, or marked comments in the code), and a deterministic step collects them into the
gate's answer. This takes over the "Answer gates from a file" item from `improvements.md`.

### Open (Trellis)

- What the Trellis workflow is, stage by stage, and what it can copy from Acme's.
- Who picks the repos when neither the plan nor the user names them: the planner, or the
  implementer.
- One verdict when one repo's tests fail (guess: the round fails, as for one repo today).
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
