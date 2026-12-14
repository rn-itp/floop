# Using floop

How to run `implement-review` and follow it. Set the factory up first: [`setup.md`](setup.md). The
reasoning behind it is in [`design.md`](design.md) (§4 flows, §5 gates, §10 `implement-review`).
The same visually, with annotated output and a gate helper: [`explainers/usage.html`](explainers/usage.html).

## Concepts

- **Flow**: a named, ordered process (`implement-review`), with typed arguments. `floop list`
  shows them.
- **Run**: one execution of a flow, with the id `<flow>-<date>-<time>-<hex>`, for example
  `implement-review-20261116-114335-3228`. Runs survive crashes and can wait for days.
- **Step**: one node of the flow (set up, implement, verify, commit, review, …).
- **Agent call**: one Claude Code invocation with a role (implementer, reviewer) inside a step.
- **Gate**: a step where the run stops and waits for your answer.
- **Artifact**: a write-once file a step leaves in the run folder (`review-r2.md`, `diff-r2.patch`).
- **Isolation profile**: what an agent may touch (`workspace-readwrite`, `workspace-readonly`);
  your `config.toml` decides how it is enforced.

## Write a plan

`implement-review` starts from a plan file, usually `plan.mdx`. The implementer only knows what is
in it, and the reviewer checks the work against it. A good plan has:

- **Behaviour**: what changes, in terms a reader can check, and what must stay as it is.
- **Tests to write**, per tier (unit, integration, e2e): the cases, by name or by what they assert.
- **Docs to update**: README, design notes, comments.

````markdown
# LIB-1: reject a loan when the book is already out

## Behaviour
`LoanService.borrow(bookId, memberId)` throws `BookUnavailableException` when the book has an open
loan. Other calls are unchanged.

## Tests
- Unit: `borrowing a book twice throws`, `borrowing after the return works`.
- Integration: none (no storage involved).

## Docs
- Add the rule to the "Loans" section of the README.
````

The reviewer checks that the planned tests exist, are meaningful (they call the code and assert on
the result) and are run by `--test-cmd`. A test file the command does not run is a blocking
finding, so name the tests the command runs, or make `--test-cmd` run them.

## Start a run

```bash
floop list                          # the flows and their arguments
floop run implement-review --help   # the arguments of one flow
```

```bash
floop run implement-review \
  --project ~/scratch/floop-demo --plan ~/scratch/plan.mdx --key LIB-1 \
  --test-cmd "mvn -B -q test"
```

| Argument | Meaning |
| --- | --- |
| `--project` | The git repository to change (its top level). |
| `--plan` | The plan file. |
| `--key` | Ticket key, used in the branch name and the commit messages. |
| `--test-cmd` | Command that runs the project's tests, run with `sh -c` in the worktree. |
| `--test-timeout-min` | Minutes the test command may take (default 15); a timeout fails the step. |
| `--base` | Branch or commit to start from (default `main`). |
| `--max-rounds` | Review rounds before the flow asks you (default 3). |
| `--alias` | A short name for the run (default: the key, lowercased). |

A run can have an alias, a short name shown as `run <id> (<alias>)` and in the `ALIAS` column of
`floop status` (`-` for a run without one). `show`, `respond`, `resume` and `delete` take the
alias wherever they take a run id (`floop show lib-1`). An alias is lowercase letters, digits,
`.`, `_` and `-`, at most 40 characters. An alias that is already taken refuses the run; choose
another with `--alias`. Deleting a run frees its alias.

The run works in a git worktree at `<project>/.worktrees/<run>`, on a new branch
`floop/<KEY>-<run id without the flow name>` made from `--base`. Your own checkout is not touched.
Each round is: the implementer works → the flow runs `--test-cmd` → the flow commits
(`<KEY>: round N`) → a fresh reviewer reviews the diff. The loop ends when the reviewer approves
or the rounds run out, and then the run stops at a gate and waits for you. The command stays in
your terminal while it works; `Ctrl-C` is safe (see below).

## Follow a run

```bash
floop status                        # every run, grouped: waiting, running, failed / dead, done
floop show implement-review-20261116-114335-3228
floop show implement-review-20261116-114335-3228 --call 3   # the trace of agent call 3
floop show implement-review-20261116-114335-3228 --node implement   # what it wrote to the state
```

`status` shows each run's current node (`implement 1m12` for a running one). `show <run>` lists the steps, the agent
calls (role, status, time, cost, session), the commands (tests, git, sandbox setup: status, exit
code, time, command, log file) and, for a waiting run, the gate and the paths of its
artifacts. For a running or dead run it also prints the agent's last activity.

Everything of a run is in `~/.floop/runs/<run id>/`:

- `calls/*.jsonl`: the raw transcript of each agent call (`tail -f` one to watch it live), with
  `.prompt.md` (what the agent was asked) and `.stderr` next to it.
- `commands/NNN-<step>.log`: the output of every command a step ran (the tests, git, a sandbox's
  creation), written line by line as the command prints: `tail -f` one to watch a test run. The
  `commands:` section of `show` lists them.
- `artifacts/`: `review-rN.md` (the review page: outcome, tests, assumptions, findings),
  `diff-rN.patch` (the diff against the base) and `test-rN.txt` (the test output) for each round.

## The TUI

```bash
floop tui
```

One screen for every run, refreshed every second. **Needs attention** (`←`) lists the waiting,
running, failed, dead and asleep runs, waiting first and the longest-waiting at the top; **All runs**
(`→`) lists everything, filtered with `f` (flow, status, age), sorted with `s` (next column) and
`S` (reverse), searched with `/` (alias, run id, flow, node; `esc` clears it). The title bar
counts the waiting, running and failed runs; the strip at the bottom sums up the period (runs,
agent time, cost, gates answered, the slowest step on average, the run with the most rounds).

- `a` on a waiting run opens the answer form built from its gate: choices as radio buttons, text
  as a box (`ctrl+e` edits it in `$VISUAL`, else `$EDITOR`, else `vi`; the form names it). `enter` starts `floop respond <run> --detach --set
  …`.
- `r` resumes a failed or dead run and wakes an asleep one (`floop resume <run> --detach`), `d`
  deletes a run (`floop delete <run> --yes`; the popup names the sandboxes that go with it).
  Each asks once.
- `z` puts the selected running run to sleep (overview or run screen), the same way.
- `Z` puts every running run to sleep and `W` wakes every asleep one (see "Stop for the day"
  below): after one question, a screen follows the runs until "All runs asleep: safe to close
  the lid". You can leave it with `esc`; the runs still go to sleep.
- `w` jumps to the next waiting run, `?` lists the keys, `q` quits.
- `enter` opens a run: its graph on the left (a mark per round: `✓` done, `●` running or
  waiting, `✗` failed; `↺` where the flow loops back), the selected node on the right in tabs
  (`←`/`→`): the gate, the agent's trace, the commands it ran (`enter` shows their output), what
  it wrote to the state, and the files it wrote. `[`/`]` pick the round, `g` opens the graph in
  the browser with the node highlighted, `esc` goes back. `◆ run` at the top has the run's log
  (for a run started with `--detach`), its artifacts and its latest state. A running node's tab
  follows as it grows; scroll up to stop following.
- The key line at the bottom lists only the keys that do something for the selected run and
  node (no `a answer` on a done run, no `[ ] round` on a node that ran once).

The TUI only reads `factory.db` and starts floop commands: closing it never touches a run. A run
without an alias shows its id without the flow name. TIME is the time the run's steps took
(waits at a gate left out), RND the most times any one node ran, COST what its agent calls would
have cost on the API.

## Answer a gate

When the run waits, it prints the gate and the path of `review-rN.md`. Read that, then the change
itself: the diff is in the worktree.

```bash
git -C ~/scratch/floop-demo/.worktrees/<run> log --oneline
git -C ~/scratch/floop-demo/.worktrees/<run> diff main
```

To check a change on the host before approving, run the project's tests in the worktree itself
(`cd <worktree>`, then your test command). The branch is checked out in the worktree, so your own
checkout cannot switch to it until the worktree is gone (after `approve`).

Then answer:

```bash
floop respond <run-id> --set decision=approve
floop respond <run-id> --set decision=reject --set note="keep the old constructor"
floop respond <run-id> --set decision=abort
```

- `approve`: commits anything left over, removes the worktree and keeps the branch. The run is
  done.
- `reject` with a `note`: the note goes to the implementer, who gets another set of rounds (up to
  `--max-rounds` more), then the gate comes again.
- `abort`: stops the run and keeps the branch and the worktree, so you can look around.

Without `--set`, `respond` asks for each field. `floop tui` answers from a form (`a`).

`run`, `respond` and `resume` take `--detach`: they check everything in the foreground, start the
run in a background process, print the run id and the path of its `run.log`, and return. Follow
it with `floop status` and `floop show`.

## Stop for the day

Before you close the lid, put the running runs to sleep instead of letting the laptop kill them
mid-step:

```bash
floop sleep                                   # every running run; or: floop sleep <run>
floop wake                                    # the next morning: every asleep run
```

`floop sleep` waits until each run stopped and ends with `all runs asleep; safe to close the
lid`. A run in an agent call stops at once: the call is cut off, its session compacted when it is
large, and on wake the agent is told it was interrupted and finishes the task. A command (tests,
a build) is killed and runs again on wake. A run you started in a terminal goes to sleep too, and
that terminal says how to wake it. `Ctrl-C` on `floop sleep` stops the waiting, not the sleep.

`floop wake` starts each asleep run in the background (`floop resume <run>` wakes one in your
terminal). If you changed a flow's files meanwhile, its runs stay asleep with a warning;
`floop resume <run> --accept-flow-change` continues one anyway (once per flow change).

## When something goes wrong

A run that is `dead` (its process is gone: a killed terminal, a reboot) or `failed` continues
from its last checkpoint:

```bash
floop resume <run-id>
```

`Ctrl-C` in the middle of an agent call is the same as a kill: `resume` continues that call's
session. It also kills the commands and agents of parallel branches, which run again on resume. If the flow's files changed since the run started, `resume` and `respond` refuse (exit 3);
`--accept-flow-change` continues anyway, once per flow change. `--force` also does that.

Delete runs you no longer need (their folder, database rows and worktree). Sandboxes that only
deleted runs used are removed too; `--sandboxes` removes every unused sandbox of this home:

```bash
floop delete <run-id> --dry-run               # list what would go
floop delete <run-id> --yes                   # no question asked
floop delete <run-id> --force --yes           # kills a running run first
floop delete --older-than 30d                 # done runs not updated for 30 days (12h, 45m)
floop delete --older-than 30d --include-failed
floop delete --sandboxes                      # also remove sandboxes no run uses any more
```

To see a flow's shape:

```bash
floop graph implement-review                  # an edge list and Mermaid text
floop graph implement-review --open           # a local HTML page
```

## After approval

The branch `floop/<KEY>-…` is yours: merge it, or open an MR from it. Nothing is pushed by the
factory.

```bash
git -C ~/scratch/floop-demo log --oneline main..floop/LIB-1-20261116-114335-3228
git -C ~/scratch/floop-demo merge floop/LIB-1-20261116-114335-3228
```
