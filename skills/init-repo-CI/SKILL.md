---
name: init-repo-CI
description: Use when setting up a new repository, or retrofitting an existing one, with conventional commits, release-please, CI checks, and the GitHub coordination layer that humans and agents share (labels, issue form, project board, CODING_STANDARDS.md, first ADR) — including adopting the decision docs, specs and idea lists a project already has.
---

# Repository Automation Setup

Scaffold the complete conventional-commits + release-please + CI automation stack in any repository, and the GitHub layer that lets 2–5 people and their agents work from one queue of issues. Works on empty repos and repos with existing content.

## Overview

**Shift Left:** Catch problems as early as possible. A bad commit message caught at PR time costs seconds; the same message polluting release notes costs credibility. Move validation upstream — enforce commit format at PR title, validate configs in CI, catch issues before they reach main.

**Faster is Safer:** Smaller batches and more frequent releases reduce risk. A release with 3 changes is easier to debug than one with 30. Automated releases build confidence in the release process itself.

This skill sets up the enforcement mechanism: PR title validation ensures every merge to main produces a meaningful, parseable commit. Release-please turns those commits into automated releases with changelogs. CI catches config and code issues before merge.

## When to Use

- Starting a new repository and need release automation from day one
- Existing repo has no automated versioning or changelog generation
- Migrating from manual release processes or other release tools
- Repository needs PR title validation and auto-labeling

## When NOT to Use

- Repo already has release-please or an equivalent configured: keep it — skip Steps 3a and 3b and the release job in 3d, and run the rest
- Monorepo with incompatible release tooling (e.g., Lerna with independent versioning already working)
- Repo is a fork where upstream controls the release process

## Process

### Step 1: Gather Configuration

Ask the user for these values before generating any files:

| Parameter | Default | Description |
|-----------|---------|-------------|
| `PROJECT_NAME` | (required) | Human-readable project name for docs |
| `INITIAL_VERSION` | `0.1.0` | Starting semantic version. In an existing repository, take the current version from the latest tag or release manifest; never reset it. |
| `RELEASE_TYPE` | `simple` | `simple` (single-package) or `node` / `python` / etc. |
| `REPO_LAYOUT` | `single` | `single` (one package at root) or `monorepo` (multiple packages) |
| `PACKAGE_PATHS` | `.` | For monorepo: comma-separated paths like `packages/api,packages/ui` |
| `DEPENDABOT_ECOSYSTEMS` | `github-actions` | Comma-separated: `github-actions`, `npm`, `pip`, `cargo`, etc. |
| `DEFAULT_BRANCH` | `main` | Branch that triggers releases |
| `VERIFY_COMMAND` | (detect) | The one command that proves the work: e.g. `npm test && npm run typecheck`, `just test`, `cargo test` |
| `LIFECYCLE_MODE` | `pre-launch` | `pre-launch` (rules written now, activated on trigger) or `production` (real users) |
| `ENFORCEMENT_MODE` | (detect) | `enforced` if branch rules are available (public repo, or a paid plan); `advisory` for a private repo on a free plan |
| `STACK_PROFILE` | (ask) | For each Tier 2 role in the constitution, the skill that fills it (e.g. data path → `postgres-postgraphile-rls-and-sql`), and the Tier 2 articles the project drops |
| `PROJECT_BOARD` | `yes` | Create one GitHub Project for the repo |

**Detect `VERIFY_COMMAND`** from `package.json` scripts (`test`, `typecheck`, `lint`), a `Justfile` or `Makefile` `test` recipe, or the language default. Confirm it with the user — it goes into `CLAUDE.md`, and it is the single most useful line there.

**Detect the right `RELEASE_TYPE` automatically:**
- `package.json` exists → suggest `node`
- `setup.py` or `pyproject.toml` exists → suggest `python`
- `Cargo.toml` exists → suggest `rust`
- None of the above → suggest `simple`

### Step 2: Detect Existing Files

Before creating anything, check for conflicts:

```bash
for f in .github/workflows/pull-request.yml .github/workflows/main-branch.yml \
         .github/release-please-config.json .release-please-manifest.json \
         .github/dependabot.yml .github/pull_request_template.md docs/DEVELOPMENT.md \
         .github/ISSUE_TEMPLATE/agent-task.yml CODING_STANDARDS.md CLAUDE.md AGENTS.md \
         .claude/settings.json docs/adr docs/decisions docs/rfcs docs/specs docs/plans docs/superpowers .scratch \
         TODO.md ROADMAP.md BACKLOG.md; do
  [[ -e "$f" ]] && echo "EXISTS: $f"
done
```

If the repository already keeps decision docs, specs, plans or idea lists (any of the folders or files above, or similar ones), run **Step 9 (adopt existing records) before 3m**, so the first ADR gets the next free number.

If files exist, show a diff of what would change and ask before overwriting. Don't silently overwrite — existing files may contain project-specific customizations.

### Step 3: Create Configuration Files

Create files in this order (dependencies flow top-down):

#### 3a. `.github/release-please-config.json`

**Single-package:**
```json
{
  "release-type": "{{RELEASE_TYPE}}",
  "bump-minor-pre-major": true,
  "bump-patch-for-minor-pre-major": false,
  "initial-version": "{{INITIAL_VERSION}}",
  "packages": {
    ".": {}
  }
}
```

**Monorepo:** Replace `packages` with one entry per path:
```json
{
  "packages": {
    "packages/api": { "release-type": "node" },
    "packages/ui": { "release-type": "node" }
  }
}
```

Each monorepo package gets its own `release-type` — ask the user per package if they differ.

#### 3b. `.release-please-manifest.json`

**Single-package:**
```json
{
  ".": "{{INITIAL_VERSION}}"
}
```

**Monorepo:** One entry per package path, each with its own version.

#### 3c. `.github/workflows/pull-request.yml`

```yaml
name: Pull Request Validation

on:
  pull_request:
    types: [opened, edited, synchronize, reopened]

permissions:
  pull-requests: write
  contents: read
  statuses: write

jobs:
  validate-pr-title:
    name: Validate PR Title
    runs-on: ubuntu-latest
    steps:
      - uses: amannn/action-semantic-pull-request@v6
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
        with:
          types: |
            feat
            fix
            docs
            chore
            refactor
            test
            ci
          requireScope: false
          subjectPattern: ^[a-z].+$
          subjectPatternError: |
            The subject "{subject}" found in the pull request title "{title}"
            didn't match the configured pattern. Please ensure that the subject
            starts with a lowercase character (per conventional commits).

  auto-label:
    name: Auto Label PR
    runs-on: ubuntu-latest
    steps:
      - name: Label based on PR title
        uses: actions/github-script@v8
        with:
          script: |
            const title = context.payload.pull_request.title;
            const labelMap = {
              'feat': 'enhancement',
              'fix': 'bug',
              'docs': 'documentation',
              'chore': 'chore',
              'refactor': 'refactor',
              'test': 'test',
              'ci': 'ci'
            };
            for (const [type, label] of Object.entries(labelMap)) {
              if (title.startsWith(`${type}:`) || title.startsWith(`${type}(`)) {
                await github.rest.issues.addLabels({
                  owner: context.repo.owner,
                  repo: context.repo.repo,
                  issue_number: context.payload.pull_request.number,
                  labels: [label]
                });
                break;
              }
            }

  no-ai-attribution:
    name: No AI Attribution
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v6
        with:
          fetch-depth: 0
      - name: Scan commit messages and PR body
        env:
          PR_BODY: ${{ github.event.pull_request.body }}
          BASE_SHA: ${{ github.event.pull_request.base.sha }}
          HEAD_SHA: ${{ github.event.pull_request.head.sha }}
        run: |
          # Trailer/footer forms only: a commit that merely mentions Claude or
          # Anthropic in prose is fine. Human Co-authored-by trailers are fine.
          #
          # The two alternatives carry different trust. "anthropic" as a whole word
          # anywhere on the line is conclusive, because no person is named Anthropic
          # -- the \b matters, or philanthropic and misanthropic match too. A model
          # name only counts inside the display name, before the "<", so a human
          # named Claude at a domain containing one of those words is not blocked.
          PAT='^[[:space:]]*Co-authored-by:([^<]*Claude[^<]*\b(Code|Opus|Sonnet|Haiku|Fable)\b|.*\banthropic\b)|Generated with \[?(Claude|Anthropic)'
          fail=0
          if git log --format='%B' "$BASE_SHA..$HEAD_SHA" | grep -Eiq "$PAT"; then
            echo "::error::AI attribution found in a commit message on this branch"
            fail=1
          fi
          if printf '%s' "$PR_BODY" | grep -Eiq "$PAT"; then
            echo "::error::AI attribution found in the PR description"
            fail=1
          fi
          [ "$fail" -eq 0 ] && echo "No AI attribution found."
          exit $fail

  test-changes:
    name: Test Changes
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v6
        with:
          fetch-depth: 0
      - name: Require a "Test changes" note when an existing test changes
        env:
          PR_BODY: ${{ github.event.pull_request.body }}
          BASE_SHA: ${{ github.event.pull_request.base.sha }}
          HEAD_SHA: ${{ github.event.pull_request.head.sha }}
        run: |
          # An EXISTING test file that this PR modifies, renames or deletes
          # (tests-as-a-control). New test files need no note.
          TEST_PAT='(^|/)(tests?|__tests__|specs?)/|\.(test|spec)\.[cm]?[jt]sx?$|_test\.[a-z]+$|(^|/)test_[^/]*\.py$'
          changed=$(git diff --name-status "$BASE_SHA...$HEAD_SHA" | grep -E '^[MDRT]' | cut -f2 | grep -E "$TEST_PAT" || true)
          if [ -z "$changed" ]; then echo "No existing test changed."; exit 0; fi
          echo "Existing tests changed:"; echo "$changed"
          # Ignore HTML comments, so the template's own hint never counts.
          if printf '%s\n' "$PR_BODY" | perl -0pe 's/<!--.*?-->//gs' | grep -qiE '^#+[[:space:]]*Test changes'; then exit 0; fi
          echo "::error::This PR changes existing tests. Add a '## Test changes' section to the PR body: each test, its failure output, and why the new expectation is right."
          exit 1

  ci-checks:
    name: CI Checks
    runs-on: ubuntu-latest
    continue-on-error: true
    steps:
      - uses: actions/checkout@v6
      - name: Validate YAML syntax
        run: |
          sudo apt-get update && sudo apt-get install -y yamllint
          find . -name "*.yml" -o -name "*.yaml" | while read file; do
            echo "Checking $file"
            yamllint -d "{extends: default, rules: {line-length: disable}}" "$file" || true
          done
```

**`Test Changes` ships blocking from day one.** It enforces the `tests-as-a-control` rule that a broken existing test is changed only with a written reason. It has no false positives on new tests, because it looks only at files that existed before the PR (modified, renamed or deleted). Adjust `TEST_PAT` if the project keeps tests somewhere unusual.

**`No AI Attribution` ships blocking from day one** — it matches trailer and
footer forms, not prose, so it does not go through the graduation path below.

It does have a false-positive surface, and it is narrow but real: the check
blocks a merge, so anything it wrongly matches stops a human contributor. The
pattern above is written to avoid the cases found so far — a person named Claude,
a domain containing "philanthropic" — but a contributor whose *surname* is Sonnet,
Opus or Fable still matches. That is unfixable in ERE, which has no lookahead.
If you need it airtight, lift the pattern into a small script with the false-positive
cases as tests, and have the workflow call the script.

**CI check graduation path:**
1. Deploy with `continue-on-error: true` (informational, non-blocking)
2. Validate the checks pass on 3-5 real PRs
3. Remove `continue-on-error` and add to branch protection required checks
4. Add project-specific checks (lint, test, build) as the codebase grows

**No gate can be skipped.** If lint fails, fix lint — don't disable the rule. If a test fails, fix the code — don't skip the test. When CI fails, feed the failure output to your agent and fix it before pushing again.

#### 3d. `.github/workflows/main-branch.yml`

```yaml
name: Release Automation

on:
  push:
    branches:
      - {{DEFAULT_BRANCH}}

permissions:
  contents: write
  pull-requests: write

jobs:
  release-please:
    name: Release Please
    runs-on: ubuntu-latest
    outputs:
      release_created: ${{ steps.release.outputs.release_created }}
      tag_name: ${{ steps.release.outputs.tag_name }}
    steps:
      - uses: googleapis/release-please-action@v4
        id: release
        with:
          config-file: .github/release-please-config.json
          manifest-file: .release-please-manifest.json

  update-major-tag:
    name: Update Major Version Tag
    needs: release-please
    if: ${{ needs.release-please.outputs.release_created == 'true' }}
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - uses: actions/checkout@v6
        with:
          ref: ${{ needs.release-please.outputs.tag_name }}
      - name: Update major version tag
        env:
          TAG_NAME: ${{ needs.release-please.outputs.tag_name }}
        run: |
          MAJOR_TAG=$(echo "$TAG_NAME" | sed 's/^\(v[0-9]*\).*/\1/')
          git config user.name "github-actions[bot]"
          git config user.email "github-actions[bot]@users.noreply.github.com"
          git tag -fa "$MAJOR_TAG" -m "Update $MAJOR_TAG tag to $TAG_NAME"
          git push origin "$MAJOR_TAG" --force
```

> **The token decides whether every release needs a manual click.** With the
> default `GITHUB_TOKEN` above, the release PR is authored by
> `github-actions[bot]`, and GitHub's recursion guard refuses to run workflows
> for it. The PR's own required checks then sit at `action_required`, and
> because branch protection requires those checks, the release cannot merge
> until a human approves the run — every release, forever. To avoid it, mint a
> token from a GitHub App you own and hand it to the action:
>
> ```yaml
>       - uses: actions/create-github-app-token@v2
>         id: app-token
>         with:
>           app-id: ${{ vars.RELEASE_APP_ID }}
>           private-key: ${{ secrets.RELEASE_APP_PRIVATE_KEY }}
>       - uses: googleapis/release-please-action@v4
>         id: release
>         with:
>           token: ${{ steps.app-token.outputs.token }}
>           config-file: .github/release-please-config.json
>           manifest-file: .release-please-manifest.json
> ```
>
> A fine-grained PAT with Contents and Pull requests write works identically but
> expires — and when it does, releases silently revert to needing approval with
> no obvious cause. Staying on the default token is a legitimate choice for a
> low-volume repo; record the click as a known cost in the first ADR
> rather than leaving the next person to rediscover it.



#### 3e. `.github/dependabot.yml`

Generate one `updates` entry per ecosystem:

```yaml
version: 2
updates:
  - package-ecosystem: "github-actions"
    directory: "/"
    schedule:
      interval: "weekly"
    open-pull-requests-limit: 5
    labels:
      - "dependencies"
    commit-message:
      prefix: "chore"
      include: "scope"
```

The `commit-message` config ensures Dependabot PRs conform to conventional commits automatically (e.g., `chore(deps): bump actions/checkout from v5 to v6`).

#### 3f. `.github/pull_request_template.md`

The sections match the `mattpocock-skills:pr` skill, so a PR written by a person and one written by an agent read the same:

```markdown
## Summary

<!-- The smallest view that makes the change clear: pseudocode, a call tree, a file tree, or a diagram. Say why, not only what. -->

## Evidence

- **Before:** <!-- output, screenshot, or failing test run -->
- **After:** <!-- output, screenshot, or passing test run -->

## Merge Danger

**Door:** <!-- one-way or two-way: can a revert undo it? -->

**Blast Radius:** <!-- one word: what breaks, for whom, if it is wrong -->

<!-- Only if this PR changes an existing test, add a "Test changes" heading
     here, then one line per test: the test, its failure output, and why the
     new expectation is right. CI fails the PR without it. -->

Closes #
```

The Summary must say *why*: the diff already says what. `Closes #N` closes the issue on merge, and the project board moves it to Done.

#### 3g. `.gitignore` (if missing)

Check if a `.gitignore` exists. If not, create one appropriate to the project:

```
# Dependencies
node_modules/

# Build output
dist/
build/
.next/

# Environment
.env
.env.local
*.pem

# IDE
.idea/

# OS
.DS_Store
Thumbs.db
```

Adapt to the detected stack. Never commit `node_modules/`, `.env`, or build artifacts.

#### 3h. `docs/DEVELOPMENT.md`

Generate a development guide covering:

- **Work starts from an issue** — every change has a GitHub issue. Labels say who can take it: `ready-for-agent`, `ready-for-human`, `in-progress` (claimed). Claim by assigning yourself; an agent uses the `ship-it` skill.
- **Branch workflow** — Trunk-based dev: short-lived branches (1-3 days), one per issue, merged back quickly. Branch naming: `<type>/<issue>-<slug>`, e.g. `feat/42-csv-export`, `fix/57-null-total`.
- **Commit discipline** — Commit freely within branches (any format). Only the PR title matters — it becomes the squash-merge commit message on main and appears in the changelog.
- **PR title format** — Table of types: `feat`, `fix`, `docs`, `chore`, `refactor`, `test`, `ci`. Breaking changes: `feat!:` or `BREAKING CHANGE:` in body.
- **Change sizing** — Target ~100 lines per PR. ~300 acceptable for single logical changes. ~1000+ must be split. Separate refactoring from feature work — they are different changes.
- **PR descriptions** — First line: short, imperative, standalone. Body: what is changing and *why*. Anti-patterns: "Fix bug", "Update file", "Phase 1".
- **Automated checks** — PR title validation, No AI Attribution and Test Changes (required, block merge), auto-labeling (informational), CI checks (initially non-blocking, graduated to required).
- **Approval and merge** — a human approves every PR. GitHub does not let a PR's author approve it, so when an agent opened the PR with your login, approve by telling the agent, or by commenting `/approve` on the PR.
- **Release process** — release-please creates release PR → merge → GitHub release + tags + changelog. Version progression: pre-1.0 (`feat` → minor, `fix` → patch) vs post-1.0 (`feat` → minor, `fix` → patch, `BREAKING CHANGE` → major).
- **Troubleshooting** — Common issues: PR title validation fails (edit title), CI check failures, merge blocked (check required statuses).

Use `{{PROJECT_NAME}}` in headings.

#### 3i. `.github/ISSUE_TEMPLATE/agent-task.yml`

An issue form that produces an agent-ready ticket. Its fields match the agent brief that `mattpocock-skills` triage writes: behavior, not file paths, because paths go stale.

```yaml
name: Task
description: A piece of work a person or an agent can pick up
labels: [needs-triage]
body:
  - type: textarea
    id: what
    attributes:
      label: What to build
      description: The behavior, from the user's side. No file paths or line numbers.
    validations:
      required: true
  - type: textarea
    id: acceptance
    attributes:
      label: Acceptance criteria
      description: One checkbox per testable result.
      value: |
        - [ ]
    validations:
      required: true
  - type: textarea
    id: out-of-scope
    attributes:
      label: Out of scope
  - type: input
    id: blocked-by
    attributes:
      label: Blocked by
      description: "Issue numbers, e.g. #12, #15 — or leave empty"
  - type: textarea
    id: context
    attributes:
      label: Context
      description: Links to the spec issue, ADRs in docs/adr/, or GLOSSARY.md terms.
```

#### 3j. `CODING_STANDARDS.md`

Copy the template that ships with the `engineering-constitution` skill. The `mattpocock-skills:code-review` skill reads this file on every review, and a rule in it overrides the review's default code smells.

```bash
for base in .claude/skills ~/.claude/skills; do
  t="$base/engineering-constitution/templates/CODING_STANDARDS.md"
  [ -f "$t" ] && cp "$t" CODING_STANDARDS.md && break
done
```

If the skill is not installed, write the file from the rules in `engineering-constitution` (Articles IV–VI). Show it to the user; it is theirs to edit.

#### 3k. `CLAUDE.md` (or `AGENTS.md`)

Edit whichever of the two exists; create `CLAUDE.md` only if neither does. Keep it short — navigation and the facts an agent cannot find in the repo. Add:

```markdown
## Verify

`{{VERIFY_COMMAND}}` — run it before every PR. A red result never becomes a PR.

## Communication

Write to people in plain English, in the spirit of ASD-STE100 Simplified Technical English: short sentences, active voice, one instruction per sentence, and a concrete example for each abstract point. Use it where it makes the text clearer; the full specification is not required.

## Where things are

- Coding standards: `CODING_STANDARDS.md` (read by code review)
- Decisions: `docs/adr/` · Domain terms: `GLOSSARY.md`
- Work: GitHub Issues — labels `ready-for-agent`, `ready-for-human`, `in-progress`, `deferred`
```

`/setup-matt-pocock-skills` (Step 8) later adds its own `## Agent skills` block to the same file.

#### 3l. `.claude/settings.json` — a shared allowlist

Pre-approve the read-only commands every session runs, so nobody reaches for "skip permissions". Merge into an existing file; never replace it.

```json
{
  "permissions": {
    "allow": [
      "Bash(gh issue view:*)",
      "Bash(gh issue list:*)",
      "Bash(gh pr view:*)",
      "Bash(gh pr checks:*)",
      "Bash(gh pr diff:*)",
      "Bash(git status:*)",
      "Bash(git diff:*)",
      "Bash(git log:*)"
    ]
  }
}
```

Add the `VERIFY_COMMAND` too (for example `"Bash(npm test:*)"`). Do not pre-approve anything that writes: merges, pushes and issue edits stay behind a prompt.

#### 3m. `docs/adr/NNNN-project-profile.md` — the first ADR

Use the next free number in `docs/adr/` (`0001` in a new repo). The constitution requires this ADR to state the project's modes and stack profile (Articles VIII, XX):

```markdown
---
status: accepted
date: {{TODAY}}
---

# Project profile

{{PROJECT_NAME}} runs in **{{LIFECYCLE_MODE}}** mode with **{{ENFORCEMENT_MODE}}** merge enforcement.

## Stack profile

| Tier 2 role | Filled by |
|---|---|
| {{e.g. Data path and final enforcement (XIII, XIV)}} | {{e.g. `postgres-postgraphile-rls-and-sql`}} |
| {{...one row per role the project uses}} | |

Dropped Tier 2 articles: {{e.g. "XV — no client/server contract; this is a CLI"}}, or "none".

## Consequences

- Enforcement: {{"CI blocks merge through branch rules" or "CI reports; the gate is discipline, because branch rules are unavailable on this plan — making the repo public or upgrading moves it to enforced"}}.
- Lifecycle: {{"canary, zero-downtime migrations and formal incident process are written now and activate on the first real users" or "all operating rules are active"}}.

## Considered Options

- {{The other lifecycle or enforcement mode, and why not}}
```

### Step 4: Branch Protection Recommendations

After file creation, present these as manual steps (not auto-applied):

```
Recommended GitHub branch protection settings for {{DEFAULT_BRANCH}}:
  ✓ Require pull request before merging
  ✓ Require status checks: "Validate PR Title", "No AI Attribution", "Test Changes"
  ✓ Require branches to be up to date
  ✓ Allow only squash merging
  ✓ Require linear history
```

Branch rules need a public repository or a paid plan. On a private repository on a free plan, GitHub does not enforce them: the project is in `advisory` mode, and its first ADR says so (3m).

**Why squash merge:** Branch history (WIP commits, fixups, experiments) is preserved in the PR. Main gets a clean, meaningful, linear log where every commit is a conventional commit. This is what makes release-please and `git log --oneline` useful.

### Step 5: Enable Workflow Permissions

Release-please needs permission to create pull requests via GitHub Actions. This is **disabled by default** on new repositories and will cause the Release Automation workflow to fail with:

> `GitHub Actions is not permitted to create or approve pull requests.`

Ask the user before you change the setting, then set it through the API:

```bash
gh api -X PUT repos/{{owner}}/{{repo}}/actions/permissions/workflow \
  -f default_workflow_permissions=write -F can_approve_pull_request_reviews=true
gh api repos/{{owner}}/{{repo}}/actions/permissions/workflow    # check: write, true
```

If the call fails (for example, an organization policy locks the setting), ask the user to set it in the web interface instead:

```
GitHub repo → Settings → Actions → General → Workflow permissions:
  ✓ Read and write permissions (required for release-please to push changelog commits)
  ✓ Allow GitHub Actions to create and approve pull requests (required for release PRs)
```

This step must be completed before the first push to `{{DEFAULT_BRANCH}}`, or release-please will fail on every push until it's enabled.

### Step 6: Verify

```bash
# Validate YAML syntax
yamllint .github/workflows/*.yml .github/dependabot.yml

# Validate JSON
python3 -c "import json; json.load(open('.github/release-please-config.json'))"
python3 -c "import json; json.load(open('.release-please-manifest.json'))"
python3 -c "import json; json.load(open('.claude/settings.json'))"
yamllint .github/ISSUE_TEMPLATE/agent-task.yml

# Check file existence
ls -la .github/workflows/pull-request.yml .github/workflows/main-branch.yml \
       .github/release-please-config.json .release-please-manifest.json \
       .github/dependabot.yml .github/pull_request_template.md docs/DEVELOPMENT.md \
       .github/ISSUE_TEMPLATE/agent-task.yml CODING_STANDARDS.md CLAUDE.md docs/adr/
```

### Step 7: Bootstrap Strategy (Existing Repos)

For repos with existing content, the file creation must be done carefully:

1. **First commit:** Direct push to main — `chore: add repository automation` with all config files. This bootstraps the system so PRs can be validated going forward.
2. **Or, feature branch:** Create a `chore/repo-automation` branch, add all files, open a PR titled `chore: add repository automation`. This is cleaner but requires the PR validation workflow to already be on main (chicken-and-egg).

**Recommended:** Direct push for the initial commit, then all subsequent changes go through the PR workflow. This avoids the chicken-and-egg problem. Confirm with the user before the direct push — it is the only one.

### Step 8: The GitHub Coordination Layer

Issues are the one queue that people and agents share. Labels carry the state; the project board is for people to look at, and GitHub's built-in automations keep it current, so no agent needs to edit it.

**Labels.** The issue form, `CLAUDE.md`, `DEVELOPMENT.md` and `ship-it` use these names, so create them now — `/setup-matt-pocock-skills` creates triage labels only in some setups. When it asks, keep its default label names.

```bash
create_label() {  # name, description — create only if missing; never overwrite
  local name desc; read -r name desc <<<"$*"
  gh label list --limit 200 --json name -q '.[].name' | grep -qxF "$name" || gh label create "$name" --description "$desc"
}
create_label needs-triage    "Not evaluated yet"
create_label needs-info      "Waiting on the reporter"
create_label ready-for-agent "Fully specified; an agent can take it"
create_label ready-for-human "Needs a person: judgment, access, or design"
create_label wontfix         "Will not be done; closed with the reason"
create_label in-progress     "Claimed; work has started"
create_label deferred        "Idea or concern for later; the body names the trigger that makes it active"
```

If a label exists with the same name but another meaning, show it to the user and ask; do not change it.

**Project board** (if `PROJECT_BOARD` is `yes`). It needs the `project` scope: `gh auth refresh -s project`.

```bash
OWNER={{owner}}; REPO={{owner}}/{{repo}}
NUM=$(gh project create --owner "$OWNER" --title "{{PROJECT_NAME}}" --format json --jq .number)
gh project link "$NUM" --owner "$OWNER" --repo "$REPO"
gh project field-create "$NUM" --owner "$OWNER" --name Size --data-type SINGLE_SELECT --single-select-options "S,M,L"
gh project field-create "$NUM" --owner "$OWNER" --name Priority --data-type SINGLE_SELECT --single-select-options "P1,P2,P3"
```

Then ask the user to turn on one automation in the web UI (it has no API): **Project → Workflows → Auto-add to project**, filter `is:issue,pr`. "Item closed" and "Pull request merged" → Done are on by default.

**Method skills.** Tell the user to run `/setup-matt-pocock-skills` in this repo, and to pick GitHub as the tracker. Only a user can start that skill. It records the tracker and the label names in `docs/agents/`, which `triage`, `to-spec` and `to-tickets` read.

### Step 9: Adopt existing records (existing repos only)

A project may already keep decisions, specs, plans or idea lists — in `docs/decisions/`, `docs/rfcs/`, `docs/adr/` in another format, a folder from another agent tool such as `docs/superpowers/`, or files such as `TODO.md` and `ROADMAP.md`. Adopt them once, in their own commit (`docs: adopt existing records`). It can share a PR with the rest of the setup. Ask the user before each group; move only what they choose.

| Existing record | New place |
|---|---|
| A decision that still holds | `docs/adr/NNNN-slug.md`, numbered by date. Keep the full text under a 1–3 sentence summary and a `status:` line. A "rejected alternatives" section becomes "Considered Options". |
| A decision that no longer holds | Not moved. Git history keeps it. |
| An index of decisions | Deleted. Numbered file names and status lines replace it. |
| An open idea, backlog item or known concern | One GitHub issue each, label `deferred`, with the trigger in the body. Leave security details out of public issues; track those where only the team can read them. |
| A spec or plan not yet built | A spec issue (`/to-spec`), then tickets (`/to-tickets`). |
| A spec or plan already built | Deleted (git history keeps it), or kept in `docs/archive/` if the user prefers. |
| Tickets in another tracker (Jira, Linear) | Not copied. Record in the first ADR whether that tracker stays for planning. |

Run this step before 3m, so the project-profile ADR takes the next number after the adopted ones.

## Rationalizations

| Rationalization | Reality |
|-----------------|---------|
| "We'll add automation later" | Automation is cheaper to add on day one than to retrofit. Every PR merged without validation is a commit you may need to rewrite later. |
| "We don't need changelogs yet" | Changelogs are generated free from conventional commits. They cost nothing and provide value to every consumer. |
| "CI checks slow us down" | Non-blocking CI checks don't slow anything — they only inform. Graduate to required after validation through a few real PRs. |
| "Squash merge loses history" | Branch history is preserved in the PR. Main gets a clean, meaningful log. This is the proven DORA high-performance pattern. |
| "We can just tag manually" | Manual tags drift, get forgotten, and lack changelog integration. Automate it. |
| "Monorepo is overkill" | If you picked single-package, the config is minimal. The question was asked, not assumed. |
| "I'll fix the PR title format later" | The validation check exists precisely because everyone says this. Enforce at submission time. |
| "We don't need a .gitignore" | Until `.env` with production secrets gets committed. Set it up immediately. |
| "The project board can wait" | The labels and the issue form are what agents need; the board is cheap once they exist. Do all three together. |
| "CLAUDE.md should explain the architecture" | It should hold what an agent cannot find in the repo: the verify command and where things live. Long files get skimmed. |

## Red Flags

- Skipping the conflict detection step on an existing repo
- Using `release-type: simple` when the repo has a `package.json` (use `node` instead)
- Forgetting to set branch protection after workflows are in place
- Making CI checks required before they've been validated through a few PRs
- No `.gitignore` in the project
- No `VERIFY_COMMAND` line in `CLAUDE.md`
- Replacing an existing `.claude/settings.json` or `CLAUDE.md` instead of merging into it
- Pre-approving commands that write (merge, push, issue edit) in the shared allowlist
- PR descriptions that only say *what* changed without explaining *why*
- Giant PRs (1000+ lines) that should be split into smaller, focused changes
- Combining formatting/refactoring changes with behavior changes in the same PR
