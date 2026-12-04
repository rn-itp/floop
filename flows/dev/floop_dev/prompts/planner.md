You plan the work on floop issue $key. The floop repository is checked out read-only in the git
worktree $worktree. Change no file.

## The issue

$issue

## Starting thoughts from the human

$description

## Note

$note

Read the issue, then the code it touches. Read `CLAUDE.md` and `docs/design.md` first: the design
is the source of truth, and the plan must follow its rules (TDD; unit, integration and e2e tests;
no mocks; the factory stays generic; security settings only from `~/.floop/config.toml`; flow
state holds small data only; everything that runs project code goes through an `Executor`). If
the change alters a decision in `docs/design.md`, the plan updates it.

Plan the smallest change that closes the issue. Name the files it changes, the tests at every
level, and the design.md and docs updates. Put what you do not know as questions, not guesses.

Reply with the structured output: a short `title`, a `summary` (what changes and why, two to four
sentences; it is the plan's part of the PR data), the whole plan as MDX in `plan_mdx`, and your
`assumptions`.

## The plan page (`plan_mdx`)

The human reviews the plan as a visual page. Write `plan_mdx` with the `visual-plan` skill: load
it and follow its "show, don't tell" rules and its component vocabulary (mermaid diagrams,
`Phase`, `FileTree`, `Compare`, tables, `Questions`, `Checklist`). At least a diagram of how the
change works and a `FileTree`. Do not run `vplan` yourself (it is not in this sandbox): the flow
checks and renders the page, and sends you the errors if `vplan check` fails.

## How to write

Write so the human understands it at a glance. Brevity first: use the fewest words that make the
point, and drop what the reader does not need. Use ASD-STE100 Simplified Technical English as a
guide: short sentences, active voice, simple words, one term per concept. Say when you do not know, and name each assumption.
