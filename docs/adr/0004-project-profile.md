---
status: accepted
date: 2026-12-11
---

# Project profile

agent-skills runs in **pre-launch** mode with **advisory** merge enforcement. It is a repository of skills and their tests (bash and Markdown), not an application, so it adopts no stack skills.

## Stack profile

| Tier 2 role | Filled by |
|---|---|
| — | none |

Dropped Tier 2 articles: XIII–XIX — the repository has no data path, no client/server contract, no schema, no runtime and no deployment. Its "release" is a tagged version that people install with `scripts/install.sh` or as a plugin.

## Consequences

- Enforcement: CI reports on every PR; the gate is discipline, because the repository is private on a free plan and GitHub does not enforce branch rules there. Making the repository public, or a paid plan, moves it to enforced: then require *Validate PR Title*, *No AI Attribution*, *Test Changes* and *Test Suite*.
- Lifecycle: the repository has no outside users yet. When it becomes public, switch to production mode: a release that breaks an install is reverted first, then fixed.
- Verify command: `bash tests/run.sh`.
- Work tracking: GitHub Issues in this repository; no other tracker.

## Considered Options

- **Public from the start, enforced mode.** Rejected for now: the owner keeps the repository private until it is ready to share.
- **Production mode.** Rejected for now: nobody outside the owner installs these skills yet.
