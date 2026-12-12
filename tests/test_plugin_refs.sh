#!/usr/bin/env bash
# tests/test_plugin_refs.sh — every plugin skill a house skill names exists.
# House skills name method skills as `<plugin>:<skill>` (for example
# `mattpocock-skills:tdd`). That form means "the agent invokes it", so the skill
# must exist in the pinned plugin version and must be model-invocable. A
# user-only skill is written as a slash command the user types (`/to-spec`).
# tests/plugin-skills.lock pins the plugin's skill list; refresh it with
#   scripts/plugin-skills.sh --lock <plugin> > tests/plugin-skills.lock
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$REPO_ROOT/tests/lib/assert.sh"

LOCK="$REPO_ROOT/tests/plugin-skills.lock"
assert_file_exists "$LOCK"
plugins=$(grep '^# ' "$LOCK" | awk '{print $2}' | sort -u)

for plugin in $plugins; do
  refs=$(grep -rhoE "\`$plugin:[a-z0-9-]+\`" "$REPO_ROOT/skills" | tr -d '`' | cut -d: -f2 | sort -u)
  for name in $refs; do
    kind=$(awk -F'\t' -v p="$plugin" -v s="$name" '$1==p && $2==s {print $3}' "$LOCK")
    case "$kind" in
      model) _pass ;;
      user)  _fail "$plugin:$name is user-invoked only" "write it as a command for the user to run (/$name)" ;;
      *)     _fail "$plugin:$name is not in $plugin" "renamed or removed upstream? see tests/plugin-skills.lock" ;;
    esac
  done

  # Where the plugin is installed, the lock must match it. A plugin update that
  # renames a skill fails here, so the references above get checked again.
  installed=$("$REPO_ROOT/scripts/plugin-skills.sh" --lock "$plugin" 2>/dev/null || true)
  if [[ -n "$installed" ]]; then
    if [[ "$installed" == "$(grep -E "^(# $plugin |$plugin	)" "$LOCK")" ]]; then
      _pass
    else
      _fail "the installed $plugin differs from tests/plugin-skills.lock" \
        "run: scripts/plugin-skills.sh --lock $plugin > tests/plugin-skills.lock, then fix any reference this test reports"
    fi
  fi
done

report_results
