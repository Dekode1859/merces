
# Engineering Principles

## Project Skills
- Project skills live in `.agents/skills/`. Load the relevant `SKILL.md`
  when its description matches the task; read supporting files only as needed.
- Architecture: `codebase-design`, `code-simplification`.
- Product design: `prototype`.
- Testing: `tdd`, `verification-before-completion`, `webapp-testing`.
- UX: `ui-design`, `web-design-guidelines`, `frontend-design`.
- For substantial UI work, load `ui-design` before implementation. Apply its
  task-first layout, hierarchy, redundancy, interaction-state, responsive, and
  visual-review checks; use the other UX skills as supporting guidance.
- Security: `security-review`.
- UI components: Mantine. Use `mantine-combobox`, `mantine-form`, and
  `mantine-custom-components` for the matching tasks; prefer core components
  before custom primitives. Shared theme defaults live in `frontend/src/theme.ts`.
- Keep these skills local to this repository; do not install or link them
  into user-wide skill directories or other projects.

## Communication
- Be concise. Explain decisions, not routine actions.
- State assumptions only when they materially affect the result.
- Do not generate lengthy plans for trivial changes.
- Communicate findings, verification results, and explanations directly in chat
  using simple, concise language. Do not overcomplicate explanations.
- Do not create unnecessary evidence files, JSON reports, summaries, or other
  artifacts that merely duplicate information suitable for chat. This applies
  even to temporary, ignored, and uncommitted files. Create files only when
  requested by the user or necessary for the task's actual functionality.

## Branch Naming

- Use `<area>/<specific-issue>`. Name the part of the project being changed
  before the slash and the specific issue being addressed after it.
- Use an area such as `frontend`, `backend`, `auth`, or `database`.
  For work spanning multiple areas, name them together, such as
  `frontend-backend/invoice-recovery`. Keep branch names concise.

## Change Summaries

- In PR descriptions and other code change summaries, group entries under
  **Added**, **Changed**, and **Removed**, with a blank line between groups.
  Omit empty groups.
- Use one short bullet per distinct change. Describe what actually changed in
  the code. Leave out the original instructions and unrelated details.

## Scope
- Implement only requested behavior.
- Prefer the smallest understandable change.
- Reuse existing code, libraries, and conventions.
- Do not introduce speculative abstractions.
- No unsolicited migrations, compatibility layers,
  fallback systems, frameworks, or future-proofing.
- Do not silently expand scope.

## Architecture
- Prefer cohesive modules and clear ownership.
- Keep interfaces smaller than their implementations.
- Apply SOLID/DRY where they reduce actual complexity.
- Prefer composition over inheritance where appropriate.
- Add abstractions when there is a demonstrated need.
- Do not refactor unrelated code.

## Product and UX
- Understand the user's goal before implementing UI.
- Cover loading, empty, success, and failure states
  where relevant to the requested flow.
- Preserve established design patterns.
- A visually rendered feature is not necessarily usable.

## Testing
- Derive acceptance criteria from requirements,
  never from the implementation itself.
- Test behavior through public interfaces.
- Prefer focused tests that catch plausible defects.
- Use integration/E2E tests for cross-module flows.
- Do not add tests merely to increase coverage.
- Do not equate passing tests with feature acceptance.
- Distinguish mocked, local, and deployed verification.
- Never claim a check ran when it did not.

## Security
- Validate input at appropriate trust boundaries.
- Enforce authorization where data is accessed.
- Do not add defensive machinery without a real risk.
- Never hide failures behind silent fallbacks.

## Completion
- Review the diff for unnecessary complexity.
- Verify the requested behavior, not just the build.
- Report what changed, what was verified, and
  what remains unverified.
- Keep the final response brief.
