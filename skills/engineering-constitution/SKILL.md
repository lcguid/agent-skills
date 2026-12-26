---
name: engineering-constitution
description: Use when starting work in a project that follows the engineering constitution, orienting to its rules, or deciding which engineering practice applies to a task — spec writing, commits, testing, security, deploys, database, or UI work.
---

# Engineering Constitution

## Overview

A portable charter of engineering practice, decomposed into focused skills. This skill is the **index**: it states the inviolable principles and routes you to the specific skill for your task. Method skills — grilling, specs, tickets, TDD, debugging, code review — come from the `mattpocock-skills` plugin; this charter says when they are mandatory and what their output must satisfy. The full reasoning lives in `references/engineering-constitution.md`, bundled alongside this SKILL.md so it travels with the skill wherever it is installed.

**Core idea:** *Software engineering is programming integrated over time.* Optimize for the long-lived system — operating it, changing it safely, recovering when it breaks — not the first deploy.

## The Eight Inviolable Principles

1. **Understand before building, in proportion to risk.** Name the door and the blast radius first; a one-way door or a large blast radius needs an approved design before code.
2. **Record hard-to-reverse decisions with their rationale — and what you rejected.**
3. **Tests are a control, not a formality — and behavioral change starts from a failing test.** A failing test is information, never edited away. Structural change is gated instead by the existing suite passing unedited.
4. **YAGNI, ruthlessly.**
5. **Automate the repeatable.**
6. **Software engineering is programming integrated over time.**
7. **A rule not enforced is a suggestion.** Bind rules to tooling or label them reviewer-judgment.
8. **The user's explicit instructions outrank this document.** Precedence: User → Constitution → tool defaults.

## Which Skill Do I Need?

**Tier 1 — universal (applies to every project):**

| Your task | Skill |
|---|---|
| Starting any work: the risk check (below) | this skill, then the next row if it applies |
| Turning an idea into a spec and tickets | Ask the user to run `/grill-with-docs` → `/to-spec` → `/to-tickets` (only a user can start these). Without the user, grill with `mattpocock-skills:grilling` + `mattpocock-skills:domain-modeling` |
| A grilling, spec or design review that people should follow and comment on in a browser | `review-room` — offer it and ask first; its finish writes the spec issue, ADRs and glossary terms |
| A hard-to-reverse decision was made; ADR, glossary term, deferred idea | `mattpocock-skills:domain-modeling`, plus Article II's house rules |
| Picking up a ticket and shipping it | `ship-it` |
| Committing, writing messages, automated releases | `conventional-commits-and-releases` |
| Writing/changing tests; permission/role rules; a test broke in a refactor | `tests-as-a-control` |
| Writing or refactoring code; structuring a change; DRY decisions | `change-hygiene-and-code-craft` |
| Building UI, components, styling, accessibility | `interface-craft-and-accessibility` |
| CI, pre-push hooks, task runners, merge gates | `merge-gates-and-automation` |
| Logging, metrics, tracing, health checks, SLOs, alerts | `observability-and-slos` |
| Untrusted input, secrets, auth, dependencies, threat modeling | `defense-in-depth-security` |
| Hot paths, pagination, N+1, list endpoints, public interfaces | `performance-and-scale` |
| Planning a deploy, rollback, or incident/postmortem | `resilience-and-deploy-safety` |

**Tier 2 — stack-specific (load only when the tooling/topic is present):**

| Your task | Skill |
|---|---|
| PostgreSQL, PostGraphile, RLS, SQL files, the app→GraphQL→DB path | `postgres-postgraphile-rls-and-sql` |
| GraphQL queries shared between UI and tests; route/schema contract tests | `graphql-contract-testing` |
| Schema change with data that must survive — migrations, backfills | `zero-downtime-migrations` |
| Deploying to Kubernetes/AKS, cloud secrets, progressive rollout, per-PR envs | `cloud-delivery-aks` |

## How These Skills Apply to a New Project

- **Tier 1 travels unchanged.** Every skill above the line applies to any project — web app, pipeline, CLI, library.
- **Tier 2 is swappable.** When the stack differs, the Tier-2 skills won't trigger (their descriptions are stack-specific) and you substitute equivalents. The *principles* they implement (one data path, final enforcement low, contract seams, reversible deploys) still hold.
- **Scale to lifecycle.** A pre-launch or local-only project applies zero-downtime migrations, canary, and formal incident process as *write-the-rule-now, activate-on-trigger*. State the project's mode in its first ADR.

## The Risk Check

Before any work, answer two questions (Article I):

- **Door** — can we undo this change easily (two-way door), or not (one-way door)?
- **Blast radius** — if it is wrong, what breaks, and for whom?

- **Two-way door and small blast radius:** go straight to a ticket.
- **Anything else:** grill first — at least a short round with `mattpocock-skills:grilling`, and for a design the user should run `/grill-with-docs`.
- **One-way door or large blast radius:** a full design that the user approves before any code.

| Change | Door | Blast radius | Path |
|---|---|---|---|
| Fix a typo in a button label | two-way | small | ticket |
| Add CSV export to a report | two-way | medium | short grill, then spec and tickets |
| Drop a database column | one-way | large | full design first; `zero-downtime-migrations` |

Write both answers in the PR body ("Merge Danger"), so the reviewer sees them.

## Common Rationalizations

| Excuse | Reality |
|---|---|
| "This is too simple to need a design" | Then the risk check takes ten seconds and says so. Simple-looking tasks hide assumptions. |
| "I'll design as I go" | Code written before the design is settled is code rewritten. Design is a separate act. |
| "The user told me what to build, that IS the design" | A request states *what*, not *how*. For a one-way door, the how is the design. |
| "Exploring the codebase first will tell me the approach" | Exploration informs design; it does not replace approval of one. |
| "We're in a hurry" | Hurry is exactly when a skipped design produces throwaway work. |

## Red Flag

If you're about to write code, commit, deploy, or change a test and you have **not** consulted the relevant skill above — stop and load it first. The constitution overrides default habit (Principle 7); habit is what it's correcting for.
