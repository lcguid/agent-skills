#!/usr/bin/env bash
# tests/test_review_room_page.sh — review-room seam 2: the page in a headless browser.
# Only what exists only in the browser is tested here; behavior lives at the
# server's HTTP interface (tests/review_room/). The browser is chosen by
# tests/review_room/browser.py: Chromium, or headless Firefox when local Chromium
# cannot load a page from 127.0.0.1. Skips locally when no browser exists.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$REPO_ROOT/tests/lib/assert.sh"
CLI="$REPO_ROOT/skills/review-room/scripts/review_room.py"

export REVIEW_ROOM_HOME=$(mktemp -d)
review=$(python3 -I "$CLI" new --topic "CSV export" --project demo | python3 -I -c 'import json,sys; d=json.load(sys.stdin); print(d["review"]+" "+d["leader_token"])')
dir=${review% *}; token=${review#* }
python3 -I "$CLI" serve --review "$dir" --port 0 > "$REVIEW_ROOM_HOME/serve.out" &
pid=$!
trap 'kill $pid 2>/dev/null; rm -rf "$REVIEW_ROOM_HOME"' EXIT
for _ in $(seq 50); do grep -q '^ready ' "$REVIEW_ROOM_HOME/serve.out" 2>/dev/null && break; sleep 0.1; done
url=$(awk '/^ready /{print $2}' "$REVIEW_ROOM_HOME/serve.out")

cat > "$REVIEW_ROOM_HOME/round.json" <<'JSON'
{"blocks": [{"id": "problem", "type": "section", "title": "Problem statement",
             "text": "Reviews happen in a terminal, where nobody else can see them."}]}
JSON
python3 -I "$CLI" publish --review "$dir" --file "$REVIEW_ROOM_HOME/round.json" >/dev/null

# Locally a missing browser is a skip (exit 3); in CI browser.py fails without
# Chromium, or seam 2 would silently never run there.
dom=$(timeout 90 python3 -I "$REPO_ROOT/tests/review_room/browser.py" dom "$url/?t=$token" \
  --until "document.querySelector('[data-block=\"problem\"]') !== null") && rc=0 || rc=$?
if [[ $rc -eq 3 ]]; then echo "  skipped: no browser found"; exit 0; fi
if [[ $rc -ne 0 ]]; then echo "FAIL: the browser did not run (exit $rc)" >&2; exit 1; fi
for want in "Problem statement" "Reviews happen in a terminal, where nobody else can see them." "CSV export"; do
  if grep -qF -- "$want" <<<"$dom"; then _pass; else _fail "the page does not show: $want"; fi
done

report_results
