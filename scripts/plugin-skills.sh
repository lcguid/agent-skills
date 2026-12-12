#!/usr/bin/env bash
# scripts/plugin-skills.sh — list skill names shipped by installed plugins.
#
# Installed plugins are the source of truth for the skills they ship. A local
# skill in skills/ that reuses one of these names would shadow (or be
# shadowed by) the plugin copy depending on symlink order, so install.sh and
# tests/test_skills.sh refuse such names and use this script to detect them.
#
# Usage:
#   plugin-skills.sh                 # every plugin-owned skill name, one per line
#   plugin-skills.sh --with-plugin   # "<plugin>\t<skill>" pairs
#   plugin-skills.sh <plugin_name>   # only that plugin's skill names
#   plugin-skills.sh --lock <plugin> # pin file: "# <plugin> <version>", then
#                                    # "<plugin>\t<skill>\tmodel|user" for the
#                                    # NEWEST installed version only
#
# Layout scanned: $CLAUDE_PLUGIN_CACHE/<marketplace>/<plugin>/<version>/
#   - if .claude-plugin/plugin.json has a "skills" list, exactly those folders
#     (they can be nested, e.g. skills/engineering/tdd);
#   - otherwise the default layout, skills/<name>/SKILL.md.
# All installed versions are unioned — a name owned by any version counts.
set -euo pipefail

WITH_PLUGIN=0
LOCK=0
WANT=""
for arg in "$@"; do
  case "$arg" in
    --with-plugin) WITH_PLUGIN=1 ;;
    --lock) LOCK=1 ;;
    -*) echo "plugin-skills.sh: unknown flag $arg" >&2; exit 1 ;;
    *) WANT="$arg" ;;
  esac
done

# Print the skill folders a plugin version loads, one path per line.
# Bash only (no jq): read the strings inside the "skills": [ ... ] array.
skill_dirs() {
  local version_dir="$1" manifest="$1.claude-plugin/plugin.json" listed
  if [[ -f "$manifest" ]]; then
    listed=$(tr -d '\n' < "$manifest" | grep -o '"skills"[[:space:]]*:[[:space:]]*\[[^]]*\]' \
      | grep -o '"[^"]*"' | sed '1d; s/^"//; s/"$//; s#^\./##' || true)
    if [[ -n "$listed" ]]; then
      while IFS= read -r rel; do printf '%s%s\n' "$version_dir" "${rel%/}"; done <<< "$listed"
      return
    fi
  fi
  for d in "$version_dir"skills/*/; do printf '%s\n' "${d%/}"; done
}

cache="${CLAUDE_PLUGIN_CACHE:-$HOME/.claude/plugins/cache}"
[[ -d "$cache" ]] || exit 0

# "user" when the skill's frontmatter sets disable-model-invocation: true.
invoker() {
  if awk 'NR==1 && $0!="---"{exit 1} NR>1 && $0=="---"{exit 1} /^disable-model-invocation:[[:space:]]*true[[:space:]]*$/{found=1; exit} END{exit !found}' "$1"; then
    echo user
  else
    echo model
  fi
}

if [[ "$LOCK" -eq 1 ]]; then
  [[ -n "$WANT" ]] || { echo "plugin-skills.sh: --lock needs a plugin name" >&2; exit 1; }
  for plugin_dir in "$cache"/*/"$WANT"/; do
    [[ -d "$plugin_dir" ]] || continue
    version_dir=$(ls -d "$plugin_dir"*/ 2>/dev/null | sort -V | tail -1)
    [[ -n "$version_dir" && -d "$version_dir/skills" ]] || continue
    printf '# %s %s\n' "$WANT" "$(basename "$version_dir")"
    while IFS= read -r skill_dir; do
      [[ -f "$skill_dir/SKILL.md" ]] || continue
      printf '%s\t%s\t%s\n' "$WANT" "$(basename "$skill_dir")" "$(invoker "$skill_dir/SKILL.md")"
    done < <(skill_dirs "$version_dir") | sort
    exit 0
  done
  exit 0
fi

for marketplace_dir in "$cache"/*/; do
  [[ -d "$marketplace_dir" ]] || continue
  for plugin_dir in "$marketplace_dir"*/; do
    [[ -d "$plugin_dir" ]] || continue
    plugin=$(basename "$plugin_dir")
    [[ -n "$WANT" && "$plugin" != "$WANT" ]] && continue
    for version_dir in "$plugin_dir"*/; do
      [[ -d "$version_dir/skills" ]] || continue
      while IFS= read -r skill_dir; do
        [[ -f "$skill_dir/SKILL.md" ]] || continue
        skill=$(basename "$skill_dir")
        if [[ "$WITH_PLUGIN" -eq 1 ]]; then
          printf '%s\t%s\n' "$plugin" "$skill"
        else
          printf '%s\n' "$skill"
        fi
      done < <(skill_dirs "$version_dir")
    done
  done
done | sort -u
