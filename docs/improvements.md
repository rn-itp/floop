# floop: improvements backlog

Things deliberately left out of the milestones so far. Roughly in the order we expect to want them.
The "Known gaps" and "Tests" sections at the end hold smaller findings from the milestone
reviews.

## Flows

- **HTML review page**: a second render step (Jinja template) from the same flow state.
- **Squash the round commits into one** before an MR is opened.
- **Open MR step** (`glab mr create`) at the end of `implement-review`.
- **Plan and plan-review flow** (plan → review → human check) in front of `implement-review`.
- Reviewer may flag "deviates from the plan, a human should decide" as its own kind of finding.
- **implement-review's reviewer cannot search the code.** Its profile allows `Read` and three
  git commands; Claude Code (2.1.33x) has no Glob or Grep tool, so finding a file means Bash.
  The Acme flow's read-only roles allow `grep`, `rg`, `find`, `ls`, `git grep` and
  `git ls-files` (safe: the reviewer's sandbox is read-only); do the same here. Found on the
  first real Acme run (ABC-123), where the planner could not find a single file.

- **Trellis: a loop per repo, in parallel, for repos picked at run time.** Flows are not reused
  inside other flows (decided 2026-11-27: copies and in-flow blocks keep flows loosely coupled;
  FF-19 "flows inside flows" dropped). A fan-out (`Send`) over repos where each repo runs its own
  implement-review loop does not fit plain nodes: the flow would compile a small graph of its own
  and invoke it inside the fanned-out node (spike 26: works, own checkpoint per item, gates
  answered by interrupt id). The factory would then need: steps of that inner graph recorded
  with readable names (`stream(subgraphs=True)`, the item's name, not `node:<task id>`), and
  several open gates at once (`respond --gate`) if the inner loop has a gate. To design when the
  Trellis flow is planned.

- **implement-review's `finish` does not report a kept worktree.** When `git worktree remove`
  fails (the worktree has changes), `finish` stores `worktree_removed = False`, but nothing tells
  the human. Show it in the last log line or in `show`.
- **A host-wide `commit.gpgsign = true` can make the commit step hang or fail** (stdin is
  closed). On `local` the host's git config applies. Pass `-c commit.gpgsign=false`, or report
  it clearly.

## Factory

- **Open a run's files from the TUI.** The `files` tabs (run and node) list artifacts as
  plain text; reading one means copying the path to another terminal. Make the list selectable:
  `enter` opens the file by type. HTML (plan pages) with the `opener` (`config.toml`, default
  `open` / `xdg-open`, as `graph --open` and the run screen's graph view already do); text
  (`.md`, `.txt`, `.patch`, `.log`, `.json`, `.mdx`) in `$EDITOR` (fall back to `vim`), with
  the TUI suspended (`App.suspend()`) and restored after the editor exits. Also for a gate's
  page from the gate form. A small first step towards "Read the review page in the TUI" below;
  open the file read-only (`vim -R`, or `view`) so an artifact (write-once) is not changed by
  accident.
- **See and run flows from the TUI.** Today the TUI shows runs only; seeing which flows exist,
  their arguments and their graph, and starting a run, means the CLI (`floop list`,
  `floop graph`, `floop run`). Add a flows screen (a key from the overview, e.g. `f`):
  - One row per flow from `flow_paths` (name, folder, the `Args` docstring), as `floop list`.
    A flow that does not load shows its error instead of disappearing.
  - `enter` on a flow shows its graph with the run screen's graph list (and the Mermaid view),
    without a run, like `floop graph`.
  - `n` starts a run: a form built from the flow's `Args` model (descriptions as help,
    defaults filled in, `Literal` as a choice, `bool` as a toggle, required fields first),
    validated by the model before the start. It starts detached (as `run --detach`) and
    opens the new run's run screen. Reuse the gate form's model-to-form code.
  - The run inherits the TUI's environment, like `floop run` from the same terminal.
- **A better logo.** Today the TUI header shows `fl∞p` (`tui/app.py`, `#logo`). The `∞` says
  "loops forever", but a floop run ends, at a gate or with a PR. Candidates (pick one, then use it
  in the TUI header, `floop --help` and the README):
  - **Two-tone `oo`**: plain `floop`, with the first `o` in the "implement" colour and the
    second in the "review" colour (two sides of one loop). Needs no special glyph, so it works in
    every terminal; true colour in Ghostty, 16-colour fallback.
  - **A mark as the `oo`**: `fl●○p`, the TUI's `●` (running) next to an empty `○` (next). It
    reads as "this step, then the next".
  - **Box-drawing wordmark** for the README and the empty overview screen (3 lines):
    ```
    ┌─╴╷  ╭─╮╭─╮┌─╮
    ├╴ │  │ ││ │├─╯
    ╵  └─╴╰─╯╰─╯╵
    ```
- **`docker` executor** (needed on WSL if sbx does not run there).
- **Network rules per isolation profile** (e.g. `network_deny = [...]`, applied with
  `sbx create --deny-network`, which can only narrow the global policy). Today every sandbox
  follows the global sbx policy. A literal "no network" cannot work: the agent needs its API.
- **Decide whether the project's `.claude/settings.json` may widen an agent's permissions.** It
  loads through `--setting-sources project,local` (accepted as project context, design §7), so a
  repo, or an agent that edited it in an earlier merged change, can allow more tools than the
  profile. In sbx the sandbox bounds it; on `local` it gets past the any-shell guard.
- **Codex and opencode adapters.**
- Per-flow concurrency limit; visible queueing.
- **Agent budgets**: bound agents by cost (`--max-budget-usd`) and turns, not time. The profile
  sets what a role normally needs; `config.toml` sets ceilings the profile cannot exceed (an agent
  can edit flows), plus a per-run total for unsupervised runs. A call that runs out raises its own
  "budget exhausted" error, so a flow can route it to its human check ("round 3 ran out of
  budget: continue or abort?") instead of failing. Low priority on a subscription, where cost is
  notional. Check first that the CLI still has a turn limit (`--max-turns` is not in
  `claude --help` on 2.1.322).
- **Desktop notifications** when a run waits at a gate, fails or finishes (opt-in in
  `config.toml`). Milestone 6 keeps notifications inside the TUI.
- **Read the review page in the TUI** (big). Today a gate shows artifact paths; reading the
  review means leaving the TUI (an editor, `vplan`, a browser). Instead, from the gate form and
  the run screen:
  - `o` opens the gate's page **inside the TUI**: Markdown artifacts (`review-rN.md`) rendered
    with Textual's Markdown viewer (headings, tables, code), scrollable, with a table of contents
    to jump between sections; links to other artifacts (diffs, test output, the plan) open in the
    same viewer. Diffs (`.patch`) with syntax highlighting, test logs with the failure first.
  - Reading and answering together: the page and the gate form side by side (or a key to flip),
    so a decision and its note are written while the findings are on screen; answering from the
    page returns to the run.
  - Pages the terminal cannot show (MDX with vplan components, HTML): rendered with
    `vplan --static` / opened with the `opener`, as `graph --open` does today; the TUI says so.
  - A flow marks which artifact is a gate's page (e.g. a `page` key in the gate's artifacts),
    so `o` needs no guessing; any run's artifacts folder is browsable from the run screen too.
  - Later, with the Acme plan gate: a live `vplan` review session started from the TUI whose
    Approve / Iterate (with comments) becomes the gate's answer.
  - Open: big diffs (paging, a cut-off like the reviewer's), keeping the viewer fast on a run
    with many rounds, and how comments on a page line would reach a gate answer.
- **Waiting on something that is not a human** (CI pipeline green, MR/PR approved by someone
  else). Today every wait is a human gate, so these would show up as needing you when they don't.
  - A second kind of wait, next to `gate()`: `wait_for(message, check=<module-level function in
    flow.py>, every="2m", timeout="4h")`. Like a gate it is an `interrupt()` that holds no
    process; the payload holds the check's name, not the function (same rule as gate schemas).
    The factory knows only "external wait + check + interval + timeout"; GitHub, GitLab, CI and
    approvals stay in the flow's check (which runs `gh`/`glab` through the `Executor`).
  - Something has to call the checks: a `floop poll` command that runs every due check once and
    resumes the runs whose check says done (the check's result becomes the value, like a gate
    answer). Run by the TUI on a timer while it is open, and/or a launchd/systemd timer. No
    long-lived service, in line with §6.
  - Statuses: a human gate becomes **`needs-input`** (covers decisions, approvals and free text),
    an external wait is **`waiting`**. This changes what `waiting` means: today it is the human
    gate in the DB, `status` groups, `respond`'s refusals ("not waiting"), the TUI's `w` key and
    the docs. All of those move to `needs-input`, existing rows are migrated, and any leftover
    `waiting` must be checked, as it would now silently mean the other thing.
  - The NODE column shows what a `waiting` run waits on: `ci_green (next check 1m40s)`.
  - A timeout or a check that keeps erroring turns into a human gate ("CI still red after 4h:
    retry, wait longer, abort?"), so it lands in "Action needed" only when it really needs you. A
    human can always answer an external wait early (skip / abort).
  - TUI: three tabs, **Action needed** (`needs-input`, failed, dead), **In progress** (running,
    `waiting`, asleep) and **All**; `status` groups the same way. The title bar counts "action
    needed" separately; notifications (above) fire only for "action needed".
  - Open: CI/forge credentials for the checks (see the deferred secrets work); whether `waiting`
    runs count against a future per-flow concurrency limit.

## Known gaps

From the milestone reviews. Fix them when you work in the area.

- **`floop doctor`**: a command that checks the setup before a run. For example: a missing host
  git identity (today a commit fails only after the agent did its work; `ensure_ready` cannot
  refuse it, because some workspaces never commit), and `[project]` paths that do not exist.
- **A `config.toml` that is not valid UTF-8 gives a traceback**, not exit 2. Catch
  `UnicodeDecodeError` and `OSError` in `config.load_config` (and read with `encoding="utf-8"`).
- **Bad flow arguments** (`run toy --rounds abc`) exit 2 (click usage error), but design §6 says
  that 2 means a config error. Document it, or map it to 1.
- **A killed step's duration in `show` counts until the resume**: `db.close_open_steps` sets
  `ended_at` to the claim time. Leave `ended_at` empty, or use the last heartbeat.
- **A rerun that fails after it overwrote an artifact blocks every later resume.** killed →
  rerun overwrites the artifact → the rerun fails in the same node → each resume then gets
  `ArtifactExistsError`, because the previous attempt is `failed`, not `killed`. Consider
  allowing the overwrite after any unfinished attempt whose write no checkpoint references.
- **A run killed during the compaction after a `compact="auto"` call reruns the whole call** on
  resume (design §7 documents this). It costs a full agent call. The result could be rebuilt
  from the finished call's transcript.
- **In-sandbox kill gaps** (design §7 documents the limits):
  - A failed in-sandbox kill (the helper times out, or sbx is down) still closes the call row as
    `interrupted`, and a later claim does not try again. A "kill pending" flag could retry it.
  - A process started with a reset environment (`env -i`, a container; `sudo` is review item
    S7) loses `FLOOP_TAG` and escapes the kill. The kill could also walk the parent pids down from
    the tagged processes.
  - Deterministic `run()` commands are not swept after a normal end (only agent calls are), so
    a background process that a test command leaves lives on in the sandbox. Sweeping always
    costs one more `sbx exec` per command.
- **`delete` and sandboxes:**
  - `delete` lists sandboxes (`sbx ls`) before it deletes anything. If that fails (sbx daemon
    down), a plain `delete <run>` is refused too. Better: warn "could not list sandboxes, none
    removed", delete the runs, and fail only for `--sandboxes`.
  - Small window: a run records its sandbox just after `ensure_ready`. A `delete --sandboxes`
    between the two can remove a sandbox that a starting run just made ready.
- **Filter drivers in the host's global git config.** `.git/config` is protected in read-write
  sandboxes, but an agent-written `.gitattributes` can still name a filter driver from the
  host's global config. This matters where host git runs on a tree an agent wrote (`local`,
  host tools).

## Tests

Gaps the milestone reviews found.

- No test shows a failed run that succeeds with `resume --force` after its flow is fixed.
- No test shows that the runner kills an agent's background job after a normal call end in sbx
  (needs a Haiku call in sbx). `Executor.kill` itself is tested.
- No test shows Ctrl-C during an sbx spawn ending as `interrupted`. The local Ctrl-C path is
  tested, and the sbx kill path through `kill()`.
