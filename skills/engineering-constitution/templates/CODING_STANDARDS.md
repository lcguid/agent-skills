# Coding Standards

<!--
Copied from the engineering-constitution skill (templates/CODING_STANDARDS.md).
The mattpocock-skills code-review skill reads this file on every review, and a
rule here overrides its default code smells. Keep each rule to one line.
Rules a linter, formatter or CI job can check belong in that tool, not here.
Edit freely for this project; give the reason for a removed rule in the PR that removes it.
-->

## Changes

- One concern per PR. Structural changes (rename, move, extract) and behavioral changes go in separate commits.
- Renaming anything a caller outside this repo can see (exported function, API or GraphQL field, route, CLI flag, database column, event name, config key) is a behavioral change: add the new name, deprecate the old one, remove it later.
- Reuse before you write. Look for, in order: existing code in this repo, the standard library, a platform feature, an installed dependency. Write new code only when none of them fits.
- Name the door (one-way or two-way) and the blast radius in the PR body.

## Tests

- New behavior starts with a failing test at an agreed seam.
- When a change breaks an existing test, do not edit the test first. Record the failure, decide whether it is expected (the requirement changed) or a bug, and change the test only in its own commit. Explain it under "Test changes" in the PR body.
- Permission rules are tested as a matrix: every role × action × resource cell, both allow and deny.
- Tests are DAMP: repeated setup inside tests is allowed when it keeps each test readable on its own. Do not flag Duplicated Code in test files.
- Small tests use no real clock, randomness or network.

## Decisions

- An ADR in `docs/adr/` names the options that were rejected, and why.
- Use the terms in `GLOSSARY.md` in names, tests and PR text.

## Commits

- Conventional Commits. On squash-merge, the PR title is the commit that ships.
- No AI attribution in commits or PR bodies.
