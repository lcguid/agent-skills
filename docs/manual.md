# Manual

The full manual for people. For a short introduction, read the [README](../README.md). To let a coding agent do the setup for you, point it at [SETUP.md](../SETUP.md).

1. [Set up your machine by hand](#1-set-up-your-machine-by-hand-once-per-person)
2. [Set up a repository by hand](#2-set-up-a-repository-by-hand-once-per-repository)
3. [Reference](#3-reference) — the workflow, risk check, labels, files, rules, commands and skills
4. [Working in a team](#4-working-in-a-team)

---

## 1. Set up your machine by hand (once per person)

Do these steps in order. Each step ends with a check. Do not go to the next step until the check passes.

### What you need

| Tool | Version | Why |
|---|---|---|
| Claude Code | current | The agent |
| `git` | 2.30 or later | Worktrees |
| `bash` | 4 or later | The installer and the tests (macOS ships bash 3.2: `brew install bash`) |
| GitHub CLI `gh` | **2.94 or later** | Issues, sub-issues, PRs, the project board |
| `just` | optional | Short commands for this repository |

On Nix, `nix-shell` in this repository gives you `git`, `gh` and `just` (see [`shell.nix`](../shell.nix)). Elsewhere, use your package manager, for example `brew install bash gh just`.

### Step 1 — Sign in to GitHub

```bash
gh auth login                  # choose GitHub.com and your preferred protocol
gh auth refresh -s project     # the project board needs this scope
gh auth setup-git              # lets git use the gh login for HTTPS
```

**Check:** `gh auth status` shows your account, and the token scopes include `repo` and `project`.

### Step 2 — Install the method plugin

```bash
claude plugin install mattpocock-skills@claude-plugins-official
```

Do not keep another plugin with its own method skills enabled at the same time (for example `superpowers`). Two plugins with overlapping skills (two TDD skills, two code reviews) give the agent two answers to one question.

**Check:** `claude plugin list` shows `mattpocock-skills` as enabled, and no other method plugin is enabled. To turn one off: `claude plugin disable <name>@<marketplace>`.

### Step 3 — Install these skills

Clone this repository to a place you keep, and link the skills into Claude Code:

```bash
git clone https://github.com/lcguid/agent-skills.git ~/local/agent-skills
~/local/agent-skills/scripts/install.sh --global
```

`--global` makes a symlink for each skill in `~/.claude/skills/`. A later `git pull` updates every project at once. You can run the installer again at any time; it changes nothing that is already correct.

**Check:** `ls ~/.claude/skills` lists the skills, and `find ~/.claude/skills -maxdepth 1 -xtype l` prints nothing (no broken links).

> **Alternative — install as a plugin.** `/plugin marketplace add lcguid/agent-skills`, then `/plugin install lcguid-agent-skills@lcguid-agent-skills`. Use **one** of the two methods, not both: both together load every skill twice.

### Step 4 — Tell the agent how to write to you (recommended)

Add this to `~/.claude/CLAUDE.md`, which Claude Code reads in every session:

```markdown
## Communication

- Write to people in plain English, in the spirit of ASD-STE100 Simplified Technical English: short sentences, active voice, one instruction per sentence, and a concrete example for each abstract point. Use it where it makes the text clearer; the full specification is not required.
```

### Step 5 — Restart and check

Restart Claude Code, so that it reads the new skills.

**Check:** in a new session, ask *"Which skills do you have for tests and for shipping a ticket?"* The answer names `tests-as-a-control`, `mattpocock-skills:tdd` and `ship-it`.

If you used `install.sh` (not the plugin method), also run this repository's own tests:

```bash
bash ~/local/agent-skills/tests/run.sh      # must end with "0 test file(s) failed"
```

If only `test_plugin_refs.sh` fails with "differs from tests/plugin-skills.lock", your mattpocock-skills version is newer than the one this repository was tested with. That is not a setup error. [CONTRIBUTING.md](../CONTRIBUTING.md#name-a-method-skill-from-a-house-skill) says how to refresh the lock.

### If something goes wrong

| Problem | Fix |
|---|---|
| `git push` asks for a password, or HTTPS login fails | Run `gh auth setup-git` again. An old `gh` path in `~/.gitconfig` (after a package update) causes this. |
| The plugin marketplace fails with an SSH error | You have no SSH key for GitHub. Add one, or use HTTPS: `git config --global url."https://github.com/".insteadOf "git@github.com:"` |
| `install.sh` stops with a "collision" message | An installed plugin already ships a skill with that name. Run `scripts/plugin-skills.sh` to see the names that are taken. |
| A skill does not trigger | Restart Claude Code. Then check the link: `ls -l ~/.claude/skills/<name>`. |

---

## 2. Set up a repository by hand (once per repository)

One person does this, once. Everyone else only clones the repository.

### Step 1 — Run the setup skill

Open Claude Code in the repository and type `/setup-repo` (or ask *"set up this repository"*). The `init-repo-CI` skill asks for a few values, shows you each file before it writes it, and then creates:

| File or setting | What it does |
|---|---|
| `.github/workflows/pull-request.yml` | CI on every PR: PR title, **No AI Attribution**, **Test Changes**. Add a job that runs your verify command — it depends on your language, so the skill does not write it. |
| `.github/workflows/main-branch.yml`, release-please config | Automatic versions and changelogs from Conventional Commits |
| `.github/pull_request_template.md` | Summary, Evidence, Merge Danger (door and blast radius), Test changes, `Closes #` |
| `.github/ISSUE_TEMPLATE/agent-task.yml` | An issue form that makes a ticket an agent can work from |
| `CODING_STANDARDS.md` | The house rules that code review checks on every PR |
| `CLAUDE.md` | The verify command, the plain-English communication line, and where things are |
| `.claude/settings.json` | A shared list of read-only commands the agent may run without asking |
| `docs/adr/NNNN-project-profile.md` | The first ADR: lifecycle mode, enforcement mode, stack profile |
| Labels and a project board | `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`, `in-progress`, `deferred`; one board with Size and Priority |

If the repository already keeps decision docs, specs or idea lists, the skill asks which ones to adopt first: decisions that still hold become ADRs, and open ideas become `deferred` issues.

### Step 2 — Configure the method plugin

Type `/setup-matt-pocock-skills`. Choose **GitHub** as the issue tracker, and **keep the default label names**. Only a person can start this skill.

### Step 3 — Settings in the GitHub web interface

GitHub has no API for some of these settings, so a person sets them.

1. **Settings → Actions → General → Workflow permissions.** Select "Read and write permissions". Select "Allow GitHub Actions to create and approve pull requests". Do this before the first push to `main`. If you do not, release-please fails on every push.
2. **Project → Workflows → Auto-add to project.** Turn it on, with the filter `is:issue,pr`.
3. **Settings → Rules** (public repository or paid plan). Require a PR before merging. Require the checks *Validate PR Title*, *No AI Attribution* and *Test Changes*. Require branches to be up to date. Require linear history. Allow squash merge only.

A private repository on a free GitHub plan cannot enforce these rules. The project then runs in **advisory** mode: CI still runs and reports, and the team keeps the discipline. The first ADR says which mode the project is in.

### Step 4 (optional) — Commit the skills into the repository

If teammates should get the skills without step 3 of part 1, copy them into the repository:

```bash
~/local/agent-skills/scripts/install.sh --project .          # all portable skills
~/local/agent-skills/scripts/install.sh --project . --all    # also the stack skills
git add .claude/skills && git commit -m "chore: add engineering skills"
```

Stack skills (`cloud-delivery-aks`, `postgres-postgraphile-rls-and-sql`, `graphql-contract-testing`) are left out unless you pass `--all`, so a project without that tool does not carry its guidance.

---

## 3. Reference

### 3.1 The workflow, from idea to merged change

```mermaid
flowchart LR
  I([Idea or bug]) --> R{Risk check}
  R -->|two-way door, small blast radius| T
  R -->|anything else| G["/grill-with-docs<br/>questions until the design is clear"]
  G --> S["/to-spec<br/>spec issue"] --> T["/to-tickets<br/>sub-issues"]
  T --> W["/work-on N<br/>claim, branch, worktree"]
  W --> B["build test-first<br/>self-review"] --> P["/push<br/>PR with Closes #N"]
  P --> A{{"a person approves"}} --> M["merge and clean up"]
  M --> D([issue closed, card Done])
```

| Step | You type or say | Skill that runs | Result |
|---|---|---|---|
| 1. Risk check | nothing — it runs first | `engineering-constitution` | The path: straight to a ticket, a short grill, or a full design |
| 2. Design | `/grill-with-docs` | `mattpocock-skills` grilling + domain-modeling | The agent asks you questions until the design is clear ("grilling"). Terms go into `GLOSSARY.md`; an ADR if a decision is hard to reverse. |
| 3. Spec | `/to-spec`, in the same session | `mattpocock-skills` | One spec issue, labelled `ready-for-agent`. It uses the conversation; it asks no new questions. |
| 4. Tickets | `/to-tickets <spec issue>` | `mattpocock-skills` | Sub-issues of the spec: small tickets, each one working end to end, with "blocked by" links |
| 5. Claim | `/work-on 42` or *"work on #42"* | `ship-it` | You are the assignee; label `in-progress`; branch `feat/42-…` in its own worktree |
| 6. Build | *"build it"* — or `/implement #42` in a session opened in the worktree `<repo>-wt/42` | `mattpocock-skills:tdd`, `tests-as-a-control`, then `mattpocock-skills:code-review` | Tested commits; a review against #42 and `CODING_STANDARDS.md` |
| 7. Open the PR | `/push` or *"ship it"* | `ship-it` + `mattpocock-skills:pr` | A PR with Evidence, Merge Danger and `Closes #42`; CI runs |
| 8. Approve | *"approved"* — or a `/approve` comment on the PR, then *"merge it"* | **you** | The only step an agent cannot do. The agent does not watch the PR, so tell it. |
| 9. Merge | nothing more | `ship-it` | Squash merge; branch and worktree removed; #42 closed |

**Shortcuts:**

- **A small, safe change** (a two-way door with a small blast radius) skips steps 2–4. Open an issue, then go to step 5.
- **A bug report** starts with `/triage`. To find the cause, say *"debug this"*; that runs `mattpocock-skills:diagnosing-bugs`.
- **A very large effort** starts with `/wayfinder`. It maps the effort as a set of decision tickets.
- **A design that other people review** uses a review page. When step 2 starts, the agent asks whether you want one; it opens a page only on "yes" (`review-room`). The page shows the document round by round; invited people comment and vote, and you decide. When you finish the review, the agent writes the spec issue itself (step 3 needs no `/to-spec`), with ADRs and glossary terms, and the page shows `/to-tickets <spec issue>`.

### 3.2 The risk check

| Change | Door | Blast radius | Path |
|---|---|---|---|
| Fix a typo in a button label | two-way | small | ticket, then build |
| Add CSV export to a report | two-way | medium | short grill, then spec and tickets |
| Drop a database column | one-way | large | full design first; `zero-downtime-migrations` |

The PR body repeats both answers under "Merge Danger", so the reviewer sees them.

### 3.3 Labels — the state of every issue

| Label | Meaning | Who sets it |
|---|---|---|
| `needs-triage` | Nobody has evaluated it yet | The issue form |
| `needs-info` | Waiting for the reporter | `/triage` |
| `ready-for-agent` | Fully specified; an agent can take it | `/triage`, `/to-spec`, `/to-tickets` |
| `ready-for-human` | Needs a person: judgment, access or design | `/triage` |
| `wontfix` | Will not be done; the issue is closed with the reason | `/triage` |
| `in-progress` | Claimed; work has started | `ship-it` when it claims |
| `deferred` | An idea for later; the body names the trigger that makes it active | Anyone |
| `bug`, `enhancement` | The kind of work | `/triage` |

The **assignee** is the claim. GitHub has no lock, so `ship-it` reads the assignees back after it claims a ticket, and it backs off if someone else claimed it at the same time.

### 3.4 Where things live in a project

| Path | Contents |
|---|---|
| `CLAUDE.md` | Short: the verify command, the communication rule, where things are |
| `CODING_STANDARDS.md` | Rules the code review checks. A rule here overrides the review's defaults. |
| `GLOSSARY.md` | The project's domain terms, without implementation detail |
| `docs/adr/NNNN-*.md` | Decisions that are hard to reverse, with the options that were rejected |
| `docs/agents/` | Written by `/setup-matt-pocock-skills`: tracker, labels, domain docs |
| GitHub Issues | Specs, tickets, bugs, and `deferred` ideas |

### 3.5 What enforces each rule

| Rule | Enforced by |
|---|---|
| The PR title is a Conventional Commit | CI: *Validate PR Title* |
| No AI attribution in commits or PR bodies | CI: *No AI Attribution* |
| An edited existing test is explained under "Test changes" | CI: *Test Changes* |
| The test suite passes | CI: a test job you add that runs the verify command; `ship-it` also runs the suite before every PR |
| A person approves every PR before merge | `ship-it`; branch rules where the plan allows them |
| Duplication, reuse, naming, test design, ADR content | Code review against `CODING_STANDARDS.md` |

Issue comments are different. The mattpocock-skills `/triage` skill marks its comments as written by AI, and that is allowed. The no-attribution rule covers only what goes into git history.

### 3.6 Tests, in two sentences

- **New behavior:** agree which public interfaces ("seams") to test, then write one failing test, the code that passes it, and the next test (`mattpocock-skills:tdd`).
- **An existing test breaks:** change the code but not the test, run the suite, decide whether the failure is expected (the requirement changed) or a bug, and change the test only in its own commit, with the reason under "Test changes" (`tests-as-a-control`).

If the code has roles, the permission matrix (every role × action × resource, allow **and** deny) is always one of the seams.

### 3.7 Commands

| Command | What it does | From |
|---|---|---|
| `/work-on <N>` | Claim issue N; create its branch and worktree | this repo (`ship-it`) |
| `/push` | Run the suite, open the PR, wait for approval, merge, clean up | this repo (`ship-it`) |
| `/setup-repo` | Set up a repository (part 3) | this repo (`init-repo-CI`) |
| `/rewrite-history` | Rewrite messy history into Conventional Commits | this repo (`commit-history-rewrite`) |
| `/grill-with-docs` | Interview to a shared design; updates the glossary and ADRs | mattpocock-skills |
| `/to-spec`, `/to-tickets` | A spec issue; small sub-issue tickets that each work end to end | mattpocock-skills |
| `/triage` | Move issues through the label states | mattpocock-skills |
| `/implement`, `/implement-spec` | Build one ticket, or a whole spec in parallel worktrees | mattpocock-skills |
| `/wayfinder` | Plan an effort larger than one session | mattpocock-skills |
| `/handoff`, `/retro` | Pass work to a fresh session; review a session | mattpocock-skills |
| `/setup-matt-pocock-skills` | Configure the method plugin for a repository | mattpocock-skills |

`/work-on`, `/push`, `/setup-repo` and `/rewrite-history` come with the plugin install of this repository. With the `install.sh` install, ask in words instead (*"work on #42"*, *"ship it"*) — the skills trigger the same way.

### 3.8 The skills in this repository

| Skill | Kind | Loads when you… |
|---|---|---|
| `engineering-constitution` | rules (index) | start work, or ask which practice applies |
| `tests-as-a-control` | rules | write or change tests, or a change breaks a test |
| `change-hygiene-and-code-craft` | rules | write or refactor code, or shape a PR |
| `conventional-commits-and-releases` | rules | commit, or title a PR |
| `merge-gates-and-automation` | rules | change CI, hooks, or what gates a merge |
| `defense-in-depth-security` | rules | handle input, secrets, auth or dependencies |
| `observability-and-slos` | rules | add logs, metrics, health checks or alerts |
| `performance-and-scale` | rules | touch hot paths, lists, pagination or public interfaces |
| `interface-craft-and-accessibility` | rules | build UI |
| `resilience-and-deploy-safety` | rules | plan a deploy or a rollback, or handle an incident |
| `postgres-postgraphile-rls-and-sql` | stack | write SQL, RLS policies or PostGraphile config |
| `graphql-contract-testing` | stack | share a GraphQL document between UI and tests |
| `zero-downtime-migrations` | stack | change a schema whose data must survive |
| `cloud-delivery-aks` | stack | deploy to Kubernetes/AKS |
| `init-repo-CI` | procedure | set up a repository |
| `ship-it` | procedure | work on a ticket or ship it |
| `commit-history-rewrite` | procedure | clean up history before release automation |
| `review-room` | procedure | grill, write a spec or review a design — it offers a review page that your team comments on |

You do not call the rule skills by name. Each one has a description that says when it applies, and Claude Code loads it then.

### 3.9 Keep the agent's context clean

- **One ticket per session.** Use `/clear` between tickets. A fresh session builds from the ticket, not from an old conversation.
- **Long work:** `/handoff` writes a summary that a fresh session can start from.
- **Give the agent a check.** The verify command in `CLAUDE.md` is the single most useful line there.

---

## 4. Working in a team

These skills are made for a team of 1 to 5 people, each with one or more agents.

**One queue.** All work is a GitHub issue. Nobody starts work that has no issue — `ship-it` creates one first if needed. The board shows the state; nobody edits it by hand, because the labels and GitHub's built-in automations move the cards.

**One owner per ticket.** The assignee owns the ticket. Before you start, claim it (`/work-on N`). If an agent sees another assignee after it claims a ticket, it removes itself and asks you. A ticket that needs a person, not an agent, carries `ready-for-human`. Its body gives the reason.

**Many agents at once.** Each ticket gets its own branch and its own worktree (`<repo>-wt/<N>`), so you can run several agents in parallel, and your own checkout stays untouched. Pick tickets whose "blocked by" links are all closed.

**A person approves every merge.** The agent opens the PR with your GitHub login. GitHub does not let a PR's author approve that PR. So tell the agent *"approved"*. You can also write a `/approve` comment on the PR, and then tell the agent *"merge it"*. A teammate's normal GitHub review approval also counts. An agent never writes `/approve` itself. An approval older than the last push does not count.

**Review what matters.** Before you approve, read four things: the Summary (does it do what the ticket asked?), the Evidence, the Merge Danger (door and blast radius), and any "Test changes" section — each changed test needs a reason you accept.

**Triage has an owner.** Pick one person per week to run `/triage` on new issues. Triage decides who can take each issue: `ready-for-agent`, `ready-for-human`, `needs-info`, or `wontfix`.

**Changing the rules.** A project's rules are in its `CODING_STANDARDS.md`. Change them with a PR, like code. Give the reason in the PR. To change the shared rules, open a PR in this repository. The next `git pull` gives the change to everyone.

**Decisions.** Write an ADR only for a decision that is hard to reverse, surprising, and the result of a real trade-off — and name the options you rejected. Everything else lives in the PR.

**Ideas for later** become issues with the `deferred` label and a trigger: *"Trigger: the first customer with more than 10,000 rows."* Security details stay out of public issues.

**A new teammate's checklist:**

1. Set up their machine: tell their agent to follow [SETUP.md](../SETUP.md), or do part 1 by hand.
2. Read part 3.1 (the workflow) and 3.5 (what enforces each rule).
3. Read the project's `CLAUDE.md`, `CODING_STANDARDS.md` and its first ADR.
4. Ship one small ticket end to end, and ask a teammate to approve it.

---
