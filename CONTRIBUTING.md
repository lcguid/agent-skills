# Contributing

How to change the skills in this repository. For what the skills are, read the [README](README.md).

## What belongs here

Only what the method plugin does not cover:

- **House rules** — the constitution and its discipline skills.
- **Stack skills** — guidance for tools a project actually uses.
- **Repo automation** — `init-repo-CI`, `ship-it`, `commit-history-rewrite`.

Never copy a skill that an installed plugin ships: the copy goes stale and hides the maintained one. If a plugin skill is almost right, write a small house skill that states the difference and names the plugin skill. The tests enforce this: `install.sh` and `tests/test_skills.sh` refuse a skill whose name an installed plugin already owns.

## Add a skill

1. Create `skills/<name>/SKILL.md` with frontmatter: `name` (equal to the folder name) and `description` (starting with "Use when…").
2. Choose its kind:
   - A **rule skill** states standing rules. It needs `Overview`, the rules, and a `Full rationale:` footer that cites the constitution article. Most also have `Common Rationalizations` and `Red Flags`.
   - A **procedure skill** walks through a task. It needs `Overview`, `When to Use`, `When NOT to Use` and `Process`.
3. Bundled files go in `skills/<name>/scripts/` or `skills/<name>/templates/`, referenced relative to `SKILL.md`. Never reference this repository's `Justfile` or `docs/` from a skill: they do not exist where the skill is installed.
4. Run `bash tests/run.sh` (or `just test`).

## Name a method skill from a house skill

Write `` `mattpocock-skills:<name>` `` when the agent should run that skill, and `` `/<name>` `` when only a person can start it. `tests/test_plugin_refs.sh` checks each `mattpocock-skills:<name>` reference against [`tests/plugin-skills.lock`](tests/plugin-skills.lock), and fails for a skill that does not exist or that only a person can start.

**After a mattpocock-skills update,** refresh the lock and run the tests. A renamed skill then shows up as a failing reference:

```bash
scripts/plugin-skills.sh --lock mattpocock-skills > tests/plugin-skills.lock
bash tests/run.sh
```

## What the installer guarantees

Each guarantee is tested in `tests/test_install.sh`:

| Guarantee | Why |
|---|---|
| Running it again changes nothing | Safe after every `git pull` |
| A real folder left by an older install is replaced by a symlink | Otherwise that one skill stops updating |
| It refuses a skill name that an installed plugin owns | The plugin's copy is the maintained one |
| A skill's `scripts/` and `templates/` come along, scripts stay executable | Skills work wherever they land |
| It needs only `bash` — no `jq`, `yq` or `just` | It installs on a bare machine |

## Why there is no per-project skill switch

Claude Code loads only the name and description of each skill at the start, about 80 tokens per skill. It reads the body only when the skill is used. A switch to turn skills on per project would save about a thousand tokens. It would cost much more code to maintain.

The real context costs are elsewhere. MCP tool schemas load in full; Claude Code already lets each project choose its MCP servers. Long documents load in full each time they are opened; that is why specs live in issues and ADRs stay short.

## Releases and decisions

- Every PR title is a Conventional Commit, and every merge is a squash. [release-please](https://github.com/googleapis/release-please) turns the history into versions and a changelog.
- Decisions about this repository are ADRs in [`docs/adr/`](docs/adr/). Start with [ADR-0003](docs/adr/0003-mattpocock-skills-method-layer.md).
- The development guide for this repository is [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md).

## License

GPL-3.0 — see [LICENSE](LICENSE).
