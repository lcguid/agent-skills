#!/usr/bin/env bash
# tests/test_review_room.sh — run the review-room server tests (Python unittest)
# so tests/run.sh keeps running every test from one place. They start real
# servers on loopback, so they are medium tests, not small ones.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
out=$(PYTHONDONTWRITEBYTECODE=1 python3 -I -m unittest discover -s "$REPO_ROOT/tests/review_room" -p 'test_*.py' 2>&1) && rc=0 || rc=$?
if [[ $rc -eq 0 ]]; then grep '^page tests use ' <<<"$out" || true; tail -3 <<<"$out"; else printf '%s\n' "$out"; fi
exit "$rc"
