---
name: review-room
description: Use when a grilling, PRD or design-review session would be easier to follow on a web page than in the terminal, or when the user asks to review Claude's work in a browser — publish a living document as a review page, round by round, that the leader reads and comments on.
---

# Review Room

## Overview

A review page shows Claude's work — a living document such as a PRD, explanations, and later questions and diagrams — in a browser, one page per topic, round by round. The page is served from the leader's own machine. Everything goes through the review server's HTTP interface: the page reads from it, and Claude writes to it with the commands below. Claude never edits the review data files directly.

This version publishes rounds of plain-English sections, paragraphs and list items. The leader comments on any one of them, or on a quoted part of one, and Claude replies in place. When the leader clicks "Submit round to Claude", the Claude session wakes, and Claude publishes the next round on the same page and link. Questions, invitations, the final input and the workflow bar come in later versions of this skill.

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

It prints `{"review": "<folder>", "leader_token": "<token>", "claude_token": "<token>"}`. Keep the folder as `REVIEW`. The commands below find the tokens themselves; never give the Claude token to anyone. The review data lives there, under `~/.review-room/`, outside the repository.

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
   "text": "Plain-English text. A blank line starts a new paragraph."},
  {"id": "stories", "type": "section", "title": "User stories", "blocks": [
    {"id": "stories-intro", "type": "paragraph", "text": "One paragraph that people can comment on alone."},
    {"id": "us-1", "type": "item", "text": "As the leader, I want a page, so that I read in a browser."},
    {"id": "us-2", "type": "item", "text": "As the leader, I want to invite people, so that they comment."}
  ]}
]}
```

```bash
python3 "$RR" publish --review "$REVIEW" --file round.json
```

- A section holds a `title`, an optional `text`, and optional `blocks`: `paragraph` and `item` blocks. Items that follow each other show as one list. People comment on a section, a paragraph or an item.
- Give every block a stable `id`, unique in the round. Keep the same `id` for the same block in later rounds: comments stay on the block with that `id`. For example, user story 3 is `us-3` in every round.
- Make each user story, decision or paragraph that people may discuss its own block. Text in a section's `text` can only get comments on the whole section.
- Write the text in plain English, in the spirit of ASD-STE100: short sentences, active voice, a concrete example for each abstract point.
- From round 2 on, add a `"changes"` list next to `"blocks"`: one short plain-English line for each change, for example `"changes": ["Story 3 now covers phones.", "The export keeps the column order."]`. The page shows it at the top as "What changed in round N".
- The page marks each block that is new or changed since the round before with "New". Keep the `id` of a block that did not change, and keep its text the same, or it shows as new.
- A page that is open when you publish shows a bar: "Claude published round N." with a Reload button. The link stays the same for every round.

### 4. Read the comments and reply

The leader writes comments on the page. Read them all:

```bash
python3 "$RR" comments --review "$REVIEW"
```

It prints `{"comments": [...]}`. Each comment has an `id` (for example `c3`), the `block` it is about, an optional `quote` (the words the leader selected), the `author`, the `round`, the `text`, and its `replies`.

Reply to one comment. The reply shows under the comment on the page, with the name Claude, without a reload:

```bash
python3 "$RR" reply --review "$REVIEW" --comment c3 --text "Yes. The export keeps the column order."
```

- Answer the question in the comment. Do not change the document in a reply; a change to the document goes in the next round.
- Claude replies to comments but does not start them.
- Comments stay on their block in later rounds. Each one shows the round it was written in. If a later round drops a block, its comments move to a list at the end of the page.

### 5. Wait for the leader's submit

The leader clicks "Submit round to Claude" on the page when the round is ready. The server records the submit for that round and adds one line to the review's event log. Watch the log, so that the submit wakes you without a step in the terminal.

Run the wait command in the background (in Claude Code, with `run_in_background`):

```bash
python3 "$RR" wait --review "$REVIEW" --after 0
```

- It exits when the event log has a line after event `--after`, and prints each new line as JSON, for example `{"n": 1, "type": "submit", "round": 1, "at": "2026-12-20T10:00:00Z"}`.
- Keep the `n` of the last line you handled. Start the next wait with `--after <that n>`, so that a submit made between two waits is not lost.
- Without `--after`, it waits only for lines written after it starts.
- Start it again after each round you publish. Each round can be submitted once.

### 6. Answer a submit with the next round

When the wait command prints a line with `"type": "submit"`:

1. Read all comments with the `comments` command. The comments of the submitted round are the leader's input.
2. Answer each point in the next round: change the blocks the comments are about, and keep the same `id` for each block.
3. Write a `"changes"` line for each change, and publish the round with the `publish` command.
4. Tell the user that round N+1 is on the page. A page that is still open shows the reload bar.
5. Start the wait command again, with `--after` set to the `n` of the submit you handled.
