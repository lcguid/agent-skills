#!/usr/bin/env bash
# tests/test_install.sh — install.sh deploys the pool the way Claude Code reads it.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$REPO_ROOT/tests/lib/assert.sh"
source "$REPO_ROOT/tests/lib/fixture.sh"

setup_fixture
trap teardown_fixture EXIT

INSTALL="$REPO_ROOT/scripts/install.sh"
pool_count=$(find "$REPO_ROOT/skills" -maxdepth 2 -name SKILL.md | wc -l)

# --- Global install: symlinks into ~/.claude/skills ---
"$INSTALL" --global >/dev/null
assert_dir_exists "$HOME/.claude/skills"
n=$(find "$HOME/.claude/skills" -maxdepth 1 -type l | wc -l)
if [[ "$n" -eq "$pool_count" ]]; then _pass; else _fail "global install linked $n, expected $pool_count"; fi

# Links must resolve — a broken link is a silently missing skill.
broken=$(find "$HOME/.claude/skills" -maxdepth 1 -xtype l | wc -l)
if [[ "$broken" -eq 0 ]]; then _pass; else _fail "$broken broken symlink(s) after global install"; fi

# Re-running must be idempotent, not accumulate or fail.
"$INSTALL" --global >/dev/null
n2=$(find "$HOME/.claude/skills" -maxdepth 1 -type l | wc -l)
if [[ "$n2" -eq "$pool_count" ]]; then _pass; else _fail "second global install changed count to $n2"; fi

# A stale real directory from an older install must be replaced by a symlink,
# otherwise that skill silently stops tracking the repo.
rm -rf "$HOME/.claude/skills/ship-it"
mkdir -p "$HOME/.claude/skills/ship-it"
echo "stale" > "$HOME/.claude/skills/ship-it/SKILL.md"
"$INSTALL" --global >/dev/null
assert_symlink "$HOME/.claude/skills/ship-it"

# --- Project install: copies into <DIR>/.claude/skills ---
PROJ="$TEST_HOME/proj"; mkdir -p "$PROJ"
"$INSTALL" --project "$PROJ" >/dev/null
assert_dir_exists "$PROJ/.claude/skills"
assert_file_exists "$PROJ/.claude/skills/engineering-constitution/SKILL.md"
# Copies, not symlinks — they get committed and shared.
if [[ ! -L "$PROJ/.claude/skills/engineering-constitution" ]]; then _pass; else _fail "project install should copy, not symlink"; fi
# Stack-specific skills are held back by default.
assert_file_missing "$PROJ/.claude/skills/cloud-delivery-aks"

# --all includes them.
PROJ2="$TEST_HOME/proj2"; mkdir -p "$PROJ2"
"$INSTALL" --project "$PROJ2" --all >/dev/null
assert_file_exists "$PROJ2/.claude/skills/cloud-delivery-aks/SKILL.md"

# --- Bundled skill assets survive both install modes ---
# A skill may ship scripts/templates next to SKILL.md so it works standalone in
# whatever repo it lands in. Both modes must carry those along.
assert_file_exists "$PROJ/.claude/skills/engineering-constitution/templates/CODING_STANDARDS.md"
assert_file_exists "$HOME/.claude/skills/engineering-constitution/templates/CODING_STANDARDS.md"
# review-room serves its page from files next to its script.
assert_file_exists "$PROJ/.claude/skills/review-room/page/index.html"
assert_file_exists "$PROJ/.claude/skills/review-room/page/page.js"
assert_file_exists "$HOME/.claude/skills/review-room/page/index.html"
# Its reading font travels with its licence.
assert_file_exists "$PROJ/.claude/skills/review-room/page/fonts/AtkinsonHyperlegibleNext-latin.woff2"
assert_file_exists "$PROJ/.claude/skills/review-room/page/fonts/OFL.txt"

# Any bundled script keeps its executable bit in a project install, and needs
# no extra tooling: these ship into arbitrary repos (no yq/jq/just).
for src in "$REPO_ROOT"/skills/*/scripts/*; do
  [[ -e "$src" ]] || continue
  rel=${src#"$REPO_ROOT"/skills/}
  if [[ -x "$PROJ/.claude/skills/$rel" ]]; then _pass; else _fail "project install lost the executable bit on $rel"; fi
  for tool in yq jq just; do
    if grep -qE "(^|[^a-z-])$tool " "$src"; then _fail "$rel depends on '$tool'" "bundled scripts must need no extra tooling"; else _pass; fi
  done
done

# --- Switching clones: links into the previous clone do not stay behind ---
# A re-clone or a move leaves ~/.claude/skills linked to the old clone. A skill
# the new clone does not have would keep loading from the old one. Each pool is
# a fixture clone: skills/ plus scripts/install.sh, as a real clone has.
make_clone() {   # make_clone <dir> <skill>...
  local dir="$1"; shift
  mkdir -p "$dir/scripts"
  echo "# stub" > "$dir/scripts/install.sh"
  for s in "$@"; do
    mkdir -p "$dir/skills/$s"
    printf -- '---\nname: %s\ndescription: Use when testing.\n---\n' "$s" > "$dir/skills/$s/SKILL.md"
  done
}
REAL_HOME="$HOME"
export HOME="$TEST_HOME/switch-home"
mkdir -p "$HOME/.claude/skills"
CLONE_A="$TEST_HOME/clone-a"; CLONE_B="$TEST_HOME/clone-b"
make_clone "$CLONE_A" shared only-in-a
make_clone "$CLONE_B" shared only-in-b
SK="$HOME/.claude/skills"

# Things the user made that are not an agent-skills clone must stay as they are.
mkdir -p "$TEST_HOME/elsewhere/skills/mine"
echo "x" > "$TEST_HOME/elsewhere/skills/mine/SKILL.md"
ln -s "$TEST_HOME/elsewhere/skills/mine" "$SK/mine"
ln -s "$TEST_HOME/gone/skills/lost" "$SK/lost"            # broken, not a clone
mkdir -p "$SK/handmade"; echo "x" > "$SK/handmade/SKILL.md"  # a real directory

AGENT_SKILLS_DIR="$CLONE_A" "$INSTALL" --global >/dev/null
assert_symlink_target "$SK/only-in-a" "$CLONE_A/skills/only-in-a"

out=$(AGENT_SKILLS_DIR="$CLONE_B" "$INSTALL" --global)
assert_symlink_target "$SK/shared" "$CLONE_B/skills/shared"
assert_symlink_target "$SK/only-in-b" "$CLONE_B/skills/only-in-b"
if [[ ! -L "$SK/only-in-a" && ! -e "$SK/only-in-a" ]]; then _pass; else _fail "link into the previous clone stayed: only-in-a"; fi
if grep -q "only-in-a" <<<"$out"; then _pass; else _fail "installer should list the link it removed" "got: $out"; fi
# The old clone itself is not touched.
assert_file_exists "$CLONE_A/skills/only-in-a/SKILL.md"
assert_symlink_target "$SK/mine" "$TEST_HOME/elsewhere/skills/mine"
assert_symlink_target "$SK/lost" "$TEST_HOME/gone/skills/lost"
if [[ -d "$SK/handmade" && ! -L "$SK/handmade" ]]; then _pass; else _fail "a real directory was removed or replaced"; fi
assert_file_exists "$SK/handmade/SKILL.md"

# And back again: the other direction prunes too.
AGENT_SKILLS_DIR="$CLONE_A" "$INSTALL" --global >/dev/null
assert_symlink_target "$SK/shared" "$CLONE_A/skills/shared"
if [[ ! -L "$SK/only-in-b" ]]; then _pass; else _fail "link into the previous clone stayed: only-in-b"; fi
assert_symlink_target "$SK/mine" "$TEST_HOME/elsewhere/skills/mine"
export HOME="$REAL_HOME"

# --- Refuses a name an installed plugin already owns ---
mkdir -p "$HOME/.claude/plugins/cache/mp/fakepower/1.0.0/skills/ship-it"
echo "x" > "$HOME/.claude/plugins/cache/mp/fakepower/1.0.0/skills/ship-it/SKILL.md"
set +e
err=$("$INSTALL" --global 2>&1); rc=$?
set -e
assert_exit_nonzero "$rc"
if grep -q "fakepower" <<<"$err"; then _pass; else _fail "error should name the owning plugin" "got: $err"; fi

# This repo ships as a plugin too, and its root skills/ is the conventional
# plugin skills path — so a marketplace install would report every skill as
# plugin-owned. That is not a real conflict (both copies are this repo), so it
# must warn and proceed rather than abort.
rm -rf "$HOME/.claude/plugins/cache/mp/fakepower"
mkdir -p "$HOME/.claude/plugins/cache/mp/lcguid-agent-skills/0.6.0/skills/ship-it"
echo "x" > "$HOME/.claude/plugins/cache/mp/lcguid-agent-skills/0.6.0/skills/ship-it/SKILL.md"
set +e
out=$("$INSTALL" --global 2>&1); rc=$?
set -e
assert_exit_zero "$rc"
if grep -qi "duplicate\|also installed as a plugin" <<<"$out"; then _pass; else _fail "self-collision should warn about duplicates" "got: $out"; fi
n=$(find "$HOME/.claude/skills" -maxdepth 1 -type l | wc -l)
if [[ "$n" -eq "$pool_count" ]]; then _pass; else _fail "self-collision blocked the install ($n linked)"; fi

# A genuine third-party collision must still abort, even alongside our own.
mkdir -p "$HOME/.claude/plugins/cache/mp/otherpower/1.0.0/skills/ship-it"
echo "x" > "$HOME/.claude/plugins/cache/mp/otherpower/1.0.0/skills/ship-it/SKILL.md"
set +e
err=$("$INSTALL" --global 2>&1); rc=$?
set -e
assert_exit_nonzero "$rc"
if grep -q "otherpower" <<<"$err"; then _pass; else _fail "third-party collision should still abort" "got: $err"; fi
rm -rf "$HOME/.claude/plugins/cache/mp/otherpower" "$HOME/.claude/plugins/cache/mp/lcguid-agent-skills"

# Override escape hatch still works.
mkdir -p "$HOME/.claude/plugins/cache/mp/fakepower/1.0.0/skills/ship-it"
echo "x" > "$HOME/.claude/plugins/cache/mp/fakepower/1.0.0/skills/ship-it/SKILL.md"
set +e
ALLOW_PLUGIN_SKILL_COLLISION=1 "$INSTALL" --global >/dev/null 2>&1; rc=$?
set -e
assert_exit_zero "$rc"

# --- Bad usage fails loudly ---
set +e
"$INSTALL" >/dev/null 2>&1; rc=$?
set -e
assert_exit_nonzero "$rc"

report_results
