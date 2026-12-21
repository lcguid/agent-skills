# lcguid/agent-skills

House engineering skills for Claude Code: the engineering constitution,
stack-specific guidance, and repo automation.

## Verify

`bash tests/run.sh` — run it before every PR. A red result never becomes a PR.

## Communication

Write to people in plain English, in the spirit of ASD-STE100 Simplified Technical English: short sentences, active voice, one instruction per sentence, and a concrete example for each abstract point. Use it where it makes the text clearer; the full specification is not required.

## Where things are

- Coding standards: `CODING_STANDARDS.md` (read by code review)
- Decisions: `docs/adr/` · Domain terms: `GLOSSARY.md`
- Work: GitHub Issues — labels `ready-for-agent`, `ready-for-human`, `in-progress`, `deferred`

## Agent skills

### Issue tracker

GitHub Issues in lcguid/agent-skills, through the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.

## Project Structure

```
skills/       → The skills (SKILL.md per directory) — the product
scripts/      → install.sh (deploy the pool), plugin-skills.sh (collision check)
tests/        → Bash test suite (tests/run.sh) — skill lint + install
docs/         → manual.md (people), DEVELOPMENT.md, ADRs (docs/adr/)
SETUP.md      → setup and migration procedure that a coding agent follows
```

A skill that needs tooling bundles it under `skills/<name>/scripts/` and
`skills/<name>/templates/`, referenced relative to its `SKILL.md` — see
`engineering-constitution/templates/`. Skills must never reference this repo's `Justfile`;
it does not exist where they are installed.

There is no profile/activation system: skills install globally into
`~/.claude/skills/` (or are copied into a project's `.claude/skills/`).
See "Why There Is No Profile System" in README.md.

## Skills

House rules and stack skills only. Method skills (grilling, specs, tickets,
TDD, debugging, code review, PR bodies) come from the **mattpocock-skills
plugin**, which is the source of truth for them — never vendor a copy here.
See ADR-0003 in `docs/adr/`.
See "What Belongs in This Repo" in README.md.

- **engineering-constitution** + 9 Tier-1 discipline skills — always-on rules
- **init-repo-CI** — Scaffold conventional commits + release-please + CI automation
- **commit-history-rewrite** — Rewrite messy commit history to conform to conventional commits
- **ship-it** — The GitHub ticket lifecycle: claim, worktree, PR, approval, merge, cleanup
- **review-room** — Review Claude's work on a local web page, round by round, and finish with a spec issue
- **review-room** — Publish Claude's work as a review page in the browser, round by round (spec #9)

## Conventions

- Every skill lives in `skills/<name>/SKILL.md`
- A skill name must not collide with one shipped by an installed plugin;
  `scripts/plugin-skills.sh` lists those names; `install.sh` and the test suite
  both refuse a collision
- YAML frontmatter with `name` and `description` fields
- Description starts with trigger conditions ("Use when...")
- Skills come in two archetypes, and the required sections differ:
  - **Rule skills** (the constitution and its discipline skills) state standing
    rules. Required: `Overview`, the rules themselves, and a
    `Full rationale:` footer citing the constitution article. Most also carry
    `Common Rationalizations` and `Red Flags` — the two sections that do the
    real work of holding a rule under pressure. They have no `Process`, because
    there is no procedure to run.
  - **Procedural skills** (`ship-it`, `init-repo-CI`, `commit-history-rewrite`, `review-room`)
    walk through an ordered task. Required: `Overview`, `When to Use`,
    `When NOT to Use`, `Process`.
- The constitution text is bundled at
  `skills/engineering-constitution/references/engineering-constitution.md` so it
  travels with the skill. Never cite it by a `docs/` path from inside a skill —
  that path resolves against whatever project is open, not this repo.
