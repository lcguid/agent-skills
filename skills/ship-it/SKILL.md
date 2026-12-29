---
name: ship-it
description: Use when picking up a GitHub issue to work on, or when work is ready to ship — claim the ticket, create its branch and worktree, build it test-first, open the PR, wait for human approval, merge, and clean up. Triggers — "work on #42", "pick up the next ticket", "ship it", "open a PR", "it's approved", "merge it".
---

# Ship It

## Overview

One ticket, one branch, one worktree, one PR. This skill runs that whole path, so the human gives two commands ("work on #42", then "ship it") and one approval, and the agent does the rest.

```text
Claim → Branch + worktree → Build → Open PR → Human approval → Merge → Clean up
agent   agent                agent   agent     HUMAN            agent   agent
```

Four rules hold the whole way through:

- **Every change goes through a branch and a PR.** Never push to `main`. The PR is what CI gates and what produces a preview.
- **A red suite never becomes a PR.**
- **The merge waits for a human approval.** GitHub does not let a PR's author approve it, and the agent acts with the user's login — so approval is a signal only the human can give (Phase 5).
- **Shipping ends at the preview.** Promotion to staging and production belongs to the project's delivery skill, not to this one. Phases 5–6 are git hygiene, not deployment.

## When to Use

- "Work on #42", "pick up the next ticket", "start the ticket about CSV export" → Phase 1.
- "Ship it", "push", "open a PR" after work on a ticket is done → Phase 4.
- "It's approved", "merge it", "approved" for an open PR → Phase 5.
- Work with no ticket → first create one (`gh issue create`) or ask which issue it belongs to. A PR always closes an issue.

## When NOT to Use

- The repo has no GitHub remote, or `gh` is not installed and signed in (`gh auth status`). Say so and stop.
- The user explicitly wants to push straight to `main` — confirm it is intentional first; this skill does not do it.
- The work is a draft the user is not ready to share.
- A commit without a PR — use `conventional-commits-and-releases`.

## Process

**Shell state does not survive between commands.** Start every phase by setting the values again from the issue number. This block works from the main checkout and from any worktree:

```bash
N=42                                                         # the issue number
ROOT=$(git worktree list --porcelain | sed -n '1s/^worktree //p')   # the main checkout
REPO=$(gh repo view --json nameWithOwner -q .nameWithOwner)
BRANCH=$(git -C "$ROOT" for-each-ref --format='%(refname:short)' "refs/heads/*/$N-*" | head -1)
WT=$(git worktree list --porcelain | while read -r key value; do     # the branch's worktree
  case "$key $value" in
    "worktree "*) path=$value ;;
    "branch refs/heads/$BRANCH") echo "$path" ;;
  esac
done)
```

`BRANCH` and `WT` are empty until Phase 2 creates them. If a later phase finds them empty, stop and find out why; never run a command with an empty value.

### Phase 1: Claim the ticket

```bash
gh issue view "$N" --json number,title,state,assignees,labels,body
```

Stop and tell the user if any of these is true:

- The issue is closed.
- It is assigned to someone other than you.
- It is blocked by an open issue:
  `gh api "repos/$REPO/issues/$N/dependencies/blocked_by" -q '.[] | select(.state=="open") | "#\(.number) \(.title)"'`
- It has the label `ready-for-human` or `needs-info`.

Claim it, then check the claim. GitHub has no lock, so read the assignees back:

```bash
gh label list --limit 200 --json name -q '.[].name' | grep -qxF in-progress \
  || gh label create in-progress --description "Claimed; work has started"   # create only if missing
gh issue edit "$N" --add-assignee @me --add-label in-progress --remove-label ready-for-agent
gh issue view "$N" --json assignees -q '.assignees[].login'
```

If another person's login appears next to yours, someone claimed it at the same time: remove yourself (`gh issue edit "$N" --remove-assignee @me`), put the labels back, and ask the user.

### Phase 2: Branch and worktree

Pick the branch type from the issue: `bug` → `fix`, `enhancement` → `feat`, otherwise the closest Conventional Commit type. Make a short slug from the title. The branch name must contain `/$N-`, because every later phase finds it that way.

```bash
git -C "$ROOT" fetch origin main
git -C "$ROOT" worktree add -b "feat/$N-csv-export" "$ROOT-wt/$N" origin/main
```

All work for this ticket happens in `$ROOT-wt/$N`. The main checkout stays untouched, so other work — the user's, or another agent's — goes on in parallel.

If the work already exists in the main checkout (the user started without a ticket), do not move it and do not switch branches there: commit it on its own branch in place, and in Phase 6 skip the worktree steps and leave that branch alone.

### Phase 3: Build

1. **Read the ticket body** — the agent brief and its acceptance criteria are the spec.
2. **Risk check** (`engineering-constitution`). If the change is a one-way door or has a large blast radius and the ticket holds no approved design, stop: ask the user to run `/grill-with-docs` first.
3. **Build test-first** with `mattpocock-skills:tdd`, at seams agreed with the user. If a change breaks an existing test, follow `tests-as-a-control`: let it fail, decide why, and change the test only in its own commit.
4. Run typecheck and single test files often; run the full suite at the end.
5. **Review before the PR** with `mattpocock-skills:code-review`, against `origin/main`, and **give it issue #N as the spec source** — it does not find the issue by itself unless a commit names it. Its standards axis reads `CODING_STANDARDS.md`. Fix what it finds, or say in the PR body why not.

The user may build the ticket themselves with `/implement #N` instead. That is fine — continue at Phase 4 in the same worktree.

### Phase 4: Open the PR

**A red suite never becomes a PR.** In `$WT`, run the full suite. If anything fails, report it and stop.

Commit with `conventional-commits-and-releases`: structural changes and behavioral changes in separate commits; test changes in their own commits. No AI attribution.

```bash
git -C "$WT" push -u origin "$BRANCH"
```

Write the PR body with `mattpocock-skills:pr` (Summary, Evidence, Merge Danger — door and blast radius), and add:

- `## Test changes` — only if an existing test changed: each test, its failure output, and the reason.
- `Closes #N` — on its own line, so the merge closes the ticket and the project board moves it to Done.

```bash
gh pr create --base main --head "$BRANCH" \
  --title "feat(reports): add CSV export" --body-file /tmp/pr-body.md
sleep 15                                   # checks take a moment to register
gh pr checks "$BRANCH" --watch
```

If `gh pr checks` says no checks were reported, wait and run it again — that means CI has not started, not that it passed. The PR title is the squash commit that ships, so it must be a valid Conventional Commit. If the project deploys a per-PR preview, wait for it and confirm it is reachable — a PR nobody can review is not shipped.

Then give the user the PR link and ask for approval.

### Phase 5: Wait for approval, then merge

**Never post `/approve` yourself.** You act with the user's login, so GitHub cannot tell your comment from theirs; the only guard is that you never write one. Then read the PR:

```bash
gh pr view "$BRANCH" --json headRefOid,reviewDecision,latestReviews,comments,mergeable,mergeStateStatus,commits
```

Merge only when **all** of these are true:

- **A human approved the current head commit.** Any one of: the user said "approved" or "merge it" in this session *after* the last push; a review with state `APPROVED` from someone other than the author, submitted after the last commit; or a `/approve` comment from the user created after the last commit. An approval older than the last push does not count — ask again.
- **CI is green on that commit:** `gh pr checks "$BRANCH"` shows every check passing.
- **The PR is clean:** `mergeable` is `MERGEABLE` and `mergeStateStatus` is `CLEAN`. Right after a push, `mergeable` can read `UNKNOWN`; wait and read it again.

If a check fails or the branch conflicts, fix it on the branch, push, and ask for approval again.

Lock the merge to the commit that was approved, so a later push cannot slip in:

```bash
SHA=$(gh pr view "$BRANCH" --json headRefOid -q .headRefOid)
gh pr merge "$BRANCH" --squash --match-head-commit "$SHA"
```

Do not pass `--delete-branch`: it switches the checkout it runs in, and the worktree still holds the branch. Phase 6 deletes it.

### Phase 6: Clean up

Set the values again (top of this section), then check before you delete anything:

```bash
gh pr view "$BRANCH" --json state,headRefOid -q '.state + " " + .headRefOid'   # MERGED <sha>
git -C "$ROOT" rev-parse "$BRANCH"                                               # must equal <sha>
git -C "$WT" status --porcelain                                                  # must be empty
```

If the PR is not `MERGED`, if the local branch has commits the PR did not merge, or if the worktree holds uncommitted or untracked files, stop and tell the user. Never use `--force` to get past these checks.

```bash
git -C "$ROOT" worktree remove "$WT"
git -C "$ROOT" branch -D "$BRANCH"                  # squash-merged, so -d refuses
git -C "$ROOT" push origin --delete "$BRANCH" 2>/dev/null || true
git -C "$ROOT" fetch --prune origin
# Update the main checkout only if it is on a clean main — never switch the
# user's branch or touch their uncommitted work.
[ "$(git -C "$ROOT" branch --show-current)" = main ] && [ -z "$(git -C "$ROOT" status --porcelain)" ] && git -C "$ROOT" pull --ff-only
gh issue view "$N" --json state -q .state           # CLOSED via "Closes #N"
```

If the issue is still open (for example, the PR body lost its `Closes` line), close it with a comment that links the PR. Report: PR merged, ticket closed, branch and worktree removed.

## Common Rationalizations

| Excuse | Reality |
|---|---|
| "It's a small fix, I'll push to main" | Small fixes break builds too. The PR is the CI gate and the preview. |
| "The suite is mostly green" | A red suite never becomes a PR. Fix it or report it. |
| "The user said ship it, that means merge it" | "Ship it" opens the PR. The merge waits for an explicit approval. |
| "I'll approve it myself, it's my user's account anyway" | Self-approval is the thing GitHub forbids for a reason. Never post `/approve` yourself. |
| "I'll work in the main checkout, it's faster" | The worktree keeps the user's checkout and other tickets untouched. |

## Red Flags

- Pushing to `main`, or merging without a human approval
- Opening a PR with a failing suite
- Claiming a ticket without reading the assignees back
- Merging on an approval older than the last push, or without `--match-head-commit`
- Running a command with an empty `$BRANCH` or `$WT`
- A PR body with no `Closes #N` for a ticket's work
- Leaving a merged branch or worktree behind
