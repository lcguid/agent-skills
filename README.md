# Agent Skills

**Rules, method and teamwork for coding agents.** These are skills for [Claude Code](https://claude.com/claude-code). They make an agent work the way a careful engineering team works, and they let a small team of people and agents share one list of work in GitHub.

---

## What problem does this solve?

A coding agent writes code fast. Without guidance, it also:

- starts coding before anyone agreed what to build;
- changes a failing test until the test passes, instead of finding out why it failed;
- forgets security, logging and safe deploys unless someone reminds it;
- loses track of who works on what when several people and agents share a project.

These skills fix that. Think of them as a team handbook that the agent reads, at the moment each part becomes relevant.

## How it works

Three layers work together:

| Layer | What it does | Where it comes from |
|---|---|---|
| **Method** | The steps from an idea to merged code: the agent interviews you, writes a spec, splits it into small tickets, builds each one test-first, and reviews its own work. | The [mattpocock-skills](https://github.com/mattpocock/skills) plugin, by Matt Pocock |
| **Rules** | What "good" means: tests, security, observability, deploys, commits, and practices for specific tools such as PostgreSQL and Kubernetes. | **This repository** |
| **Teamwork** | Who does what, in which order. Every piece of work is a GitHub issue. Labels show its state, and an assignee shows who owns it. | GitHub Issues and one project board |

The agent loads each rule only when a task needs it. Each skill has a one-line description that says when it applies, and Claude Code reads the full skill only when a task matches. For example, the security rules load when the agent handles a password; the test rules load when it writes a test.

**Words used below:**

| Word | Meaning |
|---|---|
| Skill | A file of instructions that the agent reads when a task needs it |
| Plugin | A package of skills that you install into Claude Code |
| Spec | A short description of what to build and why, kept as a GitHub issue |
| Ticket | One small piece of a spec that works end to end, also a GitHub issue |
| PR (pull request) | A proposed change that a person reviews before it goes into the main code |
| ADR | A short note that records a decision that is hard to undo, and the options that were rejected |
| Constitution | The house rules, in one document; each rule also exists as a skill |
| `/command` | A command you type in Claude Code. Some come from this repository, some from mattpocock-skills. |

## What changes in your day

| Before | With these skills |
|---|---|
| You describe a feature in chat, and the agent starts coding. | The agent asks you questions until the design is clear, then writes a spec issue and small tickets. |
| Work lives in chat history and local files. | Work lives in GitHub issues that everyone on the team can see. |
| The agent edits a broken test to make it pass. | The agent lets the test fail, finds out why, and explains any test change in the PR. |
| You review a large diff with no context. | Each PR says what it does, shows evidence, and states the risk: can we undo it, and what breaks if it is wrong? |
| You clean up branches by hand. | You approve the PR; the agent merges and cleans up. |

A short example:

```text
You:   /grill-with-docs   "Users want to export reports as CSV."
Agent: asks questions in rounds, each with a recommended answer. You reply "yes" or correct it.
You:   /to-spec, then /to-tickets 40
Agent: spec issue #40, with tickets #41 "export one report" and #42 "add the Export button"
You:   /work-on 41, then "build it", then /push
Agent: builds #41 test-first in its own branch, reviews it, and opens a PR that closes #41
You:   read the PR and say "approved"
Agent: merges it, closes #41, and deletes the branch
```

**Review the design on a page.** When a grilling or a design review starts, the agent asks: "Do you want to follow this on a review page?" On "yes", the `review-room` skill serves a page from your machine. The page shows the document as it grows, round by round, with each question in the section it affects. You invite teammates with their own secret links; they comment and vote, and you alone decide what goes back to the agent. When you finish the review, the agent writes the spec issue that links the page, ADRs and glossary terms, and the page shows the next command: `/to-tickets <spec issue>`.

---

## Get started

### Let your agent do it (recommended)

You need [Claude Code](https://claude.com/claude-code) installed and signed in. Open it in the repository you want to set up, and paste this:

```text
Read https://github.com/lcguid/agent-skills/blob/main/SETUP.md and follow it.
Set up my machine and this repository. First, analyze how I work today,
and show me the impact on my workflow and the risks. Change nothing until I say go.
```

The agent works in four steps:

1. **It looks at how you work today** — your plugins and agent instructions, where you track work, where you keep decisions and specs, your branches, CI, reviews, releases and tests. It only reads.
2. **It writes an impact and risk analysis** — what changes in each area, what stays, who is affected, what can go wrong, how to prevent it, and what it will not touch. You decide: go or no-go. If you say go, the repository part of the analysis is saved as a GitHub issue, so your team can read it. Facts about your own computer stay out of it.
3. **It does the setup** — and asks you one question at a time, each with a recommended answer. All repository changes go on a branch, in one PR, which it merges only after you approve.
4. **It reports** what it did, what it skipped, and what only you can do: signing in to GitHub, a few settings in the GitHub website, and one command after you restart Claude Code. For these, it gives you the exact command, or a guided script that opens each page for you.

Run it once in each repository. The machine steps run only the first time.

### Do it yourself

Follow [the manual](docs/manual.md): part 1 sets up your machine, and part 2 sets up a repository. It takes about 15 minutes.

---

## Coming from your current way of working

You do not start from zero. You already have a way to track work, make decisions, review code and ship it — and maybe other agent plugins or rules. This setup adds to what you have; it does not throw it away.

| Area | What usually happens |
|---|---|
| **Agent plugins and rules** | If another plugin has its own method skills (for example for TDD or code review), the agent asks you to disable it, so it gets one answer, not two. Your own `CLAUDE.md` rules stay, except lines that contradict these rules — the agent shows each one and asks. |
| **Where work lives** | Agent work goes into GitHub Issues. If you use Jira or Linear, you can keep it for planning; nothing is copied or deleted there. |
| **Decisions and specs** | Decision docs that still hold become short ADRs in `docs/adr/`. Open ideas become issues with the label `deferred`. Specs not yet built become spec issues. You choose each group. |
| **Branches and PRs** | Open branches and PRs keep working. New work uses one branch per issue. The PR template adds Evidence, Merge Danger (the risk) and Test changes. |
| **CI** | Your jobs stay. Three checks are added, and each one can block a merge: the PR title must follow Conventional Commits; no AI attribution in commits; and a PR that changes an existing test must explain why. |
| **Releases** | An existing release tool stays, with its current version. Repositories with none get release-please. |
| **Tests** | New behavior starts with a failing test. When a change breaks an existing test, the agent finds out why before it changes the test, and explains the change in the PR. |
| **Approvals** | A person approves every merge. The agent never approves its own work. |

**Before anything changes, the agent shows you the impact on your workflow and the risks** — for example, open PRs that the new CI checks could block, or two trackers in use at the same time — with a way to prevent each one. You can stop there. Most steps can be undone; [SETUP.md](SETUP.md#undo) lists how. Before a step that cannot be undone, such as pushing a branch, the agent asks you.

**A safe way to start:** set up one repository, ship one small ticket end to end, and then set up the others.

---

## Learn more

| Document | For |
|---|---|
| [docs/manual.md](docs/manual.md) | The workflow from idea to merged code, every command, label and rule, and how to work as a team |
| [SETUP.md](SETUP.md) | The setup and migration procedure that your coding agent follows |
| [CONTRIBUTING.md](CONTRIBUTING.md) | How to change or add skills in this repository |
| [docs/adr/](docs/adr/) | The decisions behind this design. Start with [ADR-0003](docs/adr/0003-mattpocock-skills-method-layer.md). |

## Questions

**Does it change my code by itself?** No. The agent works on a branch, opens a pull request, and merges only after a person approves it.

**Does it work in a private repository?** Yes. On a free GitHub plan, GitHub does not enforce merge rules in private repositories. The checks still run and report, and the team keeps the rules itself.

**Does it use a lot of the agent's memory?** No. The agent loads only a one-line description of each skill at the start, and reads the full skill only when it needs it.

**Can I use only some of it?** Yes. The rules work without the GitHub workflow, and you can skip the project board. The stack skills load only in projects that use those tools.

## License

GPL-3.0 — see [LICENSE](LICENSE).
