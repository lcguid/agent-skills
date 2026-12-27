#!/usr/bin/env bash
# tests/test_review_room_page.sh — review-room seam 2: the page in headless Chromium.
# Only what exists only in the browser is tested here; behavior lives at the
# server's HTTP interface (tests/review_room/). Skips when no Chromium exists.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$REPO_ROOT/tests/lib/assert.sh"
CLI="$REPO_ROOT/skills/review-room/scripts/review_room.py"

BROWSER=$(command -v chromium || command -v chromium-browser || command -v google-chrome || command -v google-chrome-stable || true)
if [[ -z "$BROWSER" ]]; then
  # Locally a missing browser is a skip; in CI it is a failure, or seam 2 would
  # silently never run there.
  if [[ -n "${CI:-}" ]]; then echo "FAIL: no Chromium found in CI" >&2; exit 1; fi
  echo "  skipped: no Chromium found"; exit 0
fi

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

dom=$(timeout 60 "$BROWSER" --headless=new --no-sandbox --disable-gpu --virtual-time-budget=5000 --dump-dom "$url/?t=$token" 2>/dev/null)
for want in "Problem statement" "Reviews happen in a terminal, where nobody else can see them." "CSV export"; do
  if grep -qF -- "$want" <<<"$dom"; then _pass; else _fail "the page does not show: $want"; fi
done

report_results
