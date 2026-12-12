#!/usr/bin/env bash
# tests/test_skills.sh — lint the skill pool.
# These are the invariants that make a skill discoverable and correctly
# triggered by Claude Code, so they are worth enforcing on every commit.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$REPO_ROOT/tests/lib/assert.sh"

POOL="$REPO_ROOT/skills"

assert_dir_exists "$POOL"

count=0
for dir in "$POOL"/*/; do
  [[ -d "$dir" ]] || continue
  name=$(basename "$dir")
  skill="$dir/SKILL.md"
  count=$((count + 1))

  # Every skill directory must actually hold a SKILL.md.
  if [[ -f "$skill" ]]; then _pass; else _fail "$name: missing SKILL.md"; continue; fi

  # Frontmatter must open on line 1 and close again, or the loader ignores it.
  if [[ "$(head -1 "$skill")" == "---" ]]; then
    _pass
  else
    _fail "$name: SKILL.md must start with '---' frontmatter"
    continue
  fi
  if [[ "$(sed -n '2,40p' "$skill" | grep -cx -- '---')" -ge 1 ]]; then
    _pass
  else
    _fail "$name: frontmatter is not closed within the first 40 lines"
    continue
  fi

  fm=$(sed -n '2,/^---$/p' "$skill")

  # name: must be present and match the directory, or invocation breaks.
  fm_name=$(grep -m1 '^name:' <<<"$fm" | sed 's/^name:[[:space:]]*//; s/^"//; s/"$//' || true)
  if [[ -n "$fm_name" ]]; then _pass; else _fail "$name: frontmatter has no 'name:'"; fi
  if [[ "$fm_name" == "$name" ]]; then
    _pass
  else
    _fail "$name: frontmatter name '$fm_name' does not match directory" "they must be identical"
  fi

  # description: is the only part always loaded into context — it decides
  # whether the skill triggers at the right moment.
  fm_desc=$(grep -m1 '^description:' <<<"$fm" | sed 's/^description:[[:space:]]*//; s/^"//; s/"$//' || true)
  if [[ -n "$fm_desc" ]]; then _pass; else _fail "$name: frontmatter has no 'description:'"; fi
  if [[ "${#fm_desc}" -ge 40 ]]; then
    _pass
  else
    _fail "$name: description is too short (${#fm_desc} chars)" "state the trigger conditions"
  fi
  if grep -qi "use when\|use this when\|use before\|use during" <<<"$fm_desc"; then
    _pass
  else
    _fail "$name: description should start from trigger conditions ('Use when ...')" "got: $fm_desc"
  fi
done

if [[ "$count" -gt 0 ]]; then _pass; else _fail "skills/ contains no skills"; fi

# No skill may reuse a name shipped by an installed plugin — the plugin owns it.
plugin_skills=$("$REPO_ROOT/scripts/plugin-skills.sh" 2>/dev/null || true)
if [[ -n "$plugin_skills" ]]; then
  collided=""
  while read -r s; do
    [[ -z "$s" ]] && continue
    [[ -d "$POOL/$s" ]] && collided="$collided $s"
  done <<<"$plugin_skills"
  if [[ -z "$collided" ]]; then
    _pass
  else
    _fail "skills/ reuses plugin-owned name(s):$collided" "the installed plugin is the source of truth"
  fi
fi

# Tier names are preview → staging → production. "Alpha" was ambiguous — a
# persistent tier in Article XIX, an ephemeral per-PR environment elsewhere —
# and is retired.
stale_alpha=$(grep -rlin '\balpha\b' "$POOL" || true)
if [[ -z "$stale_alpha" ]]; then
  _pass
else
  _fail "skills use the retired tier name 'alpha'" "$(echo "$stale_alpha" | tr '\n' ' ')"
fi

CONST="$POOL/engineering-constitution/references/engineering-constitution.md"
assert_file_contains "$CONST" "Container images build in CI"
assert_file_contains "$CONST" "Enforcement mode is declared, never assumed"

assert_file_contains "$POOL/merge-gates-and-automation/SKILL.md" "advisory"
assert_file_contains "$POOL/merge-gates-and-automation/SKILL.md" "Declare the enforcement mode"

# NOTE: `merge-gates-and-automation` deliberately contains the phrase "build the
# image locally" in a Common Rationalizations row. That does NOT match the fixed
# string below. If you ever reword that row to "build locally", this check fails
# on the repo's own text.
# The Article VIII local-build exception is retired everywhere: images build in CI.
local_build=$(grep -rln 'build locally' "$POOL" --include='*.md' || true)
if [[ -z "$local_build" ]]; then
  _pass
else
  _fail "skills still describe local image builds" "$(echo "$local_build" | tr '\n' ' ')"
fi

assert_file_contains "$POOL/resilience-and-deploy-safety/SKILL.md" "production runs only a digest a lower environment validated"
assert_file_contains "$POOL/resilience-and-deploy-safety/SKILL.md" "A human decision precedes production"

assert_file_contains "$POOL/cloud-delivery-aks/SKILL.md" "imagetools create"
assert_file_contains "$POOL/cloud-delivery-aks/SKILL.md" "workflow_dispatch"

assert_file_contains "$POOL/ship-it/SKILL.md" "Shipping ends at the preview"

# TIER 2 is a pointer layer, not a second copy of the stack skills. Each of the
# seven stack articles (XIII-XIX) names the skill that owns its mechanism, and
# the tier as a whole stays short enough that mechanism detail cannot creep back
# in. The always-on constitution must not assert one stack's laws on a project
# using another.
CONST="$POOL/engineering-constitution/references/engineering-constitution.md"
owned=$(grep -c '^\*\*Owned by:\*\*' "$CONST" || true)
if [[ "$owned" -eq 7 ]]; then
  _pass
else
  _fail "expected 7 'Owned by:' pointers in TIER 2, found $owned" "each of Articles XIII-XIX names the skill owning its mechanism"
fi

tier2_lines=$(awk '/^# TIER 2/,/^## Article XX/' "$CONST" | wc -l)
if [[ "$tier2_lines" -lt 60 ]]; then
  _pass
else
  _fail "TIER 2 has regrown to $tier2_lines lines (limit 60)" "mechanism detail belongs in the stack skills, not the always-on constitution"
fi

# Nothing before TIER 2 may name a specific stack. Tier 1 and the reading
# instructions travel to every project unchanged, so a stack noun here asserts
# one project's tooling on every other one.
tier1=$(awk '/^# TIER 2/{exit} {print}' "$CONST")
stack_leak=$(printf '%s' "$tier1" | grep -icE 'PostGraphile|PostgreSQL|Kubernetes|Azure|graphile-migrate|\bAKS\b' || true)
if [[ "$stack_leak" -eq 0 ]]; then
  _pass
else
  _fail "Tier 1 names a specific stack on $stack_leak line(s)" "the stack profile is declared per project (Article XX), never assumed in the always-on text"
fi

# Defects found by executing the skills rather than reading them. Each fix is
# pinned so it cannot quietly regress.
assert_file_contains "$POOL/tests-as-a-control/SKILL.md" "An assertion that passes before the change is not a control"
assert_file_contains "$POOL/init-repo-CI/SKILL.md" "create-github-app-token"

# Each TIER 2 article names a ROLE, not a canonical skill. Naming one skill tells
# every project that skill owns its mechanism -- which is how AKS ended up
# mandatory for projects that do not use Kubernetes.
roles=$(grep '^\*\*Owned by:\*\*' "$CONST" | grep -c 'role' || true)
if [[ "$roles" -eq 7 ]]; then
  _pass
else
  _fail "only $roles of 7 TIER 2 articles name a role" "an article that names one skill makes that skill mandatory everywhere"
fi

# ── Method layer (ADR-0003) ─────────────────────────────────────────────────
# The method skills come from mattpocock-skills, and the constitution routes to them.
CSKILL="$POOL/engineering-constitution/SKILL.md"
# grill-with-docs, to-spec and to-tickets are user-invoked only
# (disable-model-invocation), so the routing must ask the user to run them.
assert_file_contains "$CSKILL" "Ask the user to run \`/grill-with-docs\`"
assert_file_contains "$CSKILL" "mattpocock-skills:grilling"
assert_file_contains "$CSKILL" "mattpocock-skills:domain-modeling"
if grep -q 'mattpocock-skills:\(grill-with-docs\|to-spec\|to-tickets\|implement\)\b' "$CSKILL"; then
  _fail "the constitution asks the agent to invoke a user-only skill"
else
  _pass
fi
assert_file_contains "$CSKILL" "## The Risk Check"
assert_file_contains "$CSKILL" "**Blast radius**"

# Article I starts with the risk check: door and blast radius decide whether a
# design must be approved before code.
assert_file_contains "$CONST" "**Door**"
assert_file_contains "$CONST" "**Blast radius**"
assert_file_contains "$CONST" "one-way door"

# Article II: ADRs in docs/adr, rejected options required, deferred ideas are
# tracker issues. The old index/archive system is gone.
assert_file_contains "$CONST" "docs/adr/NNNN-slug.md"
assert_file_contains "$CONST" "names the options that were rejected"
assert_file_contains "$CONST" "label \`deferred\`"
stale=$(grep -rn -i -E 'decision records?\b|future considerations|index of all decisions|\barchive\b' "$POOL" --include=*.md | grep -v -E "/init-repo-CI/SKILL.md:[0-9]+:.*(docs/superpowers|docs/archive|[Rr]ejected [Aa]lternatives)" || true)
# init-repo-CI's "adopt existing records" step names other formats on purpose.
if [[ -z "$stale" ]]; then _pass; else _fail "old record-system terms remain" "$stale"; fi

# The CODING_STANDARDS.md template travels with the constitution skill.
STD="$POOL/engineering-constitution/templates/CODING_STANDARDS.md"
assert_file_exists "$STD"
assert_file_contains "$STD" "do not edit the test first"
assert_file_contains "$STD" "Do not flag Duplicated Code in test files"
assert_file_contains "$STD" "names the options that were rejected"

# ── tests-as-a-control (ADR-0003) ───────────────────────────────────────────
# New behavior uses the mattpocock-skills tdd loop; an existing test that breaks
# is changed only after it fails, in its own commit, with a "Test changes" note.
TAC="$POOL/tests-as-a-control/SKILL.md"
assert_file_contains "$TAC" "mattpocock-skills:tdd"
assert_file_contains "$TAC" "Change the code. Do not touch the existing tests."
assert_file_contains "$TAC" "**own commit**"
assert_file_contains "$TAC" "permission matrix is not optional"
assert_file_contains "$CONST" "A broken existing test is changed only after it has failed."
if grep -q 'superpowers:' "$TAC"; then _fail "tests-as-a-control still names a superpowers skill"; else _pass; fi

# ── change-hygiene (ADR-0003) ─────────────────────────────────────
# Production duplication follows the code-review smell; tests stay DAMP; reuse
# comes before new code.
HYG="$POOL/change-hygiene-and-code-craft/SKILL.md"
assert_file_contains "$HYG" "Reuse before you write."
assert_file_contains "$HYG" "mattpocock-skills:code-review"
assert_file_contains "$CONST" "Reuse before you write."

# ── ship-it: the GitHub ticket lifecycle (ADR-0003) ─────────────────
SHIP="$POOL/ship-it/SKILL.md"
assert_file_contains "$SHIP" "gh issue edit \"\$N\" --add-assignee @me"
assert_file_contains "$SHIP" "worktree add -b"
assert_file_contains "$SHIP" "Closes #"
assert_file_contains "$SHIP" "mattpocock-skills:tdd"
assert_file_contains "$SHIP" "mattpocock-skills:code-review"
assert_file_contains "$SHIP" "mattpocock-skills:pr"
# GitHub forbids self-approval and agents act with the user's login, so the
# merge waits for an approval the agent cannot produce itself.
assert_file_contains "$SHIP" "Never post \`/approve\` yourself"
assert_file_contains "$SHIP" "--match-head-commit"
assert_file_contains "$SHIP" "Shell state does not survive between commands"
assert_file_contains "$SHIP" "Never use \`--force\`"
assert_file_contains "$SHIP" 'worktree remove "$WT"'
# Cleanup must not switch the user's main checkout (it may hold their WIP).
if grep -q 'git switch main\|git checkout main' "$SHIP"; then _fail "ship-it switches the user's main checkout"; else _pass; fi
if grep -q 'superpowers' "$SHIP"; then _fail "ship-it still depends on superpowers"; else _pass; fi
# /implement is user-invoked only; ship-it must not try to invoke it.
if grep -q 'mattpocock-skills:implement' "$SHIP"; then _fail "ship-it invokes the user-only implement skill"; else _pass; fi

# ── init-repo-CI: the GitHub coordination layer (ADR-0003) ────────────
IRC="$POOL/init-repo-CI/SKILL.md"
assert_file_contains "$IRC" ".github/ISSUE_TEMPLATE/agent-task.yml"
assert_file_contains "$IRC" "create_label deferred"
assert_file_contains "$IRC" "gh project create"
assert_file_contains "$IRC" "CODING_STANDARDS.md"
assert_file_contains "$IRC" "docs/adr/NNNN-project-profile.md"
assert_file_contains "$IRC" "## Stack profile"
assert_file_contains "$IRC" "create_label ready-for-agent"
assert_file_contains "$IRC" "create_label wontfix"
# Existing labels are never overwritten.
if grep -q "gh label create.*--force" "$IRC" "$POOL/ship-it/SKILL.md"; then _fail "a skill overwrites existing labels with --force"; else _pass; fi
assert_file_contains "$IRC" "ASD-STE100"
assert_file_contains "$IRC" "Adopt existing records"
assert_file_contains "$IRC" "/setup-matt-pocock-skills"
# The "Test changes" rule is now enforced by CI where init-repo-CI installed it.
assert_file_contains "$POOL/tests-as-a-control/SKILL.md" "\`init-repo-CI\` installs a CI check"
assert_file_contains "$CONST" "the \"Test Changes\" CI job"

# The workflow permissions that release-please needs are set through the API
# (after the user's "yes"), not left to a person in the web interface.
assert_file_contains "$IRC" "actions/permissions/workflow"
assert_file_contains "$IRC" "default_workflow_permissions=write"
if grep -q 'Settings → Actions → General → Workflow permissions' "$REPO_ROOT/SETUP.md"; then
  _fail "SETUP.md still lists the workflow permissions as a person-only step"
else
  _pass
fi

report_results
