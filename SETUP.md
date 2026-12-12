# SETUP.md — instructions for a coding agent

A person asked you to set up **lcguid/agent-skills** for them: on their machine, in a repository, or both. They may start from nothing, or from a way of working they already have. This file is your procedure. Follow it from top to bottom. It is safe to run again: the survey finds what is already done, and you skip it.

What you install, in one line: the person's agent gets house engineering rules (this repository), method skills (the `mattpocock-skills` plugin), and a GitHub-Issues workflow that people and agents share. The [README](README.md) explains why.

## Your rules

1. **Find facts yourself. Ask the person only for decisions.** Read files, run read-only commands, and check versions before you ask anything.
2. **Change nothing until the person accepts your impact and risk analysis** (Phase 1).
3. **Ask one decision at a time.** Give a recommended answer and one sentence of reason, so the person can reply "yes". Use your question tool if you have one. The decisions are listed in [Decisions](#decisions), with their IDs (D1, D2, …).
4. **Say what you will change before you change it.** For a file that exists, show the diff and merge into it. Never replace a file the person edited.
5. **Get an explicit "yes" for each action that is hard to undo** — uninstall, delete, move a folder, push, merge, create issues, change repository settings. A "yes" for one action is not a "yes" for the next one.
6. **Steps only a person can do** — logins, browser settings — are marked **PERSON**. Give the exact command to type, prefixed with `!` so it runs in their session (for example `! gh auth login`). For three or more browser steps in a row, use the `mattpocock-skills:wizard` skill, if it is installed, to write a guided script, and ask the person to run it.
7. **Check every step.** Each step ends with **Done when**. If the check fails, stop, say what failed, and propose a fix.
8. **Write to the person in plain English, in the spirit of ASD-STE100:** short sentences, active voice, one instruction per sentence, a concrete example for each abstract point. The full specification is not required.
9. **Keep a checklist** of the phases and steps, and update it as you go.

---

## Phase 0 — Survey (read only; change nothing)

Learn how the person works today. Record each result. Leave out the repository checks if the current folder is not a git repository with a GitHub remote.

### 0.1 The machine

```bash
uname -s; bash --version | head -1; git --version
gh --version | head -1; gh auth status 2>&1 | head -8        # account, token scopes, git protocol
claude plugin list 2>&1                                       # every installed plugin, its scope, enabled or not
ls -la ~/.claude/skills 2>/dev/null                           # personal skills: links, copies, broken links
find ~/.claude/skills -maxdepth 1 -xtype l 2>/dev/null
cat ~/.claude/CLAUDE.md 2>/dev/null                           # the person's standing instructions
gh repo view lcguid/agent-skills --json nameWithOwner >/dev/null && echo "agent-skills reachable"
```

Use `gh` for this check, not `git ls-remote`: a git config that rewrites HTTPS to SSH makes `git ls-remote` fail in a shell without an SSH key.

If this repository's skills are already installed, keep the clone's path as `CLONE`:

```bash
CLONE=$(dirname "$(dirname "$(readlink -f ~/.claude/skills/ship-it 2>/dev/null)")")
[ -d "$CLONE/skills/engineering-constitution" ] || CLONE=""      # not a clone (e.g. copied skills)
[ -n "$CLONE" ] && git -C "$CLONE" remote get-url origin
```

Also note every **real folder** (not a link) in `~/.claude/skills` whose name matches a skill in this repository: a copy the person may have edited.

### 0.2 The repository

First check one special case: if the current folder **is** a clone of agent-skills (it has `skills/engineering-constitution/`), it is the source of the skills, not a project to set up. Leave out Phase 3.

Otherwise, find out how the team works in this repository. Look; do not guess:

| Area | What to look at |
|---|---|
| Hosting and plan | `gh repo view --json nameWithOwner,visibility,isPrivate,isFork,defaultBranchRef,squashMergeAllowed,mergeCommitAllowed,rebaseMergeAllowed`. Keep the default branch as `DEFAULT`; never assume `main`. |
| Branch rules | `gh api repos/{owner}/{repo}/rulesets` and `gh api repos/{owner}/{repo}/branches/$DEFAULT/protection` (required checks, required reviews). A 403 or 404 on a private repository on a free plan means no rules can be enforced: advisory mode. |
| Ownership and reviews | `CODEOWNERS` (in the root, `.github/` or `docs/`) |
| Where work is tracked | GitHub Issues in use? (`gh issue list --limit 20`); links to Jira, Linear or another tracker in the README, PR bodies or branch names (`git branch -r`, `gh pr list --state all --limit 20`) |
| Specs, plans, decisions | Folders such as `docs/adr`, `docs/decisions`, `docs/rfcs`, `docs/specs`, `docs/plans`, `docs/superpowers`, `.scratch`; files such as `TODO.md`, `ROADMAP.md`, `BACKLOG.md` |
| Templates | `.github/pull_request_template.md`, `.github/ISSUE_TEMPLATE/` |
| Agent instructions | `CLAUDE.md`, `AGENTS.md`, `.cursorrules`, `.github/copilot-instructions.md`, `.claude/skills/`, `.claude/settings.json`, `.mcp.json` |
| Branches and PRs | Branch naming in `git branch -r`; merge method in recent history (`git log --oneline -20 "origin/$DEFAULT"`) |
| CI and checks | `.github/workflows/*.yml`: which jobs run, which ones block; files named `pull-request.yml` or `main-branch.yml` (init-repo-CI uses these names); commit hooks (`.husky/`, `lefthook.yml`, `commitlint.config.*`, `.pre-commit-config.yaml`) |
| Bots | `.github/dependabot.yml`, `renovate.json`: their PR titles must pass the new title check |
| Layout | A monorepo (`pnpm-workspace.yaml`, `workspaces` in `package.json`, `packages/*`) |
| Releases | release-please, semantic-release, changesets, tags (`git tag --sort=-creatordate | head`) |
| Tests | Test folders and the test command (`package.json` scripts, `Justfile`, `Makefile`, `pyproject.toml`) |
| Labels and boards | `gh label list --limit 100`; `gh project list --owner <owner>` |
| Work in progress | `git status --short`; open PRs (`gh pr list`); branches not yet merged |

**Done when:** you can describe the person's current way of working in each area above, or say "none" for it.

---

## Phase 1 — Impact and risk analysis (write it; change nothing)

Write a report for the person, before any change, to `/tmp/impact-report.md`. Also write its repository sections (2–7, without machine findings) to `/tmp/impact-report-repo.md`. It is the basis for their go or no-go. Rate each likelihood and impact as **Low**, **Medium** or **High**. Use these sections:

1. **How you work today.** One line per area from the survey. Example: *"Work: Jira tickets, linked in branch names (`PROJ-123-…`). Decisions: none written. CI: lint and test on every PR, not required."*
2. **What changes, and what stays.** A table: area · today · after setup · effect on you. Example rows:

   | Area | Today | After | Effect |
   |---|---|---|---|
   | Work tracking | Jira | GitHub Issues for agent work; Jira can stay for planning | Two places to look, unless you move fully |
   | PR template | "What / Why" | Summary · Evidence · Merge Danger · Test changes | Reviewers see risk and evidence in every PR |
   | CI | lint, test | + PR title, No AI Attribution, Test Changes (blocking) | Open PRs may fail the new checks until their title or body is fixed |

3. **Who is affected.** Each person or role, and what they must do differently. Example: *"Reviewers: approve by saying 'approved' to the agent, or with a `/approve` comment."*
4. **Risks.** A table: risk · likelihood · impact · mitigation. Look at least at these:

   | Risk to check | Example |
   |---|---|
   | Overlapping agent instructions | Another method plugin, or `CLAUDE.md` rules that contradict the constitution — the agent gets two answers |
   | New blocking CI checks | Open PRs fail *Validate PR Title* or *Test Changes* after the merge |
   | Two trackers | Work split between an external tracker and GitHub Issues |
   | Lost or duplicated records | Existing decision docs or backlog files not moved, or moved twice |
   | Release versions | An existing release tool replaced or reset to a wrong version |
   | Merge rules | A private repository on a free plan cannot enforce branch rules: advisory mode only |
   | Work in progress | Uncommitted changes, open PRs and branches that the change could touch |
   | Team habits | People who keep the old flow; agents and people using different rules |
   | Security | Secrets or sensitive details that would move into a public issue |
   | Existing rules and owners | Required reviews, CODEOWNERS or required checks that the new flow must satisfy |
   | Existing labels and templates | A label with the same name and another meaning; PR or issue templates that the setup would change |
   | Bots and forks | Dependabot or Renovate PRs failing the title check; contributors from forks |
   | Monorepo | One CI and one release setup for many packages |
   | Edited skill copies | Copied skill folders in `~/.claude/skills` that the installer would replace |

5. **What I will not touch.** Example: *"Your open PRs and branches. Your Jira project. Your existing workflows, except the PR workflow, which I extend."*
6. **The plan.** The steps of Phases 2 and 3 that apply, in order, with the decisions you will ask.
7. **Recommended rollout.** Example: *"Try it in one repository with one small ticket first. Then run SETUP.md in the other repositories."*

Show the report. Then ask **D1** (scope) and **D2** (go or no-go). If the person says go, keep the report. Its repository sections become the body of the setup issue in step 3.1. Leave the machine findings out of that issue: they describe the person's own computer, and the issue may be public.

**Done when:** the person has read the report and answered D1 and D2.

---

## Phase 2 — The person's machine

Do this phase only if D1 includes the machine. Ask **D17** once, before the first install or update in this phase.

### 2.1 GitHub CLI

- If `gh` is missing or older than 2.94, install it with the system's package manager (`brew install gh`, `apt`, `winget install GitHub.cli`). On NixOS, add `gh` to the person's configuration instead, and ask them to rebuild (**PERSON**).
- If `gh auth status` shows no login: **PERSON** — `! gh auth login`.
- If the token scopes lack `project`: **PERSON** — `! gh auth refresh -s project`.
- If git uses HTTPS for GitHub and HTTPS login fails (for example, `~/.gitconfig` names a `gh` path that no longer exists), ask before you run `gh auth setup-git`: it changes the global git config. If git uses SSH, leave it.

**Done when:** `gh --version` is 2.94 or later, and `gh auth status` lists the scopes `repo` and `project`.

### 2.2 The method plugin

```bash
claude plugin install mattpocock-skills@claude-plugins-official      # if it is missing
claude plugin update mattpocock-skills@claude-plugins-official       # if it is installed
```

If the update fails with a git or SSH error, the person's git config sends GitHub URLs over SSH, and this shell has no SSH key. Ask the person to run `! claude plugin update mattpocock-skills@claude-plugins-official` in their own session (**PERSON**).

**Done when:** `claude plugin list` shows `mattpocock-skills` enabled.

### 2.3 Overlapping plugins

Look at every **enabled** plugin from the survey. A plugin overlaps if it ships its own method skills for the same jobs: brainstorming or interviewing, writing plans or specs, TDD, debugging, code review. `superpowers` is a common example. With two of them, the agent gets two answers to one question.

For each overlapping plugin, ask **D3**: disable it (`claude plugin disable <name>@<marketplace>`; easy to undo), uninstall it, or keep it. Recommend "disable". A **disabled** plugin in project scope belongs to another project's settings; leave it, and list it in the report.

**Done when:** no enabled plugin overlaps with mattpocock-skills, or the person chose to keep one.

### 2.4 Install this repository's skills

If the survey found agent-skills unreachable, stop here and tell the person: "lcguid/agent-skills is not available to your GitHub account."

Ask **D4** (install method). The recommended method is `install.sh`.

1. **If a clone exists whose remote is not `lcguid/agent-skills`,** a `git pull` cannot update it. Ask **D5**. Before you rename it, check it with `git -C "$CLONE" status --short` and `git -C "$CLONE" log --branches --not --remotes --oneline`, and tell the person about uncommitted work or unpushed commits. On "yes", rename it: `mv "$CLONE" "$CLONE.old"`. **If that clone is the current folder,** do this step last, and tell the person to open their next session in another folder.
2. **Clone.** Use the old clone's place if there was one; otherwise `~/local/agent-skills`. Ask only if that folder is in use:

   ```bash
   CLONE=${CLONE:-$HOME/local/agent-skills}
   git clone https://github.com/lcguid/agent-skills.git "$CLONE"
   ```

3. **Install:**

   ```bash
   "$CLONE/scripts/install.sh" --global
   ```

   The installer replaces copied folders with links and removes links to skills that no longer exist. **Before you run it,** if the survey found copied skill folders, ask **D18**, and on "yes" back them up first: `cp -a ~/.claude/skills ~/.claude/skills.bak-$(date +%F)`. If it stops with a "collision" message, an installed plugin owns that skill name: show the message to the person, and go back to 2.3.

   With the plugin method (D4 = plugin) instead: `claude plugin marketplace add lcguid/agent-skills`, then `claude plugin install lcguid-agent-skills@lcguid-agent-skills`. Never use both methods.

**Done when:** `ls ~/.claude/skills` lists `engineering-constitution`, `ship-it` and `tests-as-a-control`; `find ~/.claude/skills -maxdepth 1 -xtype l` prints nothing; and `bash "$CLONE/tests/run.sh"` ends with `0 test file(s) failed`. If only `test_plugin_refs.sh` fails with "differs from tests/plugin-skills.lock", the person has a newer mattpocock-skills version than the one tested. Report it; it is not a setup error.

### 2.5 Standing instructions

Read `~/.claude/CLAUDE.md` from the survey. If a line there contradicts the constitution (for example *"skip tests for small changes"*, or *"always use <other plugin>'s TDD skill"*), show it, and ask **D6** whether to change it.

Ask **D7**: add this communication rule (create the file if it does not exist; keep its other content):

```markdown
## Communication

- Write to people in plain English, in the spirit of ASD-STE100 Simplified Technical English: short sentences, active voice, one instruction per sentence, and a concrete example for each abstract point. Use it where it makes the text clearer; the full specification is not required.
```

### 2.6 New skills load in a new session

Claude Code reads skills when a session starts, so this session does not have the new ones. You do not need to restart for Phase 3: when Phase 3 says "follow a skill", read its `SKILL.md` from the clone (for example `"$CLONE/skills/init-repo-CI/SKILL.md"`) and do what it says.

---

## Phase 3 — The repository

Do this phase only if D1 includes the repository.

### 3.1 Prepare

- If `git status` shows uncommitted changes, tell the person, and leave them alone. You work in a separate worktree from `origin/main`.
- Ask **D8**: create an issue for this change. Its body is the repository part of your Phase 1 report, so the team can read the analysis.

  ```bash
  N=$(gh issue create --title "Adopt the agent-skills workflow" --body-file /tmp/impact-report-repo.md | grep -o '[0-9]*$')
  ```

  If the person says no, set `N=setup`. The branch is then `chore/setup-adopt-agent-skills`, the PR has no `Closes` line, and in 3.5 you set `BRANCH` and `WT` yourself before you follow `ship-it` Phases 5 and 6.

- Make the worktree. Check that the path is free first; if it is in use, ask for another one.

  ```bash
  ROOT=$(git rev-parse --show-toplevel)
  WT="$ROOT-wt/$N"
  test -e "$WT" && echo "in use: $WT"
  git -C "$ROOT" fetch origin
  git -C "$ROOT" worktree add -b "chore/$N-adopt-agent-skills" "$WT" "origin/$DEFAULT"
  ```

  Exception: a repository with no CI at all can bootstrap with one direct commit to the default branch (init-repo-CI Step 7). Ask **D19** first.

**Done when:** you work in `$WT` on branch `chore/$N-adopt-agent-skills`, and issue #N exists.

### 3.2 Adopt existing records

If the survey found existing decision docs, specs, plans or idea lists, follow **Step 9 ("Adopt existing records")** of `"$CLONE/skills/init-repo-CI/SKILL.md"`. Doing it here, first, means the project's first ADR gets the next free number; skip Step 9 in 3.4. Ask:

- **D9** — which decision docs become ADRs in `docs/adr/`. Recommend: the decisions that still hold.
- **D10** — which open ideas or backlog items become GitHub issues with the label `deferred`. The answer is the permission to create exactly those issues. If the repository is public, ask where each security-related item goes; never put security details in a public issue.
- **D11** — for each spec or plan not yet built: a spec issue now (the person runs `/to-spec` later, in a session about it), a `deferred` issue, or drop it.
- **D12** — built specs and plans, and any index of decisions: delete them (git keeps the history), or keep them in `docs/archive/`.

If the team uses another tracker (Jira, Linear), do not copy its tickets. Ask **D13**: keep it for planning and use GitHub Issues for agent work, or move fully to GitHub Issues later. Write the answer in the first ADR.

Commit this on its own: `docs: adopt existing records`. It goes in the same PR as the setup, as a separate commit.

**Done when:** each item the person chose has an ADR or an issue, and nothing else moved.

### 3.3 Agent instructions in the repository

- **`CLAUDE.md`, `AGENTS.md` and similar files:** show each line that contradicts the constitution or names an overlapping plugin's skills, and ask **D14** for each change.
- **Committed `.claude/skills/` copies:** ask **D15** — refresh them from the clone (`"$CLONE/scripts/install.sh" --project "$WT"`, with `--all` if the project uses the stack skills), or remove them so that each person uses their global install.
- **Folders from other tools that Claude Code does not read** (for example `.github/skills/` links): show them, and ask before you remove any.

### 3.4 Set up the repository

Follow `"$CLONE/skills/init-repo-CI/SKILL.md"` in the worktree: Steps 1 to 6 and Step 8. Skip Step 7 (a direct push to `main`) unless the repository has no CI. Skip Step 9 if you did 3.2.

- **Its values:** Step 1 asks the person for every value it needs — the verify command, the lifecycle mode, the stack profile, the project board, and the release settings. If the repository already has a release tool, keep it unless the person chooses otherwise: skip Steps 3a and 3b and the release job of 3d. Never reset the current version.
- **Step 5** sets the Actions workflow permissions that release-please needs, through the API. Ask **D21** first. If the call fails, the skill falls back to the web interface; add that to the list in 3.6.
- **Before Step 8** creates labels and a project board, ask **D16**. Create only the labels that are missing. If a label exists with another meaning, show it and ask; never overwrite it.
- **Existing files:** the skill shows a diff and merges. It extends existing workflows and templates; it does not remove the team's own jobs.
- If you did 3.2, the project-profile ADR takes the next free number.

### 3.5 Open the PR

Commit the setup separately from 3.2 (`chore: adopt agent-skills workflow`). Show the person the list of commits and changed files, and ask **D20**: push the branch and open the PR. Then open one PR with `Closes #N`. Write its body with the sections Summary, Evidence, Merge Danger, and list every decision the person made. Then ask the person to review and approve it. Merge and clean up with `"$CLONE/skills/ship-it/SKILL.md"`, Phases 5 and 6 — the branch name contains `/$N-`, so that skill finds it.

**Done when:** the PR is merged, and the person's checkout is unchanged.

### 3.6 Steps only the person can do (PERSON)

Give the person this list. If `mattpocock-skills:wizard` is available, write a wizard for items 1–2, so that it opens each page and waits for confirmation.

1. **Project → Workflows → Auto-add to project:** on, with the filter `is:issue,pr`. This setting has no API.
2. **Settings → Rules** (public repository or paid plan): require a PR, the checks *Validate PR Title*, *No AI Attribution* and *Test Changes*, up-to-date branches, linear history, and squash merge only.
3. **After the restart:** in Claude Code, type `/setup-matt-pocock-skills`. Choose **GitHub** as the tracker, and keep the default label names.

### 3.7 Work that is already in progress

Open branches and PRs keep working. Do not rename or rebase them. If the new CI checks fail on an open PR, the fix is in its title or body (a Conventional Commit title; a "Test changes" section), not in its code. New work starts from issues, with branches named `<type>/<issue>-<slug>`. Tell the person this in two sentences.

---

## Phase 4 — Report

Give the person one table: each step, with **done**, **skipped (why)**, or **needs you (what)**. Then:

- Tell them to restart Claude Code, so it loads the new skills. Then they do item 3 of step 3.6 (`/setup-matt-pocock-skills`).
- If the person has more repositories, they run SETUP.md in each one. The machine phase is already done there, so it is skipped.
- Suggest a first ticket to try the flow end to end: *"/work-on <N>"* on a small issue.
- Point them to [docs/manual.md](docs/manual.md) for the workflow and the commands.

---

## Decisions

Ask only the decisions that apply. Each one has a recommended default; tell the person the reason in one sentence.

| ID | Question | Recommended | Why |
|---|---|---|---|
| D1 | Set up the machine, the repository, or both? | Both, if the current folder is a GitHub repository; else the machine | One run does everything |
| D2 | Go ahead, after the impact and risk analysis? | The person decides | The analysis shows what changes and what can go wrong |
| D3 | An enabled plugin overlaps with mattpocock-skills: disable, uninstall, or keep? | Disable | Two method plugins give the agent two answers; disabling is easy to undo |
| D4 | Install with `install.sh`, or as a plugin? | `install.sh` | A `git pull` updates every project at once |
| D5 | Rename an out-of-date clone of agent-skills to `*.old`? | Yes | A `git pull` cannot update it |
| D6 | Change a line in `~/.claude/CLAUDE.md` that contradicts the constitution? | Yes, for each line shown | Standing instructions win over skills |
| D7 | Add the plain-English communication line to `~/.claude/CLAUDE.md`? | Yes | Plain, exact replies |
| D8 | Create an issue for the setup change, with the analysis as its body? | Yes | The team can read the analysis; the PR closes the issue |
| D9 | Which existing decision docs become ADRs? | Those that still hold | Decisions stay findable next to the code |
| D10 | Which open ideas become `deferred` issues? | All that are still wanted; security items only where the team alone can read them | Ideas stay in front of the people who plan |
| D11 | Each unbuilt spec or plan: spec issue, `deferred` issue, or drop? | Spec issue, if the work is still wanted | Specs live in the tracker |
| D12 | Built specs and plans: delete or keep in `docs/archive/`? | Delete | Git history keeps them, and they cost agent context |
| D13 | Another tracker is in use: keep it for planning, or move to GitHub Issues later? | Keep it for planning; use GitHub Issues for agent work | No forced migration on day one |
| D14 | Change a line in the repository's agent instructions? | Yes, for each line shown | Two sets of rules confuse the agent |
| D15 | Committed `.claude/skills/` copies: refresh or remove? | Refresh, if teammates rely on them | Teammates get the same rules without a personal install |
| D16 | Create the missing labels and the project board now? | Yes | The issue form and `ship-it` use the labels |
| D17 | Install or update tools on this machine (`gh`, the method plugin)? | Yes | The workflow needs `gh` 2.94+ and mattpocock-skills |
| D18 | Back up and replace copied skill folders in `~/.claude/skills`? | Yes, after the backup | Copies stop updating; the backup keeps any edits |
| D19 | Bootstrap with one direct commit to the default branch (no CI yet)? | Yes, only if the repository has no CI | Otherwise the PR checks do not exist yet |
| D20 | Push the branch and open the PR? | Yes | The person sees every commit before it leaves the machine |
| D21 | Let Actions write to the repository and open PRs (for release-please)? | Yes | Without it, release-please fails on every push to the default branch |

## Undo

| Step | How to undo |
|---|---|
| 2.3 Disable or uninstall a plugin | `claude plugin enable <name>@<marketplace>`, or install it again |
| 2.4 Replace copied skills | `rm -rf ~/.claude/skills && mv ~/.claude/skills.bak-<date> ~/.claude/skills` |
| 2.4 Rename a clone | Move the new clone away, `mv "$CLONE.old" "$CLONE"`, then run `"$CLONE/scripts/install.sh" --global` |
| 2.5 Standing instructions | Edit `~/.claude/CLAUDE.md` back; the old lines are in the report |
| Phase 3 | `git revert` the merged PR; close the issues it created; delete the project board in the GitHub web interface. Labels created by the setup can be deleted; labels that existed before were not changed. |
