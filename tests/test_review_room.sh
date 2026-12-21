#!/usr/bin/env bash
# tests/test_review_room.sh — run the review-room server tests (Python unittest)
# so tests/run.sh keeps running every test from one place.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python3 -I -m unittest discover -s "$REPO_ROOT/tests/review_room" -p 'test_*.py' 2>&1 | tail -4
exit "${PIPESTATUS[0]}"
