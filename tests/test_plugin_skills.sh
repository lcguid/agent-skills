#!/usr/bin/env bash
# tests/test_plugin_skills.sh — scripts/plugin-skills.sh finds what a plugin loads.
# A plugin either lists its skill folders in .claude-plugin/plugin.json
# ("skills": [...], any depth) or uses the default skills/<name>/ layout.
# A missed name breaks the collision check; an extra name hides a bad reference.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$REPO_ROOT/tests/lib/assert.sh"

CACHE=$(mktemp -d)
trap 'rm -rf "$CACHE"' EXIT

skill() { mkdir -p "$1"; printf -- '---\nname: %s\ndescription: x\n%s---\n' "$(basename "$1")" "${2:-}" > "$1/SKILL.md"; }

# Default layout, no plugin.json skills list.
skill "$CACHE/mkt/flat-plugin/1.0.0/skills/flat-one"

# Listed layout, nested in category folders. "draft-four" is in the cache
# but not listed, so the plugin does not load it.
P="$CACHE/mkt/nested-plugin/2.0.0"
skill "$P/skills/engineering/nested-two"
skill "$P/skills/productivity/nested-three" $'disable-model-invocation: true\n'
skill "$P/skills/in-progress/draft-four"
mkdir -p "$P/.claude-plugin"
cat > "$P/.claude-plugin/plugin.json" <<'JSON'
{
  "name": "nested-plugin",
  "version": "2.0.0",
  "skills": [
    "./skills/engineering/nested-two",
    "./skills/productivity/nested-three"
  ]
}
JSON

got=$(CLAUDE_PLUGIN_CACHE="$CACHE" "$REPO_ROOT/scripts/plugin-skills.sh" --with-plugin | sort)
want=$(printf 'flat-plugin\tflat-one\nnested-plugin\tnested-three\nnested-plugin\tnested-two\n' | sort)
if [[ "$got" == "$want" ]]; then
  _pass
else
  _fail "plugin-skills.sh --with-plugin listed the wrong skills" "got: $(echo "$got" | tr '\t\n' ': ')"
fi

only=$(CLAUDE_PLUGIN_CACHE="$CACHE" "$REPO_ROOT/scripts/plugin-skills.sh" nested-plugin | sort | tr '\n' ' ')
if [[ "$only" == "nested-three nested-two " ]]; then _pass; else _fail "filter by plugin: got '$only'"; fi

# --lock: one plugin, newest version only, with who can invoke each skill.
# An older cached version still lists a renamed skill; the lock must not.
skill "$CACHE/mkt/nested-plugin/1.0.0/skills/old-name"
lock=$(CLAUDE_PLUGIN_CACHE="$CACHE" "$REPO_ROOT/scripts/plugin-skills.sh" --lock nested-plugin | grep -v '^#')
want=$(printf 'nested-plugin\tnested-three\tuser\nnested-plugin\tnested-two\tmodel\n')
if [[ "$lock" == "$want" ]]; then _pass; else _fail "--lock output is wrong" "got: $(echo "$lock" | tr '\t\n' ': ')"; fi
full=$(CLAUDE_PLUGIN_CACHE="$CACHE" "$REPO_ROOT/scripts/plugin-skills.sh" --lock nested-plugin)
head=${full%%$'\n'*}
if [[ "$head" == "# nested-plugin 2.0.0" ]]; then _pass; else _fail "--lock header names the version: got '$head'"; fi

report_results
