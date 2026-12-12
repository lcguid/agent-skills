---
name: tests-as-a-control
description: Use when writing or modifying tests, when a code change breaks an existing test, or when testing permission/role rules. Symptoms — tempted to edit a test to make it pass, a test broken by a refactor, testing only the happy path, a deny-test that started passing, flaky tests, or unsure what to assert.
---

# Tests as a Control

## Overview

A test is a **control specimen**: it holds an expectation fixed so any change in behavior becomes *visible*. The discipline is *don't fix the test to match the code; understand why they disagree.*

## The Rules

- **New behavior: test-first, through the `mattpocock-skills:tdd` loop.** Agree
  the seams (the public interfaces the tests call) with the human, then one
  failing test, the minimal code that passes it, and the next. Watch each test
  fail *for the right reason* — if you did not watch it fail, you do not know it
  tests what you think. The loop belongs to that skill; this skill governs what
  a test must contain and what a failure means. The rule holds whether or not
  that skill is installed.

- **An existing test that breaks: let it fail, then decide.** This is the rule
  `tdd` does not cover, and the one that stops an agent from quietly bending a
  test until it passes:
  1. Change the code. Do not touch the existing tests.
  2. Run the suite. Keep the failure output.
  3. Decide why it failed. **Expected:** the requirement changed. **Unexpected:**
     the change has a bug, or it was not as structural as you thought.
  4. Unexpected → fix the code. Two exceptions, both under "Test changes": a
     test coupled to implementation detail (a name held as a string, a
     snapshot) gets its coupling fixed in its own commit; and a rename that
     crossed a contract boundary is reclassified as behavioral (the rename rule
     below).
  5. Expected → change the test in its **own commit**, for example
     `test(invoices): expect the new tax total (#42)`.
  6. In the PR body, add a **"Test changes"** section: each changed test, its
     failure output, and the reason. A reviewer approves the new expectation
     explicitly. `init-repo-CI` installs a CI check ("Test Changes") that fails
     a PR which edits an existing test without this section; where that check
     is missing, the reviewer enforces it.

  For a change to existing behavior, the existing test failing against the new
  code is the red step of test-first — no separate failing test is needed.

- **An assertion that passes before the change is not a control.** Watching it
  fail is what proves it guards anything. An assertion satisfied by text or
  behaviour that already existed will keep passing after the change is reverted,
  and report success forever — it is decoration wearing a test's clothes. When a
  test genuinely cannot be written first, prove it binds the other way: remove
  the thing it guards, watch the suite go red, restore it, watch it go green.

- **Structural change is verified by the unchanged suite.** A pure structural
  change — rename, move, split, extract, with no observable behavior change —
  requires **no new test**. Its gate is the opposite: *the entire existing suite
  passes with no test edited.* This is why test-first does not apply here —
  there is no behavior to specify, so no test can meaningfully fail first.
  If a structural change forces a test edit, it was not structural. Stop and
  reclassify using the next rule.

- **A rename that crosses a contract boundary is not a refactor.** The question
  is not "did the code change behavior?" but "is this name observable to
  something I do not control?"

  | Renamed thing | Classification | Gate |
  |---|---|---|
  | Internal symbol, private helper, local file | Structural | Existing suite passes unedited |
  | Exported function, API/GraphQL field, route, CLI flag, DB column, event name, config key | **Behavioral** — it breaks consumers | Test-first + add-and-deprecate |

  A public rename does the same thing to the same data and is *still* a breaking
  change, because the name was the contract (Hyrum's Law — see
  `performance-and-scale`). Treat it as behavioral: add the new name with a
  failing-test-first cycle, keep the old name and its passing test alive through
  the deprecation window, remove the old only once consumers have migrated.

  The third case is a test that references a name as a *string* — snapshots, DI
  container keys, reflection, fixture paths. These break on an internal rename.
  That is not the rule failing; it is the signal that the test was coupled to
  implementation detail. Fix the coupling, don't re-baseline.

- **Refactors must not edit tests; requirement changes must** — through the
  steps above. A *refactor* that breaks a test has caught an unintended behavior
  change: stop and understand it. A *requirement* that changed updates the test
  deliberately, as its own reviewable commit. The forbidden move is silent
  re-baselining.
- **Symmetric coverage — every rule tested both directions.** Prove the authorized actor **can** *and* the unauthorized actor **cannot**. Happy-path-only tests half a rule.
- **Permission/role rules are a matrix:** every meaningful (role × action × resource) cell, **allow and deny**. The matrix is always one of the agreed seams — when `tdd` asks which seams to test, the permission matrix is not optional. A new role is incomplete until its **deny** cases exist. A deny-test that suddenly passes-through is a **security regression** — review and accept explicitly, never re-baseline.
- **Entry points are never added/removed silently.** Routes, commands, endpoints each get existence-and-smoke coverage so add/remove forces a test change.
- **Test by size:** **small** (pure logic, no I/O, constant), **medium** (real DB/process, hermetic), **large** (full stack). Many small, fewer medium, fewest large. Watch the **missing middle** — server/app logic neither unit nor integration covers because each layer assumes the other tests it.
- **Flaky tests are quarantined on sight.** A test that passes/fails without a code change destroys trust in the whole suite. Quarantine immediately (out of the blocking gate, file a fix) — never leave intermittently failing, never delete silently. Small tests must be deterministic: no real clock, randomness, or network.
- **Test code is DAMP, not DRY.** *Descriptive And Meaningful Phrases* over de-duplication. A test must be obvious read in isolation. Applying DRY to tests is a violation, not a virtue (see `change-hygiene-and-code-craft`).

## Common Rationalizations

| Excuse | Reality |
|---|---|
| "I'll write the new feature first, then add tests" | Then the test was fitted to the code, not the requirement. You never watched it fail, so you don't know it tests anything. |
| "It's just a rename, no test needed" | Correct — *if* the name is internal. If it's exported/public, the name was the contract and the rename is behavioral. |
| "I renamed it and had to fix three tests, that's normal" | It isn't. Either you crossed a contract boundary, or those tests were coupled to implementation detail. Reclassify. |
| "The test is wrong now, I'll just update it" | Only if a *requirement* changed — and only after you watched it fail and wrote down why. If you're refactoring, the test caught a real change — investigate. |
| "I'll fix the test in the same commit, it's one line" | A test change hidden in a code commit is the move this skill exists to stop. Its own commit, and a "Test changes" note. |
| "I tested the happy path, that's enough" | A rule isn't tested until the deny case is too. |
| "This deny-test passes now, great, ship it" | A forbidden action succeeding is a security regression, not progress. |
| "The test is flaky, just re-run CI" | Flakiness masks real bugs and trains everyone to ignore failures. Quarantine and fix. |
| "Let me DRY up these tests with a shared helper" | Tests are DAMP. Duplication that aids in-place clarity stays. |

## Red Flags — STOP

- Writing production code for new behavior before a failing test exists
- A structural change whose diff also touches test files
- Renaming a public/exported name in place instead of add-and-deprecate
- Editing a test during a refactor to make it green
- Editing an existing test before running the suite against the code change
- A PR that changes an existing test but has no "Test changes" section
- A new permission with no deny-case test
- Re-baselining a snapshot/assertion without understanding why it changed
- A test with a real `sleep`, `Date.now()`, random data, or network call
- Refactoring test code to remove duplication at the cost of readability

Full rationale: Article IV of the constitution, bundled at `engineering-constitution/references/engineering-constitution.md`. For the GraphQL/route contract specifics see `graphql-contract-testing`.
