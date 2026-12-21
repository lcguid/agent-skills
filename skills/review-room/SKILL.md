---
name: review-room
description: Use when a grilling, PRD or design-review session would be easier to follow on a web page than in the terminal, or when the user asks to review Claude's work in a browser — publish a living document as a review page, round by round, that the leader reads and comments on.
---

# Review Room

## Overview

A review page shows Claude's work — a living document such as a PRD, explanations, and later questions and diagrams — in a browser, one page per topic, round by round. The page is served from the leader's own machine. Everything goes through the review server's HTTP interface: the page reads from it, and Claude writes to it with the commands below. Claude never edits the review data files directly.

This version publishes rounds of plain-English sections. Comments, questions, invitations, the final input and the workflow bar come in later versions of this skill.

## When to Use

- A grilling, PRD or design-review session starts, and a page would help the user follow it. **Ask first:** "Do you want to follow this on a review page?" Open one only on "yes".
- The user asks to see or review Claude's work in a browser.

## When NOT to Use

- A quick question or a small change that fits in one reply.
- Python 3 is not available on the machine (`python3 --version`). Say so and stop.

## Process

The commands live in this skill's `scripts/` folder. Find it whether the skill is installed per project or globally:

```bash
for base in .claude/skills ~/.claude/skills; do
  RR="$base/review-room/scripts/review_room.py"; [ -f "$RR" ] && break
done
```

### 1. Start a review

```bash
python3 "$RR" new --topic "CSV export" --project "$(basename "$(git rev-parse --show-toplevel 2>/dev/null || pwd)")"
```

It prints `{"review": "<folder>", "leader_token": "<token>"}`. Keep the folder as `REVIEW`. The review data lives there, under `~/.review-room/`, outside the repository.

### 2. Serve the page

Run the server in the background, so the session stays free:

```bash
python3 "$RR" serve --review "$REVIEW" --port 0
```

Its first line is `ready <url>`; its second is `leader <url>/?t=<token>` — the leader link. Give the leader link to the user. It is a secret: anyone who has it can act as the leader. To reach the page from another computer, the user opens an SSH tunnel to the port in `<url>`.

### 3. Publish a round

Write the round as a JSON file of blocks, then publish it:

```json
{"blocks": [
  {"id": "problem", "type": "section", "title": "Problem statement",
   "text": "Plain-English text. A blank line starts a new paragraph."}
]}
```

```bash
python3 "$RR" publish --review "$REVIEW" --file round.json
```

- Give every block a stable `id`. Keep the same `id` for the same block in later rounds.
- Write the text in plain English, in the spirit of ASD-STE100: short sentences, active voice, a concrete example for each abstract point.
- The page shows the latest round. Tell the user to reload it after you publish.
