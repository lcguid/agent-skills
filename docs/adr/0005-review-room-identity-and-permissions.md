---
status: accepted
date: 2026-12-21
---

# The review room: a Claude identity with its own link, and one permission table

The `review-room` skill serves a review page from the leader's machine. Two decisions in it are hard to undo, because every stored comment and every handler depends on them. First, Claude acts on the page as its own person, "Claude", with its own secret link that `new` creates; the leader link is never Claude's. Second, every rule about who may do what lives in one table, `PERMISSIONS` in `scripts/review_room.py`, plus the round-state table `WRITERS_WHILE`. Every handler asks `allowed()` before it acts, and the page reads the list of what it may do (`can`) from the server.

## Decisions

- **A separate Claude identity (#11).** Each comment and reply carries the name and the link (`by`) of its author. Claude's replies say "Claude", so nobody reads them as the leader's words. Actions that only Claude takes, such as drafting the final input, proposing a change, setting the workflow step and finishing a review, are refused for the leader link, and the reverse holds too: Claude cannot pick an option, submit or apply a change. A leaked page link never lets someone act as Claude.
- **One permission table (#14).** Each action names the roles that may take it and the refusal text, in one place. A new action is one line in the table, one test row in the role × action matrix (leader, Claude, invited, revoked, wrong link, no link), and a check in its handler. The page never decides a permission; it only hides what the `can` list does not allow, and the server refuses the request anyway.

## Considered Options

- **Claude uses the leader's link.** Rejected: Claude's replies would show the leader's name, the server could not tell the leader's pick from Claude's, and a rule such as "only the leader submits" could not hold.
- **No link for Claude: the commands edit the data files.** Rejected: the commands would skip every permission and validation rule, and two writers would race the server on the same files. Claude's commands go through the same HTTP interface as the page.
- **A check written into each handler.** This was the state before #14. Rejected: the leader-only check was repeated in several handlers, a new action could forget it, and no single test could show the whole rule set.
- **Permissions decided in the page.** Rejected: the page runs in each reader's browser, so anyone can change it. The server is the only place a rule holds.

## Consequences

- Adding a role, for example a hosted-page commenter in a later version, means one new column in the table and in the test matrix, not a change to each handler.
- The exact `can` list changes whenever an action is added, so tests that compare it exactly change too; such a change is recorded under "Test changes" in the PR.
- Reviews made before #11 have no Claude link. The commands then say so and ask for a new review; there is no migration.
