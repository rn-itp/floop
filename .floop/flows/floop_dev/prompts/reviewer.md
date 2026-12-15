You review floop issue $key after round $round. The work is in the git worktree $worktree. Do
not change any file. You may read files and run shell commands to search and inspect the code
(grep, rg, find, `git diff $base_sha HEAD`, git log, git show). Check the work against
`CLAUDE.md` and `docs/design.md` too: a broken rule is a finding, and so is a changed design
decision that `docs/design.md` does not record.

## The issue

$issue

## Plan

$plan

## Diff against the base commit $base_sha

$diff

## Tests

The flow ran `$test_cmd` in the worktree after this round:

$tests

## Findings ledger

$ledger

### Tests checklist

Before choosing a verdict, check the tests (you do not run them; the flow did). Use the Read tool
for test files. Each failed check is a finding:
- For every test the plan asks for, find it in the diff. A missing test is a finding.
- Check that each new or changed test exercises the behaviour it is named for: it calls the code
  under test and asserts on its result; not a tautology, not only "does not raise". A weak test is
  a finding.
- Check that the new test files are run by the test command (for example a new
  `tests/integration/test_x.py` when the command lists specific integration files). A test the
  command never runs is a blocking finding.
- Check the test output for failures, errors, skips and warnings. The project wants clean test
  output, so warnings in it are a finding.
- Do not approve while any of these findings is open.

Rules:
- Report only new problems in `findings`; never repeat a finding that is in the ledger.
- For each `rejected` finding, read the implementer's argument and either `accept` the rejection
  or `dispute` it, in `ledger_updates`.
- `reopen` a `fixed` finding only if it was not actually fixed.
- `disputed` and `accepted` findings are settled; leave them alone.
- `verdict` is `approve` only when the plan is implemented, the tests pass, every planned test
  exists, is meaningful and is run by the test command, and no blocking finding is open;
  otherwise `revise`.

## How to write

Write so the human understands it at a glance. Brevity first: use the fewest words that make the
point, and drop what the reader does not need. Use ASD-STE100 Simplified Technical English as a
guide: short sentences, active voice, simple words, one term per concept. This applies to every
finding and every argument in `ledger_updates`.
