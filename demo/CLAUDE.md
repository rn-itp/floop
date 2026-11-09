# library-loans

Small Java 25 / Maven library-lending domain. A scratch target project for flow-factory flows:
agents implement and review changes here, a human checks the result.

## Layout

- `src/main/java/dev/agenticfactory/library/`: `Loan`, `LibraryService` (business rules),
  `LibraryRepository` + `InMemoryLibraryRepository`, `LibraryCli` (line-based commands).
- `src/test/java/...`: `*Test` unit tests, `*IntegrationTest` service + repository,
  `*EndToEndTest` drives `LibraryCli.run` with a script on stdin.

## Rules for every change

- TDD: write the failing test first, run it, then the minimal code, then refactor.
- Every change has unit, integration and end-to-end coverage where behaviour is visible
  through the CLI.
- `mvn -B -q test` must exit 0 with no output besides `Picked up JAVA_TOOL_OPTIONS`.
- Every Java file starts with two `// ABOUTME: ` comment lines describing the file.
- Match the existing style. No new dependencies without saying why.
- No mocks. Use `InMemoryLibraryRepository`.

## Plans

- Plans are written with the `visual-plan` skill to `.plans/<KEY>/plan.mdx` (gitignored).
- `vplan` is used only as `vplan check <file>` and
  `vplan --static --no-open --no-share <file>`. Never run it without `--static`: its default
  is an interactive review server that blocks for hours.

## Git

- Never commit on `main` and never push. There is no remote.
- The flow that runs decides branches, worktrees and commit messages. Follow the instructions
  it gives you.
