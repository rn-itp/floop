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

## Factory

- **`docker` executor** (needed on WSL if sbx does not run there).
- **Executor per role** beyond isolation profiles, e.g. a read-only reviewer sandbox, if
  milestone 5 did not already cover it.
- **Codex and opencode adapters.**
- **`prune`**: `flow-factory prune --finished --older-than 30d` removes run folders and LangGraph
  threads of finished runs.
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
