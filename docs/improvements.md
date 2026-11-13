# flow-factory: improvements backlog

Things deliberately left out of milestones 0–5. Roughly in the order we expect to want them.

## Flows

- **Answer gates from a file**: edit the review file, add notes or changes, then
  `respond <run> --from <file>`.
- **HTML review page**: a second render step (Jinja template) from the same flow state.
- **Squash the round commits into one** before an MR is opened.
- **Open MR step** (`glab mr create`) at the end of `implement-review`.
- **Plan and plan-review flow** (plan → review → human check) in front of `implement-review`.
- Reviewer may flag "deviates from the plan, a human should decide" as its own kind of finding.
- **Reviewer checks the tests itself**: in FF-1 it only read the diff and trusted the reported
  test result. Ask it to read `test-rN.txt` and the new tests, or to run the new tests.

## Factory

- **Guides: setting it up and using it.** A setup guide (install the CLI with
  `uv tool install --editable .`, `~/.flow-factory/config.toml` with isolation profiles,
  `min_executor` and `[project]` tables, sbx login with the global `anthropic` secret, building a
  template with `just sbx-template`) and a usage guide (writing a plan, `run`, following a run
  with `status` / `show` / the `.jsonl` transcripts, answering gates with `respond`, `resume`,
  `delete` by id or age, `list` and `graph`). Today this knowledge is spread over the README,
  `docs/design.md` and conversations.
- **One row per gate in `show`, with the wait**: a gate step is recorded twice (the run up to
  `interrupt()`, which stays `waiting` forever, and the re-run on `respond`, `done`), both 0.0s.
  Show one row: `human_check  waited 6m12s  answered`, the wait being from the interrupt to the
  answer. (Next, decided by Razvan.)
- **A sandbox's `.venv` in the worktree**: the agent's `uv` writes a Linux `.venv` into the
  worktree, which host `uv run` then replaces (and back). Harmless, about 1 s each way.
- **`docker` executor** (needed on WSL if sbx does not run there).
- **Network rules per isolation profile** (e.g. `network_deny = [...]`, applied with
  `sbx create --deny-network`, which can only narrow the global policy). Today every sandbox
  follows the global sbx policy. A literal "no network" cannot work: the agent needs its API.
- **Protect `.git/hooks` and `.git/config` in read-write sandboxes** by mounting them `:ro`
  (sbx can mount a single file read-only; not tested). Host git already ignores hooks.
- **Decide whether the project's `.claude/settings.json` may widen an agent's permissions.** It
  loads through `--setting-sources project,local` (accepted as project context, design §7), so a
  repo, or an agent that edited it in an earlier merged change, can allow more tools than the
  profile. In sbx the sandbox bounds it; on `local` it gets past the any-shell guard.
- **Remove sandboxes that are no longer needed** (`flow-factory sandboxes --prune`): one exists
  per (project, isolation profile) and they are never removed by the factory.
- **Codex and opencode adapters.**
- **`run --detach`**: run in the background, log to a file.
- **Daemon + web UI**: an inbox of runs waiting on you, answering gates from the browser, on top of
  the same SQLite state.
- **`show <run> --open`**: the graph page with the run's current node highlighted.
- Per-flow concurrency limit; visible queueing.
- **Agent budgets**: bound agents by cost (`--max-budget-usd`) and turns, not time. The profile
  sets what a role normally needs; `config.toml` sets ceilings the profile cannot exceed (an agent
  can edit flows), plus a per-run total for unsupervised runs. A call that runs out raises its own
  "budget exhausted" error, so a flow can route it to its human check ("round 3 ran out of
  budget: continue or abort?") instead of failing. Low priority on a subscription, where cost is
  notional. Check first that the CLI still has a turn limit (`--max-turns` is not in
  `claude --help` on 2.1.322).
