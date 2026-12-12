#!/usr/bin/env bash
# tests/test_attribution_pattern.sh — the "No AI Attribution" pattern.
# The check blocks a merge, so a wrong match stops a human contributor.
# Each case below is one real line; the pattern must block or pass it.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$REPO_ROOT/tests/lib/assert.sh"

extract() { grep -o "PAT='.*'" "$1" | head -1 | sed "s/^PAT='//; s/'\$//"; }

WORKFLOW_PAT=$(extract "$REPO_ROOT/.github/workflows/pull-request.yml")
TEMPLATE_PAT=$(extract "$REPO_ROOT/skills/init-repo-CI/SKILL.md")

# This repo's CI and the template it gives other repos must use one pattern.
if [[ -n "$WORKFLOW_PAT" && "$WORKFLOW_PAT" == "$TEMPLATE_PAT" ]]; then
  _pass
else
  _fail "the workflow and init-repo-CI patterns differ" "change both in the same commit"
fi

check() {
  local want="$1" line="$2" got=pass
  if printf '%s\n' "$line" | grep -Eiq "$WORKFLOW_PAT"; then got=block; fi
  if [[ "$got" == "$want" ]]; then _pass; else _fail "expected $want, got $got: $line"; fi
}

# AI attribution: must block.
check block 'Co-authored-by: Claude Opus 5.5 <noreply@anthropic.com>'
check block 'Co-Authored-By: Claude <noreply@anthropic.com>'
check block 'Co-authored-by: Claude Code <bot@example.com>'
check block 'Generated with [Claude Code](https://claude.com/claude-code)'

# Humans and prose: must pass.
check pass 'Co-authored-by: Claude Monet <claude@example.com>'
check pass 'Co-authored-by: Jane Doe <jane@philanthropic.org>'
check pass 'fix: stop Claude from adding trailers'

report_results
