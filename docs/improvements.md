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
