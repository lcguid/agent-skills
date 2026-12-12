#!/usr/bin/env bash
# tests/test_docs.sh — every relative link in the docs points at something real.
# A link to a moved file or a renamed heading fails here, not in a reader's
# browser. Anchors use GitHub's heading slugs.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$REPO_ROOT/tests/lib/assert.sh"

# GitHub's slug: lowercase; drop everything but letters, digits, spaces, - and _;
# each space becomes a hyphen.
slugs() {
  grep -E '^#{1,6} ' "$1" | sed -E 's/^#{1,6} +//' | tr '[:upper:]' '[:lower:]' \
    | sed -E 's/[^a-z0-9 _-]//g; s/ /-/g'
}

DOCS=("$REPO_ROOT/README.md" "$REPO_ROOT/SETUP.md" "$REPO_ROOT/CONTRIBUTING.md" "$REPO_ROOT"/docs/*.md)
for doc in "${DOCS[@]}"; do
  [[ -f "$doc" ]] || continue
  dir=$(dirname "$doc")
  # ](target) outside code: drop fenced blocks first.
  links=$(awk '/^```/{f=!f; next} !f' "$doc" | grep -oE '\]\([^) ]+\)' | sed -E 's/^\]\(//; s/\)$//' || true)
  for link in $links; do
    case "$link" in http*|mailto:*) continue ;; esac
    path=${link%%#*}; anchor=""
    [[ "$link" == *"#"* ]] && anchor=${link#*#}
    target="$doc"; [[ -n "$path" ]] && target="$dir/$path"
    name=${doc#"$REPO_ROOT"/}
    if [[ ! -e "$target" ]]; then _fail "$name: link to a missing file: $link"; continue; fi
    if [[ -n "$anchor" && "$target" == *.md ]]; then
      if slugs "$target" | grep -qxF "$anchor"; then _pass; else _fail "$name: no heading for anchor: $link"; fi
    else
      _pass
    fi
  done
done

# SETUP.md is the agent's procedure: it surveys, writes an impact and risk
# analysis before any change, and keeps its decision and undo tables.
for want in "## Phase 0 — Survey" "## Phase 1 — Impact and risk analysis" "Change nothing until the person accepts" "## Phase 4 — Report" "## Decisions" "## Undo"; do
  assert_file_contains "$REPO_ROOT/SETUP.md" "$want"
done

report_results
