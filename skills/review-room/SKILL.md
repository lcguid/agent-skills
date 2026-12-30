---
name: review-room
description: Use when a grilling, spec or design-review session starts (offer a review page, and ask before you open one), or when the user asks to review Claude's work in a browser — publish a living document as a review page, round by round, that the leader and invited people comment on; at the end, write the spec issue, ADRs and glossary terms.
---

# Review Room

## Overview

A review page shows Claude's work — a living document such as a spec draft, explanations, questions and diagrams — in a browser, one page per topic, round by round. The page is served from the leader's own machine. Everything goes through the review server's HTTP interface: the page reads from it, and Claude writes to it with the commands below. Claude never edits the review data files directly.

This version publishes rounds of plain-English sections, paragraphs, list items, question cards and diagrams. Diagrams are hand-drawn SVG first; a graph with more than about 15 boxes can be Mermaid, and the leader can ask Claude to improve it. Each question card sits in the section it affects; the leader picks one of its options, and a "Next open question" button in the top bar visits each card that has no answer yet. The leader comments on any block, or on a quoted part of one, and Claude replies in the comment's thread. The leader can invite named people, each with a secret link; they read the page, comment and reply under their own name, vote for an option of a question card, and say "I'm done reviewing". The leader sees the votes as counts with names, and an activity panel: each comment, reply and vote, newest first, who is done, and who has the page open now. The leader can close comments for a round, and make a round blind, so that each invited person sees only their own comments. The leader can also keep comments closed, or keep the round blind, in the next round. Before a submit, Claude drafts the leader's final input: a summary of all comments, and a list of points the summary left out. The leader edits it, adds or dismisses each left-out point, and reads a preview of exactly what Claude receives. When the leader clicks "Submit round to Claude", the Claude session wakes, and Claude publishes the next round on the same page and link. After the submit, each comment shows "In the final input" or "Not included" to everyone. The leader can ask Claude about any block with its Ask button; the ask wakes the Claude session, and Claude's clarification shows under the block in a sepia "Claude explains" box. On a question card, the leader can click "Show me" and ask for a diagram, one mockup or three mockup options; the request wakes the Claude session, and Claude's diagram or mockups show on the card before its options, marked New. A mockup shows as a screenshot; a click on the screenshot opens it full size, and the "Open live" button runs it in a locked frame that cannot see the review page or the leader's link. The leader can also chat with Claude on the page, for example to ask what a question means. A chat message wakes the Claude session, and Claude answers in the chat. Claude can propose clearer wording; the page changes only when the leader clicks Apply. The left rail of every page shows the current step of the mattpocock-skills flow (Grill with docs → Spec issue → Tickets → Build → Review & merge) and the checklist for the next step. The leader clicks "Prepare the next step"; Claude makes the step ready, and the page shows the exact command to type, with Copy. A Workflow tab explains the flow, with a hand-drawn diagram that marks the current step. A Progress tab shows your status in full, then a live timeline of the tickets, then the list of the spec issue's tickets with their state (open, in progress, PR open, merged, closed). The server reads them from GitHub with `gh` every minute, without a Claude turn. When the leader finishes the review, Claude writes the result as one spec issue that links the page, writes ADRs for the decisions that are hard to undo and the new glossary terms, and the page shows the next command, `/to-tickets <spec issue>`.

The page is a review workspace:

- The browser tab shows the review's icon and "<topic> · <project>", for example "CSV export · agent-skills", so the leader tells review tabs apart. The top bar shows the topic, the project, the round and its state, and the workflow step. It also shows how many questions are decided, and the invited people with a done mark. The leader's main action is "Submit round to Claude". The buttons that change the round are under "Round options".
- The top bar also shows your status on every tab: "Waiting for you" in amber, with the reason and an optional link, or "Claude is working" with what you do. You set it with the `status` command (step 15). A click on "Waiting for you" or "Claude is working" opens the Progress tab.
- The tabs are Now, Review, Workflow and Progress. The Now tab opens first. It shows where the work is (the five stages, and the GitHub check's warning when there is one), "Your turn" (every to-do of the leader, each with its button), "Claude is doing" (your status) and the closed stages with their result and focus (step 17). The Progress tab shows your status in full, then the timeline, then the ticket list (step 13). Without a linked spec issue, it says that no spec issue is linked yet. The address keeps the tab, for example `#review`, so a reload opens the same tab.
- When you publish a round, an open page shows it at once, without a click. If the reader is writing (a text box has the focus, or holds text that is not sent), a bar says that round N is there, and the round comes when the text is sent or cleared. The scroll position and the open thread stay.
- The left rail has three filters: "Needs you", "New in round N" and "Everything". Under them is a list of the sections. A dot marks an open question (amber), something new (blue) and comments (grey). Under the list are the keys the reader can use.
- On a question card, the options have letters (A, B, C). The recommended option has a blue outline, and the card turns from amber to green when the leader picks. Each option shows the votes by name, its example, its ratings and its "Shortcomings". Each rating is a bar of 5 segments, coloured from red (1) to green (5), with the score and its anchor, for example "4 right, with a small gap". A click on a rating shows what its scale measures, what each score means, and your reason. The leader can add a note to the pick. The note box has a Save button and says "Not saved" until the leader presses it. With a pick, Save stores the note with the pick and the box says "Saved 14:05". Without a pick, Save posts the text as a comment on the card, so you read it with the comments. After the submit, your reply to the note shows under it on the card, in sepia, and the note and your reply become a thread.
- For the leader, each question card has "Show me" at the top right. It offers "A diagram", "One mockup" and "Three mockup options". On the card, before its options, a sepia box says "You asked for a diagram. Waiting for Claude" until you answer. The leader can dismiss a request that still waits. Your diagram or mockups then show in that place in a sepia box, marked New in the round you added them, so the leader sees them before a pick. Each mockup shows its screenshot as an image, with an "Open live" button under it; a click on the screenshot opens it full size in a dialog that Esc or a click outside closes; three options sit side by side on a wide screen and stack on a phone.
- The keys: J and K go to the next and the previous item, N goes to the next open question, C comments on the item, 1 to 9 pick an option of the card (an invited person votes), and Ctrl+Enter (Cmd+Enter on a Mac) opens the submit dialog. No key works while the reader types in a text box.
- "Submit round to Claude" opens a dialog. It shows exactly what you receive: the picks with their notes, and the final input. It warns about each question without a pick, and names each card whose note box holds text that is not saved. Its Submit button sends the round.
- In the centre, each section is a card. Each block has a marker at its right edge. The marker shows the number of comments. It is blue when a comment is new to the reader, and sepia when you have answered a thread on that block. A block without comments shows a "+" on hover or focus. Selected words show a "Comment on selection" button. For the leader, each block also shows "Ask" on hover or focus.
- Under a block that the leader asked about, a sepia "Claude explains" box shows the latest ask and your clarification, or "Waiting for Claude". Earlier asks on that block are only counted ("2 earlier"); the count opens the thread.
- The right rail holds the threads, in document order. The leader also has the tabs Activity and Chat with Claude. People write comments and replies in the rail, and they post at once.
- A thread looks like a chat. Each message is a bubble: the reader's own messages are on the right, other people's on the left, and yours in sepia. Each thread shows "Waiting for Claude" or "Answered". For example, the leader asks "Which browser?": the thread waits for you until you reply, and it waits again when someone writes after your reply.
- A block that is new in the round has a blue line at its left and a "New" mark.
- The page is dark by default. Each browser keeps the reader's choice of Dark, Light or System.
- On a narrow screen, both rails are drawers.

## When to Use

- A grilling, spec or design-review session starts, for example the user types `/grill-with-docs`, asks for a spec, or asks you to review a design. **Ask first:** "Do you want to follow this on a review page?" Open one only on "yes". On "no", go on in the terminal and do not ask again in this session.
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

Start one only after the user said "yes" to a review page (see When to Use). Grill as usual with `mattpocock-skills:grilling`; the page shows the questions and the living document instead of the terminal.

```bash
python3 "$RR" new --topic "CSV export" --project "$(basename "$(git rev-parse --show-toplevel 2>/dev/null || pwd)")"
```

It prints `{"review": "<folder>", "leader_token": "<token>", "claude_token": "<token>"}`. Keep the folder as `REVIEW`. The review keeps the project name for the page's tab title and top bar. The commands below find the tokens themselves; never give the Claude token to anyone. The review data lives there, under `~/.review-room/`, outside the repository.

### 2. Serve the page

One server serves every review of a project on one port. The Home is at `/`. Its Now tab opens first and covers every topic of the project: Your turn (every to-do of every review and tracked batch, with the topic in front), Topics in flight (one lane per review or batch, with its five stages), Claude is doing, and Closed topics. Its Reviews tab lists each review with a link into it, and its Progress tab shows the tickets of every lane on one timeline. Each review is under `/r/<review folder>/`, for example `/r/csv-export/`, and keeps its own secret links and its own data folder.

Run the server in the background, so the session stays free:

```bash
python3 "$RR" serve --review "$REVIEW" --port 8790
```

It prints three lines:

- `ready <url>` — the review's address, for example `http://127.0.0.1:8790/r/csv-export`.
- `leader <url>/?t=<token>` — the leader link of this review.
- `home <server>/?t=<token>` — the Home link of the project. The server makes it on its first start and keeps it in `project.json` in the project folder, readable only by the user.

Give the Home link to the user the first time, and the review's leader link for each new review. Both are secrets: anyone who has one acts as the leader. The Home link opens only the Home; each review link opens only its own review. An invited person's link never opens the Home. To reach the pages from another computer, the user opens one SSH tunnel to the port in `<url>`.

- If the project's server runs already, `serve` starts no second server. It prints the same three lines for this review and exits at once. So run `serve` for each new review; it never hurts.
- `serve --project <name>` starts the project's server without naming a review; its `leader` line is then the Home link.
- Every other command finds the project's server itself. If none runs, the command says so: run `serve` again.
- A review that the server finds in the project folder is served at once, also one that `new` made after the server started.

#### Reviews from before the Home (migration)

Reviews made before the Home keep their folders, their data and their tokens. Nothing moves. For example, the old leader link `http://127.0.0.1:8792/?t=<token>` works on the project's server as `<server>/?t=<token>`: the server sends it on to `/r/<review folder>/?t=<token>`.

- While the old server of a review still runs, it alone serves that review. The Home links to it, the project's server refuses the review with a message that names the old server, and your commands still go to the old server. So two servers never write the same review.
- To move a review to the project's server, the user stops its old server. Never stop it yourself without the user's yes. The project's server then serves the review within a few seconds, and your commands follow.

### 3. Invite people

When the leader wants other people to comment, make one secret link for each person. Ask the leader for the names first. For example, for Ana:

```bash
python3 "$RR" invite --review "$REVIEW" --name "Ana Lima"
```

It prints `{"id": "i1", "name": "Ana Lima", "role": "invited", "revoked": false, "invited_at": "...", "link": "<url>/?t=<token>"}`. Give the link to the leader, not to the person: the leader sends it. Each link is a secret. Anyone who has it acts under that name.

- The person's comments carry this name. Write it on one line, with at most 60 characters.
- Two people with a working link cannot have the same name. "Claude" and the leader's name are taken too.
- An invited person can read the page, comment on any block, reply to any comment, vote for one option of each question card, and mark "I'm done reviewing" for the round. They cannot pick an option, ask Claude about a block, use Show me or dismiss a Show me request, read the activity panel, read or edit the final input, submit the round, publish, close comments, make a round blind, choose the state of the next round, read the event log, use the chat, prepare the next workflow step, link the spec issue, reopen a closed stage or review, read or tick the leader's to-dos, or manage links. The server refuses those requests.

List every invited person, with the link and the state of each:

```bash
python3 "$RR" invites --review "$REVIEW"
```

Stop one link at once, by its `id`, when the leader asks:

```bash
python3 "$RR" revoke --review "$REVIEW" --id i1
```

- A revoked link can do nothing: the page and every request answer "This link is not valid."
- The person's comments stay on the page under their name. Each comment keeps the `by` id of its link, so the comments of an old and a new link with the same name stay apart.
- To let the same person in again, invite the name again. They get a new link; the old link stays revoked.

### 4. Publish a round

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

- A section holds a `title`, an optional `text`, and optional `blocks`: `paragraph`, `item`, `question` and `diagram` blocks. Items that follow each other show as one list. People comment on a section, a paragraph, an item, a question card or a diagram.
- Give every block a stable `id`, unique in the round. Keep the same `id` for the same block in later rounds: comments stay on the block with that `id`. For example, user story 3 is `us-3` in every round.
- Make each user story, decision or paragraph that people may discuss its own block. Text in a section's `text` can only get comments on the whole section.
- Write the text in plain English, in the spirit of ASD-STE100: short sentences, active voice, a concrete example for each abstract point.
- From round 2 on, add a `"changes"` list next to `"blocks"`: one short plain-English line for each change, for example `"changes": ["Story 3 now covers phones.", "The export keeps the column order."]`. The page shows it at the top as "What changed in round N".
- The page marks each block that is new or changed since the round before with "New". Keep the `id` of a block that did not change, and keep its text the same, or it shows as new.
- A page that is open when you publish shows a bar: "Claude published round N." with a Reload button. The link stays the same for every round.

#### Question cards

Put each open question in the section it affects, as a `question` block. Every field is required; the server refuses a card that misses one and names the field.

```json
{"id": "q-format", "type": "question",
 "context": "Store managers download the orders report from the Reports page. Today they copy its table by hand, and each person then opens it in a different tool. For example, Ana opens it in Excel, and Ben reads it with a Python script every Monday.",
 "title": "Which file format does the orders export use?",
 "changes": "The file that every store downloads, and the tools that can read it. A change later breaks the scripts that people wrote, such as Ben's.",
 "importance": "Decide carefully",
 "recommended": "csv",
 "options": [
   {"id": "csv", "label": "CSV", "example": "orders.csv opens in Excel and in a script.",
    "weakness": "It has no types: a date is only text.",
    "ratings": {"user_experience": {"score": 4, "why": "opens in Excel and in a script"},
                "correctness": {"score": 3, "why": "dates become plain text"},
                "risk": {"score": 4, "why": "easy to change later"},
                "cost": {"score": 5, "why": "a few lines of code"}}},
   {"id": "xlsx", "label": "Excel workbook", "example": "orders.xlsx keeps dates as dates.",
    "weakness": "A script needs an extra library to read it.",
    "ratings": {"user_experience": {"score": 4, "why": "dates stay dates"},
                "correctness": {"score": 5, "why": "keeps types and formats"},
                "risk": {"score": 3, "why": "scripts need a new library"},
                "cost": {"score": 2, "why": "a library to add and keep up to date"}}}
 ]}
```

The page shows a card in this order: Context, then the `title` as the heading, then "What your pick changes", then the options. Write the three texts so that the leader understands the card before they judge an option:

- `context` comes first. Say where the thing shows up, what happens today, and give one concrete example with real names or numbers. Do not assume a term: if the card is about "an item", say what an item is. For example: "Store managers download the orders report from the Reports page. Today they copy its table by hand. For example, Ana opens it in Excel."
- `title` is the question, as a plain heading that names the thing. A reader must know what is decided from the heading alone. Write "Which file format does the orders export use?", not "Which format?" or "Do we change this?".
- `changes` says what the leader's pick changes: what becomes different for whom, and what is hard to undo later. Do not repeat the context. For example: "The file that every store downloads, and the tools that can read it."
- Use `context` and `changes` for every new card. Cards of older rounds hold `problem`, `decide` and `why` instead, and the page still shows them. The server refuses a card that mixes the two shapes, for example `context` with `problem`.
- Give at least two `options`. Each has a unique `id`, a `label`, an `example`, its weakest point (`weakness`), and `ratings`.
- `ratings` has exactly `user_experience`, `correctness`, `risk` and `cost`. Each is `{"score": n, "why": "reason"}`: a whole number from 1 to 5, where 5 is best, and a reason. The page names the scales so that each name says what 5 means: "Easy to use", "Gets it right", "Safe to do" (5 is the least risk) and "Cheap to build" (5 is the lowest cost).
- Rate against the anchor words. `page/scales.js` (next to this file, under `page/`) is the one place that says what each scale measures and what each score means on it, for example "Gets it right": 1 often wrong, 2 misses important cases, 3 right with known gaps, 4 right, with a small gap, 5 no known gaps. Read it before you rate, and pick the score whose words fit.
- Give a reason for every rating. Write it in plain English, in fewer than about 8 words, for example "dates become plain text". The page shows it when the leader clicks the rating, and lists each rating of 3 or less, with its reason, under "Shortcomings". The server also takes a plain number without a reason, as older rounds had it.
- `recommended` is the `id` of the option you recommend. The page marks it "Recommended".
- `importance` is one of `Skim`, `Check`, `Decide carefully` or `Your call`. Use `Decide carefully` for a decision that is hard to undo.
- Keep the same question `id` in later rounds while the question is open. The leader's pick stays with that `id`.
- When a card is about layout, colour or flow, add a picture to it unasked, right after you publish the round: a diagram for a flow, and one mockup or three mockup options for a layout or a colour. Words are not enough for these choices. For example, for "Where does the threads rail sit?", add three mockups: the rail on the left, on the right, and in a drawer. Use `show-me --question` (step 9b).

#### Diagrams

Put a diagram in the section it explains, as a `diagram` block. Read `references/diagrams.md` (next to this file) before you draw one: it has the style rules, what the server allows, and a brief for a subagent.

```json
{"id": "d-submit", "type": "diagram", "title": "How a submit wakes Claude",
 "caption": "The server writes one line to events.log.",
 "svg": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 560 120\">...</svg>"}
```

- `title` is required; `caption` is optional. Give exactly one of `svg` or `mermaid`.
- Draw by hand as SVG first. Colour each box by its role with a class, for example `class="store"`; the page gives each role its colours in the light and the dark theme. The server refuses scripts, event handlers, links, styles and colour attributes, and names what it refused.
- Use `mermaid` only for a flowchart with more than about 15 boxes, for example `"mermaid": "flowchart LR\n  page[Page] --> server(Server):::service"`. The server draws it in the same style. Mermaid groups (`subgraph`) are not supported.
- For a large SVG, use a subagent with the brief in `references/diagrams.md`, so the markup stays out of this session.

### 5. Close comments, or make a round blind

The leader does this with the buttons under "Round options" in the page's top bar. When the leader asks you in the terminal, use the `round` command. It changes the latest round:

```bash
python3 "$RR" round --review "$REVIEW" --comments closed   # only the leader writes now
python3 "$RR" round --review "$REVIEW" --comments open     # everyone writes again
python3 "$RR" round --review "$REVIEW" --blind on          # independent opinions
python3 "$RR" round --review "$REVIEW" --blind off
```

It prints the state of the round, for example `{"round": 2, "comments": "closed", "blind": true, "submitted": false}`. Every page shows this state in its top bar.

One rule decides who can write comments, replies, picks, votes and done marks in the latest round. The server enforces it, and refuses every other request:

| Round state | Who writes |
|---|---|
| Open (the start of every round, unless the leader keeps it closed) | Everyone that the role allows: the leader, invited people, and Claude for replies |
| Closed | The leader only. Invited people and Claude can still read. Invited people cannot vote or mark done. |
| Submitted | Nobody, until you publish the next round |

- In a blind round, an invited person does not receive what other people wrote in that round: comments, or replies from other invited people. They still receive their own comments, the replies of the leader and Claude to them, and everything written in rounds that were not blind. The leader and you receive every comment.
- Votes follow the same blind rule. In a blind round, an invited person sees only their own vote and the votes from rounds that were not blind. The leader and you see every vote.
- A blind round stays blind for its comments after it ends. For example, Ana never receives Ben's comments from blind round 2, also in round 3. Only the leader can end blind during the round ("End blind" on the page, or `--blind off`); then everyone receives that round's comments.
- Each new round starts open and not blind, unless the leader keeps it closed or blind. See below.
- A submitted round cannot change its state.

**Keep comments closed, or keep the round blind, in the next round.** The leader can choose the state that the next round starts in. On the page, "Round options" shows "In the next round:" with two boxes: "Keep comments closed" and "Keep the round blind". The leader can tick them before or after the submit. When the leader asks you in the terminal, use the same command with `--next-comments` and `--next-blind`:

```bash
python3 "$RR" round --review "$REVIEW" --next-comments closed --next-blind on   # round 3 starts closed and blind
python3 "$RR" round --review "$REVIEW" --next-comments open --next-blind off    # round 3 starts open, as usual
```

It prints the state of the round and the choice, for example `{"round": 2, "comments": "closed", "blind": true, "submitted": true, "next_round": {"comments": "closed", "blind": true}}`.

- When you publish the next round, the server applies the choice. The publish command prints the state the new round starts in, for example `{"round": 3, "comments": "closed", "blind": true}`. Tell the leader when the new round starts closed or blind.
- The choice holds for one round. Without a new choice, the round after it starts open and not blind again.
- Only the leader sees the choice. Everyone sees the state of the new round in the top bar.

### 6. Read the comments and the answers, and reply

The leader and the invited people write comments on the page. Read them all:

```bash
python3 "$RR" comments --review "$REVIEW"
```

It prints `{"comments": [...]}`. Each comment has an `id` (for example `c3`), the `block` it is about, an optional `quote` (the words the person selected), the `author` and their `role` (`leader` or `invited`), `by` (the link that wrote it: `leader`, or an invite id such as `i2`), the `round`, the `text`, and its `replies`. After a submit with a final input, it also has a `status`: `included` or `not_included`. Each comment also has a `state`, which the server works out from the messages: `waiting` when the last message is not yours, and `answered` when the last message is your reply. The page shows it as "Waiting for Claude" or "Answered".

Reply to one comment. The reply shows in the comment's thread on the page, with the name Claude, without a reload:

```bash
python3 "$RR" reply --review "$REVIEW" --comment c3 --text "Yes. The export keeps the column order."
```

- Answer the question in the comment. Do not change the document in a reply; a change to the document goes in the next round.
- You cannot reply while comments are closed or after the leader submits. Answer those points in the next round.
- Claude replies to comments but does not start them.
- A comment with `"kind": "ask"` is the leader's ask. Answer it with the `clarify` command (step 9a), not with `reply`; the server refuses a reply to an ask.
- Comments stay on their block in later rounds. Each one shows the round it was written in. If a later round drops a block, its comments move to a list at the end of the Threads tab.

The leader picks an option on each question card. A new pick replaces the old one. Read the picks:

```bash
python3 "$RR" answers --review "$REVIEW"
```

It prints `{"answers": [...]}`: the picks for the question cards of the latest round. Each answer has the `question` id, the `option` id the leader picked, the `author` and the `round` of the pick, a `note` when the leader wrote one, for example `"note": "Ask finance first."`, and `at`, the time the pick was saved. Read the note as part of the pick. A card without an answer is still open. If a round removes the option that the leader picked, that card is open again.

**Reply to each note on a pick after the submit.** A note often holds a condition or a question, for example "B, but only for Toronto?". Never ignore it. List the notes of the submitted round:

```bash
python3 "$RR" notes --review "$REVIEW"
```

It prints `{"round": 3, "notes": [...]}`: the latest submitted round, and each note on a pick of that round. Each note has the `question` id, the `option` id, the `author`, the `note`, and `thread`: `null` until you reply, then the id of its thread (for example `c7`). Reply to each note once:

```bash
python3 "$RR" reply-note --review "$REVIEW" --question q-zone --text "That is a third option: Toronto time for head office only. I add it as option C in round 4."
```

- The note and your reply become a thread on the question card. The page shows your reply under the note, in sepia, and the thread in the rail.
- A reply to a note wakes nobody. Write it while you prepare the next round, so the leader reads it with that round.
- Only you reply to a note, and only once. The leader can reply back in its thread; answer that with the `reply` command, like any comment.
- The thread keeps the round of the note, so it is not part of the next round's final input or left-out check.

Invited people vote for one option on each question card. A vote is advice: the leader's pick decides. The leader does not vote and does not mark done; the leader picks. Each person has one vote per card; a new vote replaces the old one. Read the votes:

```bash
python3 "$RR" votes --review "$REVIEW"
```

It prints `{"votes": [...]}`. Each vote has the `question` id, the `option` id, the `author`, `by` (the invite id, for example `i2`), the `round` and the time `at`. Only votes for options of the latest round are in the list.

Read what happened on the page, and who is done:

```bash
python3 "$RR" activity --review "$REVIEW"
```

It prints `{"round": 2, "activity": [...], "people": [...]}`.

- `activity` lists each comment, reply and vote, newest first. Each line has the `type` (`comment`, `reply`, `vote`, `ask` or `clarification`), the `author`, the `block` it is about, the `round`, the time `at`, and the `text` (comments and replies) or the `option` (votes).
- `people` lists the leader and each invited person whose link works. `done` is true when the person marked "I'm done reviewing" for the latest round. `present` is true when their page is open now (it told the server so in the last 10 seconds).
- When the leader asks "Is everybody done?", read `people` and name the people who are not done yet.

### 7. Draft the final input

The final input is the one text that the leader sends to Claude with the submit. The leader usually closes comments first, then asks you to draft it. Read all comments with the `comments` command. Then write a draft file:

```json
{"summary": "Phones and tablets\n- Ana asks for phones (c1). Ben agrees (c4).\n\nColumns\n- Ben wants to keep the column order (c2).",
 "covers": ["c1", "c2", "c4"],
 "left_out": [{"text": "Ana: the file name should hold the date.", "comments": ["c3"]}]}
```

```bash
python3 "$RR" draft --review "$REVIEW" --file draft.json
```

- `summary` is the start of the leader's text. Group the points by topic, and give the name of each person, so the leader does not retype the comments. Write it in plain English, in the spirit of ASD-STE100.
- `covers` lists the ids of the comments that the summary includes.
- `left_out` lists the useful points that the summary does not include, each with the ids of its `comments`. For example, a good idea that only one person wrote.
- Name only comments of the latest round. The server refuses an unknown id.
- The server runs the left-out check: each comment of the round that neither `covers` nor a left-out point names becomes a left-out point too, with `"from": "check"`.
- Draft again only when the leader asks. A new draft replaces the one before. If the leader already edited the text or decided a point, the server refuses it; add `--replace` only when the leader wants their work replaced.
- Only you draft, and only the leader edits the text or decides a point. Nobody changes the final input after the submit.

Read the final input, as the leader sees it:

```bash
python3 "$RR" final --review "$REVIEW"
```

It prints `{"round": 2, "started": true, "summary": "...", "text": "...", "covers": [...], "left_out": [...], "open": 1, "preview": "...", "submitted": false}`. Each left-out point has an `id` (for example `l1`), its `text`, its `comments`, and its `state`: `open`, `added` or `dismissed`. `preview` is exactly the text you receive: the leader's text, then each added point under "Points added from the left-out list:".

"Submit round to Claude" first saves text in the leader's box that is not saved yet. Then it opens the submit dialog, which shows the picks and the preview; the round goes only when the leader clicks Submit in the dialog. The submit is refused while a left-out point is `open`. At the submit, the server runs the left-out check again: a comment written after the draft becomes a new open point, and the leader decides it before the submit goes through. After the submit, each comment of the round has a `status`: `included` (the summary covers it, or the leader added its point) or `not_included`.

If the leader submits without a final input, nothing is checked, and the comments get no status.

### 8. Wait for the leader

The leader clicks "Submit round to Claude" on the page when the round is ready. The server records the submit for that round and adds one line to the review's event log. An ask, a Show me request, a chat message from the leader, each Apply, each "Prepare the next step" and each Reopen add a line too. So does the server's GitHub check, when it finds a mismatch. Watch the log, so that the leader wakes you without a step in the terminal.

Run the wait command in the background (in Claude Code, with `run_in_background`):

```bash
python3 "$RR" wait --review "$REVIEW" --after 0
```

- It exits when the event log has a line after event `--after`, and prints each new line as JSON, for example `{"n": 1, "type": "submit", "round": 1, "input": "Phones first. ...", "at": "2026-12-20T10:00:00Z"}`. `input` is the leader's final input, exactly as the preview showed it. It is missing when the leader submitted without one.
- The `type` of a line tells you what to do. `submit`: answer the round (step 9). `ask`: clarify the leader's ask (step 9a). `show_me`: show a question card as a picture (step 9b). `chat`: answer the leader in the chat (step 10); a `chat` line with `improve` asks you to improve a diagram (step 11). `apply`: the leader applied a change that you proposed (step 10). `prepare`: the leader asks you to prepare the next workflow step (step 12). `reopen`: the leader reopened a closed stage or the closed review (step 16). `mismatch`: GitHub shows that the work is past the current stage (step 16). `todo_done`: the leader ticked a to-do that you added (step 17). `signoff`: the leader signed off a pull request (step 19).
- Keep the `n` of the last line you handled. Start the next wait with `--after <that n>`, so that a submit made between two waits is not lost.
- Without `--after`, it waits only for lines written after it starts.
- Start it again after each line you handle: after each round you publish, and after each chat answer. Each round can be submitted once.

### 9. Answer a submit with the next round

When the wait command prints a line with `"type": "submit"`:

1. Read the input. If the line has an `input`, that is the leader's final input: answer each of its points. Comments with `"status": "not_included"` are context only, because the leader chose to leave them out. If the line has no `input`, the comments of the submitted round are the input. In both cases, also read the comments with the `comments` command, the picks with the `answers` command, and the votes with the `votes` command. Give the leader's text, comments and picks the most weight: the leader decides, and the other people advise. For a card without a pick, report the votes; do not decide it from the votes.
   Reply to each note on a pick with the `notes` and `reply-note` commands (section 6 above).
2. Answer each point in the next round: change the blocks the comments are about, and keep the same `id` for each block. Write each answered question into the document as a decision, and remove its question card.
3. Write a `"changes"` line for each change, and publish the round with the `publish` command.
4. Tell the user that round N+1 is on the page. A page that is still open shows it at once; a reader who is writing sees a bar, and gets the round when the text is sent or cleared.
5. Start the wait command again, with `--after` set to the `n` of the submit you handled.

### 9a. Clarify an ask

The leader clicks "Ask" on a block and writes a question. When the wait command prints a line with `"type": "ask"`, for example `{"n": 3, "type": "ask", "round": 2, "ask": "c4", "block": "us-1", "quote": null, "text": "Do refunds count in the month they happen?", "at": "..."}`:

1. List the asks that still wait for you. Answer them all, oldest first:

   ```bash
   python3 "$RR" clarify --review "$REVIEW"
   ```

   It prints `{"asks": [...]}`: each ask is a comment with `"kind": "ask"` and `"state": "waiting"`.
2. Answer one ask. The clarification shows under the block, and in the ask's thread, without a reload:

   ```bash
   python3 "$RR" clarify --review "$REVIEW" --ask c4 --text "Yes. A refund counts in the month it is paid back. For example, a refund of 40 euros on 3 May shows as minus 40 euros in May."
   ```

3. Start the wait command again, with `--after` set to the `n` of the line you handled.

- A clarification explains the document; it does not change it. Give one concrete example. A change to the document goes in the next round.
- Asks and clarifications stay out of the final input and the left-out check. If a clarification should count, the leader quotes it in the final input.
- Only the leader asks. The leader cannot ask after the submit or after the finish. You can still clarify an ask after the submit, but not after the finish. Your clarification wakes nobody.
- If the leader replies in the thread of an ask, it waits for you again: clarify the same ask again.

### 9b. Show a question card as a picture

The leader clicks "Show me" on a question card and chooses a diagram, one mockup or three mockup options. When the wait command prints a line with `"type": "show_me"`, for example `{"n": 4, "type": "show_me", "round": 2, "request": "s1", "question": "q-zone", "choice": "diagram", "at": "..."}`:

1. List the Show me requests that still wait for you. Answer them all, oldest first:

   ```bash
   python3 "$RR" show-me --review "$REVIEW"
   ```

   It prints `{"requests": [...]}`. Each request has its `id`, the `question` card, the `choice` (`diagram`, `mockup` or `options`), the `author`, the `round`, and `"state": "waiting"`.
2. For a `diagram` request, draw one diagram that makes the choice of the card easy to see. For example, for "Which time zone ends the month?", draw one late order and the month it lands in under each option. Follow the style rules in `references/diagrams.md`. Write it to a JSON file: a `title`, an optional `caption`, and one of `svg` or `mermaid`, exactly as in a `diagram` block, but without `id` and `type`:

   ```json
   {"title": "One order, two clocks", "caption": "Toronto time moves a late Vancouver order into June.",
    "svg": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 560 170\">...</svg>"}
   ```

3. Add it to the card. It shows on the card before its options, marked New, without a reload:

   ```bash
   python3 "$RR" show-me --review "$REVIEW" --request s1 --file diagram.json
   ```

   It prints the picture, with its `id`, `question`, `request` and `round`.
4. Start the wait command again, with `--after` set to the `n` of the line you handled.

- The server checks the diagram as it checks a `diagram` block: the same SVG allowlist and the same Mermaid subset. It refuses anything else, and the command prints why.
- A `diagram` request takes one diagram. To add another diagram to the same card, or a diagram that nobody asked for, use `--question` instead of `--request`, for example `--question q-zone --file diagram.json`.
- For a `mockup` request, make exactly one mockup; for an `options` request, make exactly three, one for each real option of the card. Follow "Mockups" below.
- The leader can dismiss a request that still waits. A dismissed request leaves your list, and the server refuses an answer to it.
- A diagram stays on its card in later rounds; it is marked New only in the round you added it. Everyone on the page sees it, also invited people.
- Only the leader asks Show me. The leader cannot ask after the submit or after the finish. You can still add a picture after the submit, but not after the finish. Your picture wakes nobody.

#### Mockups

A mockup is one self-contained HTML file that shows a layout, a colour or a flow, with an optional PNG screenshot of it.

1. Write each mockup as one HTML file. Put all CSS and JavaScript inline, and put images in as `data:` URLs. The server serves the file in a locked frame: scripts run, but the mockup has no network, no forms, no popups and no top navigation, and it cannot read the review page. So a `<link>`, a CDN script, a `fetch` or a `<form>` does not work there. Use the real words of the document, not "Lorem ipsum". Keep each file under 500000 bytes.
2. If you have a browser tool, take a screenshot of each file as a PNG, for example at 1280x800. Keep each PNG under 2000000 bytes. Without a browser tool, leave the screenshot out: the page then shows "Open live" only.
3. Write a JSON file next to the mockups. Paths are relative to the JSON file:

   ```json
   {"mockups": [
     {"title": "Rail on the left", "caption": "Threads sit left of the document.", "html": "rail-left.html", "screenshot": "rail-left.png"},
     {"title": "Rail on the right", "caption": "Threads sit right of the document.", "html": "rail-right.html", "screenshot": "rail-right.png"},
     {"title": "Rail in a drawer", "caption": "Threads open over the document.", "html": "rail-drawer.html"}
   ]}
   ```

   Each mockup needs a one-line `title` and its `html`; `caption` and `screenshot` are optional.
4. Add them to the card, as the answer to a request or unasked:

   ```bash
   python3 "$RR" show-me --review "$REVIEW" --request s2 --file mockups.json
   python3 "$RR" show-me --review "$REVIEW" --question q-rail --file mockups.json
   ```

   It prints the picture, with `"kind": "mockups"` and, for each mockup, its `live` route and its `screenshot` route.

- A card takes one to three mockups at a time when nobody asked.
- The server refuses a screenshot that is not a PNG, and a file over its size limit, and the command prints why.
- Never put a secret, a link with `?t=`, or review data in a mockup. Everyone on the page can open it.

### 10. Answer a chat message, and propose a change

Only the leader chats with you, in the "Chat with Claude" tab of the page. When the wait command prints a line with `"type": "chat"`, for example `{"n": 4, "type": "chat", "round": 2, "message": "m3", "text": "What does story 3 mean?", "at": "..."}`:

1. Read the whole chat, if you need the messages before it:

   ```bash
   python3 "$RR" chat --review "$REVIEW"
   ```

   It prints `{"messages": [...]}`. Each message has an `id` (for example `m3`), the `author`, the `role` (`leader` or `claude`), the `round`, the `text` and the time `at`.

2. Answer in the chat. The answer shows on the page without a reload:

   ```bash
   python3 "$RR" say --review "$REVIEW" --text "Story 3 means that the export also works on a phone."
   ```

   Your answer does not wake you again.

3. Start the wait command again, with `--after` set to the `n` of the line you handled.

The chat explains; it does not decide. Do not change an answer, a decision, a question card's options or its recommendation in the chat. Those change only in the next round.

You may propose a change to the presentation, when wording, an explanation or a title would be clearer. Write the change as a file:

```json
{"blocks": [
  {"id": "us-3", "text": "As the leader, I want the export to work on a phone, so that I can check it away from my desk."},
  {"id": "q-format", "context": "Store managers download the orders report. Today each person opens it in a different tool. For example, Ana uses Excel and Ben uses a script."}
]}
```

```bash
python3 "$RR" say --review "$REVIEW" --text "I can make story 3 clearer. Click Apply to use it." --propose change.json
```

- Name each block of the latest round by its `id`, once. Give only the new text of the fields that change.
- A proposal can change only these fields: of a section, `title` and `text`; of a paragraph or an item, `text`; of a question card, `title`, `context` and `changes` (or, on a card of an older round, `title`, `problem`, `decide` and `why`; a proposal cannot mix the two shapes); of a diagram, `title`, `caption`, and its drawing, `svg` or `mermaid`. The server refuses other fields, for example `options`, `recommended` or `importance`.
- A new drawing passes the same checks as a published one. Give one of `svg` or `mermaid`; it replaces the drawing of either kind. The page shows the drawing now and the drawing after Apply.
- The page shows the text now and the text after Apply, with an Apply button. Nothing changes until the leader clicks Apply.
- Apply changes the latest round in place, on the same link. The page marks each changed block "Updated". Comments, picks and votes stay. Another open page shows the reload bar.
- A proposal is applied once. A proposal for an older round, or for a submitted round, cannot be applied.

When the wait command prints a line with `"type": "apply"`, for example `{"n": 5, "type": "apply", "round": 2, "message": "m4", "blocks": ["us-3"], "at": "..."}`, the leader applied your proposal `m4`. Put the same new text in your round file now, so the next round keeps it. A block that keeps the applied text does not show as "New" in the next round. Then start the wait command again.

### 11. Improve a diagram

The leader clicks "Improve this diagram" under a Mermaid diagram. It sends a chat message that names the diagram, and the wait command prints a `chat` line with `improve`, for example `{"n": 6, "type": "chat", "round": 2, "message": "m5", "text": "Please redraw the diagram \"The flow\" (d-flow) as a clearer, hand-drawn SVG.", "improve": "d-flow", "at": "..."}`.

1. Read the diagram's `mermaid` source in your round file.
2. Redraw it as a hand-drawn SVG, with the style rules in `references/diagrams.md`. For a large diagram, give the subagent brief in that file to a subagent.
3. Propose the new drawing in the chat. The leader sees it next to the old one, and clicks Apply:

   ```json
   {"blocks": [{"id": "d-flow", "svg": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 640 360\">...</svg>"}]}
   ```

   ```bash
   python3 "$RR" say --review "$REVIEW" --text "Here is a clearer drawing of the flow. Click Apply to use it." --propose change.json
   ```

4. Start the wait command again. When the `apply` line comes, put the `svg` in your round file in place of the `mermaid`.

### 12. Guide the workflow

The workflow step in the left rail shows where the work is in the mattpocock-skills flow. The steps, in order:

| Step | `id` | Stage (step 16) | The leader types |
|---|---|---|---|
| Grill with docs | `grill` | `grill` | `/grill-with-docs` |
| Spec issue | `spec` | `spec` | `/to-spec` |
| Tickets | `tickets` | `tickets` | `/to-tickets <spec issue>` |
| Build | `build` | `build` | `/work-on <ticket>` |
| Review & merge | `review` | `merge` | `/push` |

These commands are user-only. **Never run them yourself.** The page shows each one with a Copy button, and the leader types it. The page never runs a command either.

On a review page, the step Spec issue does not need `/to-spec`: when the leader finishes the review, you write the spec issue yourself (step 14), and the page then shows `/to-tickets <spec issue>`. So, when you prepare Spec issue, do not say it is ready with `/to-spec`; ask the leader whether to finish the review.

A new review starts at `grill`. Set the current step, and the checklist of what the next step needs, with a file:

```json
{"step": "grill",
 "checklist": [{"text": "Every question card has an answer.", "done": false},
               {"text": "Each decision is written in the document.", "done": true}]}
```

```bash
python3 "$RR" workflow --review "$REVIEW" --file workflow.json
```

- Set it again each time the state changes, for example after a round answers a question. Write each line in plain English, on one line.
- A new `step` ends the working state and removes the command of the step before. The same `step` with a new checklist keeps them.
- The step is the current stage (step 16). The server refuses a step whose stage is closed; reopen the stage first.
- Without options, the command prints the workflow as JSON.

When the leader clicks "Prepare the next step", the page shows "Claude is preparing the next step" and the wait command prints a line such as `{"n": 7, "type": "prepare", "step": "grill", "next": "spec", "at": "..."}`. Then:

1. Do what the checklist names, so the next step starts with everything in place. For example, before `spec`: make sure each question has an answer, and publish a round that writes each decision into the document. Ask the leader in the chat if a point is not clear.
2. Tick each line that is done, with the `workflow --file` command.
3. Say that the next step is ready, with the exact command the leader types, and one line about what you prepared:

   ```bash
   python3 "$RR" workflow --review "$REVIEW" --ready "/to-spec" --note "Every decision is in the document."
   ```

   The working state ends, and the page shows the command with Copy. Give the exact command, for example `/to-tickets 42` with the number of the spec issue.

4. Start the wait command again, with `--after` set to the `n` of the line you handled.

The page shows the working state until you say the step is ready, or set a new step. A question in the chat does not end it. If no answer comes, the leader clicks "Stop waiting" and can ask again; you then get a new `prepare` line.

When the leader starts the next step, set the new step with the `workflow --file` command.

### 13. Link the spec issue, so the Progress tab lists its tickets

When the spec issue exists (after `/to-spec`), link it to the review. Give the repository as `owner/name` and the number of the spec issue:

```bash
python3 "$RR" tickets --review "$REVIEW" --repo lcguid/agent-skills --spec 42
```

- The server then reads the spec issue's sub-issues with `gh` at once, and again every minute. You do nothing more: the list stays current without a Claude turn.
- Each ticket shows its state: `open`, `in_progress` (the issue has the label `in-progress`), `pr_open` (a pull request that closes it is open), `merged` (that pull request is merged) or `closed` (closed without a merged pull request). Each ticket links to its issue.
- If a read fails (for example, `gh` is not signed in), the page keeps the last list, says when it was updated, and shows the error. Fix the cause; the next read clears the error.
- Without `--repo` and `--spec`, the command prints the tickets as JSON. Link a new spec issue the same way; its list starts empty.
- `gh` must be installed and signed in on the leader's machine. Find the repository with `gh repo view --json nameWithOwner -q .nameWithOwner`.
- Each ticket also shows, in the reader's local time: **Started** (when it last got the `in-progress` label), **Estimate** (when you expect it done) and **Done** (when its pull request merged, or the issue closed). The server reads Started and Done from GitHub; you set the Estimate. A ticket that is past its estimate and not done shows "late" in amber.
- A ticket whose pull request is open, not a draft, not approved and without requested changes shows "Waits for your sign-off: PR #61", with a link and Sign off (step 19). The page reads that from GitHub too.
- Above the list, the Progress tab draws a **timeline** of the same tickets and redraws it on every refresh: one bar per ticket, from Started to Done (green), to the Estimate while it is built or its PR is open (blue), or to now when it is past its Estimate (red). A ticket not started shows "waiting to start". Each row shows a short label: the part of the title after a "review-room …:" start (for example, "chat-bubble threads with Waiting/Answered"), or the whole title when it has no such start. Write ticket titles so that this part stands alone. The scale is in hours of the reader's clock, and a thick line marks now. Do not publish a round to show build progress: that adds rounds and can replace a round with open question cards. Keep the estimates right instead; the timeline follows them.

**Set an estimate when a ticket starts.** When you claim a ticket (or see that another session claimed one), set when you expect it done. Base it on recent tickets: look at the Started and Done times of the tickets that are done, in the JSON of the `tickets` command, and take a similar duration for a ticket of similar size. For example, if the last three tickets took 50 to 70 minutes, give a similar ticket 1h:

```bash
python3 "$RR" estimate --review "$REVIEW" --ticket 54 --in 1h
python3 "$RR" estimate --review "$REVIEW" --ticket 54 --at 2026-12-27T15:30:00Z
python3 "$RR" estimate --review "$REVIEW" --ticket 54 --clear
```

- `--in` takes a duration from now: `90m`, `2h` or `1d4h`. `--at` takes a time with its zone. `--clear` removes the estimate.
- Change the estimate when you learn that the ticket takes longer, so "late" means a real surprise. The command prints the tickets as JSON.

### 14. Finish the review

Finish only when the leader asks, for example "finish the review" in the terminal or in the chat. When "Prepare the next step" asks for Spec issue, make the document complete, then ask the leader in the chat: "Shall I finish the review and write the spec issue?" Finish only on "yes". The finish writes to GitHub and ends the review: after it, nobody comments, votes, picks or submits, and you cannot publish a new round. The chat and the workflow stay open: you can still answer the leader, and set the later steps (Tickets, Build) with the `workflow` command. So first check that the document is complete: each question card has an answer, and each decision is written into the document. If not, tell the leader what is open and stop.

1. **Write the ADRs and the glossary terms** in the project, with `mattpocock-skills:domain-modeling`. Write an ADR (`docs/adr/NNNN-slug.md`) only for a decision that is hard to undo, surprising without context, and the result of a real trade-off; name the options that were rejected, and why. Add each term that the review settled to `GLOSSARY.md`, for example **Export** or **Report owner**. Do not commit them; they go into a PR like any other change.
2. **Write the spec** as a Markdown file in the `/to-spec` layout: Problem Statement, Solution, User Stories, Implementation Decisions, Testing Decisions, Out of Scope, Further Notes. Take it from the latest round of the living document. Name the ADRs and the glossary terms you wrote under Further Notes.
3. **Create the spec issue and finish the review:**

   ```bash
   python3 "$RR" finish --review "$REVIEW" --repo "$(gh repo view --json nameWithOwner -q .nameWithOwner)" \
     --title "CSV export" --body-file spec.md
   ```

   - The command adds one line at the end of the body that links the review page, without any secret link. Then it runs `gh issue create`, records the issue on the page, and links it to the Progress tab, so the tab lists its tickets.
   - It checks before it calls GitHub: a review without a round, a review that is already finished, a bad repository, a title that is not one line, or an empty body creates no issue.
   - It prints the workflow as JSON. `finished` holds the `repo`, the `spec` number, the `title` and the `url` of the issue.
   - If the server refuses the finish after `gh` made the issue, the command prints the link of the issue. Do not run `finish` again; tell the leader.
   - If `gh` fails, the command says why and finishes nothing. If `gh` timed out, look on GitHub before you try again, so you do not make the issue twice.
4. **Tell the leader** the link of the spec issue, the ADRs and the glossary terms you wrote, and the next command: `/to-tickets <spec issue>`. Every page shows "This review is finished", with the link of the issue, and the leader's page shows the command with Copy.

### 15. Show the leader when you wait for them

The top bar of every page shows your status, so the leader always sees whether you wait for them, and for what. Open question cards already show as open; the status says what the page cannot know.

- **Whenever you stop for the leader, set Waiting for you.** Give a short reason, and a link when the leader acts on another page:

  ```bash
  python3 "$RR" status --review "$REVIEW" --waiting "Sign off PR #61" --link https://github.com/lcguid/agent-skills/pull/61
  python3 "$RR" status --review "$REVIEW" --waiting "Type /to-tickets 51"
  python3 "$RR" status --review "$REVIEW" --waiting "Pick on 3 cards"
  ```

- **While you work, set Working** with what you do, for example `--working "Building #54 and #55"`.
- **When the leader answers, clear it** (`--clear`), or set Working at once if you go on working.
- **Add a to-do too** (step 17), so the leader's "Your turn" lists it; the status holds one line, and the to-dos hold every request.
- The reason is one line of at most 300 characters. A link must start with `https://` and goes only with `--waiting`; it opens in a new tab.
- The leader reads "Waiting for you" in amber. An invited person reads "Claude waits for the leader". While you wait, the title of the leader's browser tab starts with "● Waiting", so the leader sees it in a background tab too. Without options, the command prints the status as JSON (`null` when there is none).
- The status works after the review is finished too, for example while you build its tickets.

### 16. Close each stage when its result exists

The work has five stages: `grill`, `spec`, `tickets`, `build` and `merge`. Each one is `open`, `current` or `closed`. The current stage is the workflow step. The left rail and the Workflow tab tick each closed stage and link its result, so the leader sees what each stage produced.

**Close a stage as soon as its result exists.** Do not leave it open by mistake. For example:

- `grill`: the leader settled the design. Result: the spec issue, or the review page's decision round.
- `spec`: the spec issue exists. Result: `lcguid/agent-skills#86`.
- `tickets`: the tickets exist. Result: the spec issue that lists them.
- `build`: every ticket has a pull request. Result: the last pull request, or the spec issue.
- `merge`: every pull request is merged. Result: the last merged pull request.

```bash
python3 "$RR" stage --review "$REVIEW" --close spec --result lcguid/agent-skills#86 --focus "Stages, to-dos and the Home."
python3 "$RR" stage --review "$REVIEW" --reopen spec
python3 "$RR" stage --review "$REVIEW"
```

- `--result` is one `https://` link, or an issue as `owner/name#number`; the server makes the link of an issue. `--focus` is one line of at most 300 characters: what the stage was about.
- Close a closed stage again to correct its result or focus.
- When the current stage closes, the next open stage becomes current, and the workflow step moves with it, as with a new `step` in the `workflow` command: the checklist starts empty, and the ready command ends. Say again with `workflow --ready` what the leader types next.
- Your own reopen wakes nobody. Without options, the command prints the stages as JSON.

**The review closes when its last open stage closes**, with that stage's result and focus. You can also close it yourself, for example when the review's topic ends early:

```bash
python3 "$RR" stage --review "$REVIEW" --close-review --result https://github.com/lcguid/agent-skills/pull/95 --focus "Merged."
python3 "$RR" stage --review "$REVIEW" --reopen-review
```

A closed review shows a Closed banner on the Review tab, with the result link and the focus. Nobody comments, replies, picks, votes, asks or submits, and you cannot publish a round. Everybody still reads everything. The chat and the workflow stay open.

**The leader can reopen** a closed stage (Reopen on the Workflow tab) or the closed review (Reopen on the banner). That opens the review again, and the wait command prints a line such as `{"n": 9, "type": "reopen", "stage": "spec", "at": "..."}`. `stage` is `null` when the leader reopened a review that you closed yourself. When the close of a stage closed the review, the banner's Reopen reopens that stage too. A reopen of any stage opens a closed review again, also one that you closed yourself. Ask the leader in the chat what to change, then do the work of the stage again and close it with the new result.

The data, for code that reads it (`GET /api/workflow`; `GET /api/state` has `closed` too):

```json
{"stages": [{"id": "grill", "name": "Grill with docs", "state": "closed",
             "result": "lcguid/agent-skills#86", "url": "https://github.com/lcguid/agent-skills/issues/86",
             "focus": "Stages, to-dos and the Home.", "at": "2026-12-28T10:00:00Z"},
            {"id": "spec", "name": "Spec issue", "state": "current",
             "result": null, "url": null, "focus": null, "at": null}],
 "closed": null}
```

`stages` always lists the five stages in order. `closed` is `null` while the review is open; when it is closed, it holds `result`, `url`, `focus`, `at` and `stage` (the stage whose close closed the review, or `null`).

**The server checks each stage against GitHub.** On each read of the spec issue's tickets (step 13, every minute), the server compares the current stage with what GitHub shows, in code. It runs no other `gh` call and needs no turn from you. GitHub shows that the work is past a stage when:

- a ticket has a merged pull request: the stage is at least `build`;
- every ticket is merged or closed: the stage is at least `merge`;
- the spec issue is closed: every stage is closed.

When the current stage is behind (for example, every ticket is merged while the stage is still Build), that is a **mismatch**. The rail and the Workflow tab show a warning in amber, and the wait command prints one line, for example `{"n": 12, "type": "mismatch", "stage": "build", "name": "Build", "fact": "all_done", "text": "All 4 tickets of lcguid/agent-skills#86 are done, but the stage is still Build.", "url": "https://github.com/lcguid/agent-skills/issues/86", "at": "..."}`. The server writes that line once; it writes no new line while the same fact stays ahead of the current stage. For example, when the spec issue is closed, you get one line, not one for each open stage that you then close. When a mismatch clears and comes back later, you get a new line. When the wait command prints a `mismatch` line:

1. Look at GitHub. If the stage is really over, close it with its result, as above. The warning clears at once.
2. If GitHub is wrong (for example, a ticket was closed by mistake), fix GitHub, or tell the leader in the chat. The warning clears at the next read.

A stage ahead of GitHub is no mismatch: you may know more than GitHub. A closed review, or a review with no linked spec issue, is never checked. `fact` is `pr_merged`, `all_done` or `spec_closed`.

The warning, for code that reads it (`GET /api/workflow`, and the `stage` command's JSON), is `null`, or:

```json
{"warning": {"stage": "build", "name": "Build", "fact": "all_done",
             "text": "All 4 tickets of lcguid/agent-skills#86 are done, but the stage is still Build.",
             "url": "https://github.com/lcguid/agent-skills/issues/86", "since": "2026-12-28T10:00:00Z"}}
```

`since` is when the server wrote the event. The page draws the warning with one function, `stageWarning(warning)` in `page.js`; any other place that shows the warning (for example the Now tab) uses it too.
The Workflow tab's diagram colours each closed stage green, wherever it is in the flow. A stage that the work passed but that you did not close stays grey, so a forgotten close shows.

### 17. Keep the leader's to-dos true

The Now tab's "Your turn" lists every to-do of the leader. The server finds three kinds by itself, and each one leaves when its fact changes. Do not add these again:

- Open question cards in the latest round: "Pick on 2 question cards in Review", with Go. It leaves when every card has a pick, and it does not show while the leader cannot pick (a submitted round, a finished or a closed review).
- A ready command: "Type /to-spec in the terminal", with Copy. It leaves when the step moves.
- A sign-off request (step 19): a ticket's pull request that waits for the leader (step 13), "Sign off PR #61: <title>", with Open PR and Sign off. It leaves when the leader signs off its head commit, or when GitHub says the pull request no longer waits. It comes back when a new commit arrives.

**Add a to-do for everything else that you need from the leader**, at the same time as you set "Waiting for you" (step 15). For example:

```bash
python3 "$RR" todo --review "$REVIEW" --add "Answer in the terminal: is the export daily?"
python3 "$RR" todo --review "$REVIEW" --add "Approve PR #77: the note box gets Save" --kind approve --link https://github.com/lcguid/agent-skills/pull/77
python3 "$RR" todo --review "$REVIEW" --add "Type /to-tickets 81 in the terminal" --kind command --command "/to-tickets 81"
python3 "$RR" todo --review "$REVIEW" --clear t3
python3 "$RR" todo --review "$REVIEW"
```

- `--kind` is `answer` (the default; Answer opens the `--link`, or the chat with Claude), `approve` (Open PR; it needs `--link`) or `command` (Copy; it needs `--command`). The text is one line of at most 300 characters. A link must start with `https://`.
- Each added to-do has an id, for example `t3`. **Clear it as soon as it is done**, for example when the leader answered in the terminal. A found to-do cannot be cleared.
- The leader ticks an added to-do with Done. That ends it, and the wait command prints a line such as `{"n": 12, "type": "todo_done", "todo": "t3", "kind": "answer", "text": "...", "at": "..."}`. Act on it at once.
- Without options, the command prints `{"todos": [...]}`: the found to-dos first, then the added ones. Each has `id`, `found` (true or false), `kind` (`question`, `command`, `signoff`, `approve` or `answer`), `text`, and `link`, `command`, `questions` (the open card ids) or `request` (a sign-off request, step 19) when it has one. Only the leader and you read the to-dos; an invited person sees the Now tab without "Your turn".
- To-dos work on a closed or finished review too, for example while you build its tickets.
- The Home's Now tab shows the to-dos of every review and tracked batch, with the topic in front. The leader can tick an added to-do there too; the tick goes to its review and wakes you the same way.

### 18. Track a batch of work that has no review

Some work has no document to review, for example a list of fixes in one GitHub issue with sub-issues. Add it to the Home as a **tracked batch**, so the leader sees it as a lane next to the reviews:

```bash
python3 "$RR" batch --project agent-skills --topic "Mockup fixes" --repo lcguid/agent-skills --issue 81
```

- It prints `{"review": <folder>, "leader_token": ..., "claude_token": ..., "issue": <link>}`. Keep the folder: use it as `--review` for the batch's other commands. The project's server shows the batch on the Home at its next refresh; it needs no `serve`.
- The sub-issues of the issue are the batch's tickets. The server reads them from GitHub every minute, like a spec issue's tickets (step 13), and the Home's Progress tab shows them on the timeline. A pull request that waits for the leader becomes a sign-off request by itself (step 19).
- Keep its stages, to-dos and status true with the same commands as for a review: `stage` (step 16), `todo` (step 17) and `status` (step 15). For example, close `grill`, `spec` and `tickets` with the issue as their result when the fixes are already listed, and the Build stage counts the tickets that are done.
- A batch has no document: `publish` refuses it. When the work is over, close it with `stage --close-review`; it then shows under Closed topics.

### 19. Merge only what the leader signed off

A **sign-off** is the leader's word, given on the page with the leader link, that you may merge one pull request at exactly one commit. It is the merge approval (ADR-0010). A GitHub comment that says "Signed off" or "Approved" is not: you act with the leader's login, so GitHub cannot tell who wrote it. **Never sign off, and never write an approval comment yourself.** The server refuses your link.

The leader signs off on the Now tab (of the review or of the Home) or on the ticket's Progress row. The dialog shows the pull request, its head commit and each check. Sign off works only while every check of that commit is green. Then:

- The wait command prints a line such as `{"n": 14, "type": "signoff", "signoff": "so1", "repo": "lcguid/agent-skills", "pr": 61, "commit": "<40 hex digits>", "kind": "now", "url": "https://github.com/lcguid/agent-skills/pull/61", "at": "..."}`.
- The server writes a GitHub comment for the record: "Signed off in the review room by <leader> for commit <sha>". Do not write one too.
- Read the sign-offs, and merge exactly the signed commit, for example `gh pr merge 61 --squash --match-head-commit <commit>`. If GitHub refuses because the branch moved, do not merge: the next refresh voids the sign-off, and the request comes back.

```bash
python3 "$RR" signoffs --review "$REVIEW"
```

It prints `{"requests": [...], "signoffs": [...]}` (only the leader and you read it):

```json
{"requests": [{"repo": "lcguid/agent-skills", "pr": 62, "url": "https://github.com/lcguid/agent-skills/pull/62",
               "title": "feat(review-room): ...", "commit": "<40 hex digits>",
               "checks": [{"name": "Test Suite", "state": "running"}], "checks_state": "running",
               "ticket": 12, "ticket_title": "..."}],
 "signoffs": [{"id": "so1", "repo": "lcguid/agent-skills", "pr": 61, "url": "https://github.com/lcguid/agent-skills/pull/61",
               "title": "fix(review-room): ...", "commit": "<40 hex digits>", "kind": "now", "by": "Leader",
               "at": "2026-12-30T10:00:00Z", "state": "valid", "ended": null,
               "comment": "posted", "comment_error": null}]}
```

- A **request** is a ticket's pull request that waits for the leader, with no valid sign-off for its head commit. `checks_state` is `green` (every check passed), `running`, `red` (a check failed) or `none` (no check reported yet). `commit` is `null` when GitHub did not send it; then nobody can sign off.
- A **sign-off** has a `state`: `valid` (you may merge exactly `commit`), `voided` (a new head commit, a head commit that the refresh could not read, or the pull request closed without a merge) or `merged`. `ended` is when it stopped being valid. `kind` is `now`. `comment` is `pending`, `posted` or `failed` (with `comment_error`); a failed comment does not change the sign-off.
- The ticket refresh (step 13) reads each pull request's head commit and checks in its one query, every minute, and voids or ends each sign-off. A ticket's `needs_approval` holds the same fields (`number`, `repo`, `url`, `title`, `commit`, `checks`, `checks_state`) and `signed_off` (`{"id", "by", "at", "commit"}` of the valid sign-off, or `null`).
- Later kinds of sign-off add to the same list, with a new `kind`. Keep this shape when you read it.

## Credits

Some ideas of this skill come from [jasonku09/grill-with-ui](https://github.com/jasonku09/grill-with-ui) (MIT licence): question cards with options, importance levels, ratings of each option, and resuming a review where it stopped. This skill reuses the ideas, not the code.

The design of the page follows two sets of rules, as ideas, not code: [leonxlnx/taste-skill](https://github.com/leonxlnx/taste-skill) (MIT licence) for its taste rules (no eyebrow or uppercase labels, few badges, controls next to their results, one main action), and [GoogleChrome/modern-web-guidance](https://github.com/GoogleChrome/modern-web-guidance) (Apache License 2.0) for its platform rules (text scale, rem sizes, `light-dark()`, `@layer`, `:has()`, `<dialog>` and popovers).

The page reads in [Atkinson Hyperlegible Next](https://github.com/googlefonts/atkinson-hyperlegible-next) (copyright The Atkinson Hyperlegible Next Project Authors), bundled in `page/fonts/` under the SIL Open Font License 1.1 (`page/fonts/OFL.txt`).
