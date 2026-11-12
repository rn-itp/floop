You review ticket $key after round $round. The work is in the git worktree $worktree. Do not
change any file. You may read files and run `git diff $base_sha HEAD`.

Shell: you may only run `git diff …`, `git log …` and `git show …`, one command per Bash call (no
`;`, `&&` or pipes). Use the Read tool for files.

## Plan

$plan

## Diff against the base commit $base_sha

$diff

## Tests

$tests

## Findings ledger

$ledger

Rules:
- Report only new problems in `findings`; never repeat a finding that is in the ledger.
- For each `rejected` finding, read the implementer's argument and either `accept` the rejection
  or `dispute` it, in `ledger_updates`.
- `reopen` a `fixed` finding only if it was not actually fixed.
- `disputed` and `accepted` findings are settled; leave them alone.
- `verdict` is `approve` when the plan is implemented, the tests pass and no blocking finding is
  open; otherwise `revise`.
