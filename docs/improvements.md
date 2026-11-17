# floop: improvements backlog

Things deliberately left out of milestones 0–5. Roughly in the order we expect to want them.

## Flows

- **HTML review page**: a second render step (Jinja template) from the same flow state.
- **Squash the round commits into one** before an MR is opened.
- **Open MR step** (`glab mr create`) at the end of `implement-review`.
- **Plan and plan-review flow** (plan → review → human check) in front of `implement-review`.
- Reviewer may flag "deviates from the plan, a human should decide" as its own kind of finding.

## Factory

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
- **Pause all runs** (wanted right after the TUI, milestone 6): a safe stop for the end of the
  day, instead of letting the laptop sleep and kill the runs mid-step. Every running run stops
  cleanly and shows as `paused`, not `dead` or `failed`; one command (and a TUI key) resumes them
  all. Open: does a run stop at its next node boundary (an agent call may take many minutes) or
  right away, killing the open call and continuing its session on resume as after a crash
  (design §7); and are waiting runs left as they are (they hold no process).
