#!/usr/bin/env bash
# tests/test_skill_arguments.sh — skills survive being loaded with arguments.
# When Claude Code loads a skill with arguments (for example `/work-on 10`),
# it replaces `$0`, `$1`, ... in the SKILL.md text with the argument words.
# An awk `$0` or a shell `$1` then silently becomes something else, so no
# SKILL.md may contain `$` followed by a digit. The whole file is checked, not
# only code blocks: the replacement does not care where the text is.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$REPO_ROOT/tests/lib/assert.sh"

POOL="$REPO_ROOT/skills"

for skill in "$POOL"/*/SKILL.md; do
  name=$(basename "$(dirname "$skill")")
  hits=$(grep -n '\$[0-9]' "$skill" || true)
  if [[ -z "$hits" ]]; then
    _pass
  else
    _fail "$name: SKILL.md contains \$ followed by a digit; Claude Code replaces it with an argument" "$hits"
  fi
done

# The lint itself must catch the pattern that caused issue #24.
FAKE=$(mktemp -d)
trap 'rm -rf "$FAKE"' EXIT
printf '%s\n' "awk '/^worktree /{w=substr(\$0,10)}'" > "$FAKE/SKILL.md"
if grep -q '\$[0-9]' "$FAKE/SKILL.md"; then _pass; else _fail "the lint pattern misses an awk \$0"; fi

# ship-it's setup block must still find the worktree of the ticket's branch.
# Run the block itself, from the SKILL.md, in a scratch repository.
SHIP="$POOL/ship-it/SKILL.md"
block=$(awk '/^N=42 /{f=1} f && /^```/{exit} f{print}' "$SHIP" | grep -v '^REPO=')
if [[ "$block" == *"WT="* ]]; then _pass; else _fail "ship-it: setup block with N= and WT= not found"; fi

SCRATCH="$FAKE/repo"
git init -q -b main "$SCRATCH"
git -C "$SCRATCH" -c user.email=t@t -c user.name=t commit -q --allow-empty -m base
git -C "$SCRATCH" worktree add -q -b feat/42-thing "$FAKE/wt 42"
git -C "$SCRATCH" worktree add -q -b feat/7-other "$FAKE/wt7"

lookup() {  # <dir>: run the block from <dir>, print BRANCH and WT
  (cd "$1" && eval "$block" && printf '%s|%s\n' "$BRANCH" "$WT")
}
want="feat/42-thing|$FAKE/wt 42"
got=$(lookup "$SCRATCH");     [[ "$got" == "$want" ]] && _pass || _fail "ship-it: lookup from the main checkout" "want '$want', got '$got'"
got=$(lookup "$FAKE/wt7");    [[ "$got" == "$want" ]] && _pass || _fail "ship-it: lookup from another worktree" "want '$want', got '$got'"
got=$(lookup "$FAKE/wt 42");  [[ "$got" == "$want" ]] && _pass || _fail "ship-it: lookup from its own worktree" "want '$want', got '$got'"

# Before Phase 2 there is no branch: both values stay empty.
git -C "$SCRATCH" worktree remove "$FAKE/wt 42"
git -C "$SCRATCH" branch -q -D feat/42-thing
got=$(lookup "$SCRATCH");     [[ "$got" == "|" ]] && _pass || _fail "ship-it: no branch yet must give empty values" "got '$got'"

report_results
