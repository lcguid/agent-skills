#!/usr/bin/env bash
# tests/test_test_changes_check.sh — the "Test Changes" CI check.
# A PR that modifies, renames or deletes an EXISTING test file must explain it
# under "## Test changes" (tests-as-a-control). New test files need no note.
# This pins which paths count as tests, in both copies of the pattern.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$REPO_ROOT/tests/lib/assert.sh"

extract() { grep -o "TEST_PAT='.*'" "$1" | head -1 | sed "s/^TEST_PAT='//; s/'\$//"; }
WORKFLOW_PAT=$(extract "$REPO_ROOT/.github/workflows/pull-request.yml")
TEMPLATE_PAT=$(extract "$REPO_ROOT/skills/init-repo-CI/SKILL.md")

if [[ -n "$WORKFLOW_PAT" && "$WORKFLOW_PAT" == "$TEMPLATE_PAT" ]]; then
  _pass
else
  _fail "the workflow and init-repo-CI test patterns differ, or one is missing" "change both in the same commit"
fi

check() {
  local want="$1" path="$2" got=other
  if printf '%s\n' "$path" | grep -Eq "$WORKFLOW_PAT"; then got=test; fi
  if [[ "$got" == "$want" ]]; then _pass; else _fail "expected $want, got $got: $path"; fi
}

check test  'tests/test_skills.sh'
check test  'src/report/export.test.ts'
check test  'web/src/Button.spec.tsx'
check test  'pkg/invoice/total_test.go'
check test  'app/test_models.py'
check test  'src/__tests__/totals.js'
check test  'spec/models/user_spec.rb'
check other 'src/testing.ts'
check other 'docs/test-plan.md'
check other 'src/contest.py'
check other 'lib/attest_signature.py'

for f in "$REPO_ROOT/.github/workflows/pull-request.yml" "$REPO_ROOT/skills/init-repo-CI/SKILL.md"; do
  assert_file_contains "$f" "name: Test Changes"
  assert_file_contains "$f" "Test changes"
done

# Run the job's own script against a scratch repo. Extract it from the
# workflow, so the test exercises exactly what CI runs.
SCRIPT=$(mktemp); SCRATCH=$(mktemp -d)
trap 'rm -rf "$SCRIPT" "$SCRATCH"' EXIT
awk '/name: Test Changes/{f=1} f && /run: \|/{r=1; next} r && /^  [a-z]/{exit} r && NF{sub(/^          /, ""); print}' \
  "$REPO_ROOT/.github/workflows/pull-request.yml" > "$SCRIPT"
(
  cd "$SCRATCH" && git init -q && git config user.email t@t && git config user.name t
  mkdir -p tests src && echo a > tests/test_a.sh && echo x > src/x.ts
  git add . && git commit -qm base
)
BASE=$(git -C "$SCRATCH" rev-parse HEAD)

scenario() {  # <want-exit> <description> <PR body> ; the branch is already built
  local want="$1" what="$2" body="$3" got=0
  ( cd "$SCRATCH" && BASE_SHA="$BASE" HEAD_SHA=$(git rev-parse HEAD) PR_BODY="$body" bash "$SCRIPT" ) >/dev/null 2>&1 || got=$?
  if [[ "$got" == "$want" ]]; then _pass; else _fail "Test Changes: $what — expected exit $want, got $got"; fi
}
branch() { git -C "$SCRATCH" checkout -q -b "$1" "$BASE"; }

branch edit;  echo b >> "$SCRATCH/tests/test_a.sh"; git -C "$SCRATCH" commit -qam edit
scenario 1 "edited test, no note" "## Summary"
scenario 0 "edited test, with note" $'## Summary\n\n## Test changes\n- test_a: why'
scenario 1 "edited test, note only inside the template comment" $'## Summary\n<!--\n## Test changes\n-->'
branch new;   echo n > "$SCRATCH/tests/test_new.sh"; git -C "$SCRATCH" add .; git -C "$SCRATCH" commit -qm new
scenario 0 "new test only" "## Summary"
branch del;   git -C "$SCRATCH" rm -q tests/test_a.sh; git -C "$SCRATCH" commit -qm del
scenario 1 "deleted test, no note" ""
branch space; mkdir -p "$SCRATCH/src/a b"; echo t > "$SCRATCH/src/a b/c.test.ts"; git -C "$SCRATCH" add .; git -C "$SCRATCH" commit -qm add
BASE=$(git -C "$SCRATCH" rev-parse HEAD); echo u >> "$SCRATCH/src/a b/c.test.ts"; git -C "$SCRATCH" commit -qam edit
scenario 1 "edited test in a path with a space, no note" "## Summary"

report_results
