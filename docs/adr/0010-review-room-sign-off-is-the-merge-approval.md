---
status: accepted
date: 2026-12-30
---

# The review room: a sign-off is the merge approval, and a GitHub comment is not

Claude acts on GitHub with the leader's own login. So GitHub cannot tell a comment or an approval that the leader wrote from one that Claude wrote. That is why ship-it forbids Claude ever to write `/approve`: the only guard is that Claude never writes one. Until #102, the leader had to leave the review room to approve a merge, on GitHub or in the terminal.

Now the leader signs off in the review room (spec #101). A **sign-off** names one pull request at exactly one commit. It is the merge approval. The GitHub comment that the server writes after it ("Signed off in the review room by <leader> for commit <sha>") is only a record: a comment like it, alone, never counts, because Claude could have written it.

This is a new way to approve a merge, so it is a security boundary. Each layer below holds on its own:

1. **Only the leader link signs off.** One row in `PERMISSIONS`, `sign_off`, for the role `leader`. Claude's link, an invited link, a revoked link, the Home link and a wrong link get 403 and change nothing (the role × action test in `tests/review_room/test_signoffs.py`). The Home signs off through the review's own leader link, so each review checks only its own people (ADR-0009). Claude reads the sign-offs (`read_signoffs`) but cannot make one, even by mistake.
2. **A sign-off names the exact commit.** The page sends the head commit that the leader read, as 40 hex digits. The server refuses it (409) when the last ticket refresh shows another head commit. Claude merges with `--match-head-commit <that commit>`, so GitHub itself refuses a merge if the branch moved after the refresh.
3. **A new commit voids it.** Each ticket refresh compares the head commit of each signed-off pull request with the signed commit. A different commit, an open pull request whose head commit the refresh could not read, or a pull request closed without a merge, voids the sign-off: when the server cannot confirm the signed commit, the sign-off ends, and the sign-off request comes back with the new commit. A merge ends it as `merged`.
4. **Only green commits.** The server refuses a sign-off unless every check of the head commit passed. A commit with no check yet counts as not green: right after a push, CI may not have started.
5. **The facts come from GitHub, not from the page.** The pull request, its title, its head commit and its checks come from the server's own refresh query, not from the request body. The body only says which pull request and which commit the leader read.
6. **The GitHub comment is an argument list.** The server runs `gh pr comment <number> --repo <owner/name> --body <text>` with an argument list, never a shell, in its own thread with a timeout, so no request waits for GitHub. The repository and the number were checked; the body is one argument. A failed comment is recorded on the sign-off; the sign-off still counts.
7. **Text from GitHub stays text.** The page shows the title and the check names with `textContent`, and builds the commit and the links itself.

## Considered Options

- **A GitHub approval or `/approve` comment.** Rejected: the leader cannot approve their own pull request on GitHub, and Claude, acting with the leader's login, could write the comment.
- **A sign-off that covers the pull request, not a commit.** Rejected: a push after the sign-off would then merge code that the leader never saw.
- **Let the page send the commit and the checks.** Rejected: the leader's browser is not the source of truth for GitHub, and a page from an older poll could carry an old state. The server checks both against its own refresh.
- **Post the GitHub comment in the request.** Rejected: the server never blocks on GitHub. The comment is a record, so a slow or failed `gh` must not stop the sign-off.
- **A second `gh` call for the checks.** Rejected: GitHub's GraphQL quota ran out once. The refresh query reads the head commit and the checks in a second, small connection of open pull requests (at most 2 per ticket), so the query costs about 6 points instead of about 4.

## Consequences

- ship-it's merge step (ticket #107) reads `signoffs`: a `valid` sign-off on the current head commit is the human approval.
- A new kind of sign-off (merge when green, a question, a standing sign-off) adds to the same list and the same permission rows; it never adds a second wake path or a second comment path.
- The refresh is at most one minute old. A sign-off made between a push and the next refresh names the old commit; GitHub refuses the merge of that commit, and the next refresh voids the sign-off.
