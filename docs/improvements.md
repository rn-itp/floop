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
- **Sleep and wake** (wanted right after the TUI, milestone 6; decided with Razvan on
  2026-11-17): a safe stop for the end of the day, instead of letting the laptop sleep and kill
  runs mid-step.
  - `floop sleep` stops every run that is `running` when it is called; `floop sleep <run>` one.
    Waiting, failed and done runs are left as they are (a waiting run holds no process).
  - An open agent call is killed at once; its session is compacted when its context is at
    least `compact_before_gate_above_tokens` (as before a gate), and on wake it continues with
    the "you were interrupted" prompt (design §7). A deterministic command is killed with its
    process group and its step reruns on wake.
  - A stopped run's status is `asleep` (not in Needs attention). A run started in a terminal
    goes to sleep too; that command exits saying so.
  - `floop sleep` waits, printing each run as it stops, and ends with "all runs asleep; safe to
    close the lid". Ctrl-C leaves the requests in place.
  - `floop wake` (or `wake <run>`) resumes, detached, the runs sleep stopped. A run whose flow
    changed meanwhile is skipped with a warning (`resume --force` it by hand).
  - A laptop that sleeps without `floop sleep` behaves as today: the run is dead; `resume` it.
  - TUI: `Z` (sleep all) and `W` (wake all) ask in the usual popup, then open one screen that
    gathers the runs and shows each live as it goes to sleep, with a progress bar that completes
    at "All runs asleep: safe to close the lid". Wake uses the same screen ("all runs awake").
    Leaving the screen does not stop the detached command. The title bar counts asleep runs;
    the All runs filters know the status.
