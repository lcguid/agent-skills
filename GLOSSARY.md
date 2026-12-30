# agent-skills

House engineering skills for Claude Code: the engineering constitution, stack skills, repo automation, and the review room, where a team reviews Claude's work on a web page.

## Language

### Skills

**Rule skill**:
A skill that states standing rules, such as the constitution and its discipline skills. It has no procedure to run.
_Avoid_: Policy skill, guideline

**Procedural skill**:
A skill that walks through one ordered task, such as `ship-it` or `review-room`.
_Avoid_: Workflow skill, command skill

**Method skill**:
A skill from the mattpocock-skills plugin for one step of the work, such as grilling, specs, tickets or TDD. This repository names method skills; it never copies them.
_Avoid_: Process skill

### The review room

**Review**:
One topic that Claude's work is reviewed on, with one page and one link for all its rounds.
_Avoid_: Session, room, page (the page shows a review; it is not the review)

**Project**:
The work that a set of reviews belongs to, usually one repository. Its reviews share one folder under `~/.review-room/`, one review server and one Home.
_Avoid_: Workspace, repo (a project may span more than one)

**Home**:
The page of a project at `/` on its one review server. Its tabs are Now (it opens first: Your turn for every topic, the topics in flight as lanes, what Claude is doing, and the closed topics), Reviews (every review, with a link into each) and Progress (the tickets of every lane on one timeline). Only the project's own leader link opens it; a review's links, and an invited person's link, never do.
_Avoid_: Dashboard, index, lobby

**Round**:
One version of the living document that Claude publishes, which the leader submits back to Claude once. When Claude grills on a review page, one grilling round is one round.
_Avoid_: Iteration, revision, version

**Living document**:
The document that a review grows round by round, for a design usually a spec draft in the `/to-spec` layout.
_Avoid_: PRD, draft, report

**Block**:
One part of a round that people can comment on: a section, a paragraph, an item, a question card or a diagram. It keeps the same id in every round.
_Avoid_: Node, element, card (a question card is one kind of block)

**Question card**:
A block that asks the leader one open question, with options, ratings, a recommendation and an importance level.
_Avoid_: Decision card, poll, prompt

**Context** (of a question card):
The first part of a question card: where the thing shows up, what happens today, and one concrete example. The question follows as the heading, then "What your pick changes". Cards of older rounds have no context; they have Problem, You decide and Why it matters.
_Avoid_: Background, problem, intro

**Importance**:
How much attention a question card needs: Skim, Check, Decide carefully (hard to undo) or Your call (a matter of taste).
_Avoid_: Priority, severity

**Rating**:
The score from 1 to 5 that one option gets on one scale, with a short reason. 5 is always best.
_Avoid_: Score (on its own), grade, vote

**Scale**:
One of the four things every option is rated on: Easy to use, Gets it right, Safe to do and Cheap to build.
_Avoid_: User experience, correctness, risk, cost (these are only the data keys)

**Anchor**:
The fixed words that say what one score means on one scale, for example Gets it right 3, "right with known gaps".
_Avoid_: Label, description

**Weakest point**:
The one main downside that Claude names for an option.
_Avoid_: Weakness, con

**Shortcoming**:
Any downside listed for an option: its weakest point, and each rating of 3 or less with its reason.
_Avoid_: Weakness, con, risk

**Pick**:
The leader's choice of one option of a question card. The pick decides.
_Avoid_: Answer (on its own: a round is answered by its submit), vote

**Note** (on a pick):
The leader's optional text with a pick, for example "B, but only for Toronto?". The leader saves it with Save in the note box under the card. Without a pick, Save posts the text as a comment on the card instead; that text is then a comment, not a note. After the submit, Claude replies to each note of the round, and the note and the reply become a thread on the question card.
_Avoid_: Comment (a note goes with a pick, not with a block)

**Vote**:
An invited person's choice of one option of a question card. A vote is advice; it never decides.
_Avoid_: Pick, rating

**Leader**:
The person who runs a review and alone decides what goes back to Claude.
_Avoid_: Owner, admin, host

**Invited person**:
A named person whom the leader gives a secret link, so they can read, comment and vote under their own name.
_Avoid_: Guest, reviewer, participant

**Claude identity**:
The separate person "Claude" in a review, with its own secret link, which Claude's commands use.
_Avoid_: Bot, system user

**Blind round**:
A round in which each invited person sees only what they wrote, so that their opinions stay independent.
_Avoid_: Private round, hidden round

**Ask**:
A question that the leader puts to Claude about one block, or a quoted part of it. It wakes Claude at once, and it stays out of the final input.
_Avoid_: Question (a question card is a block), comment (a comment waits for the submit), chat message

**Clarification**:
Claude's answer to an ask. It shows under the block in a sepia "Claude explains" box, with the ask above it, and in the ask's thread. It explains the document; it does not change it.
_Avoid_: Reply (a reply answers a comment), answer (the leader's pick answers a question card)

**Show me request**:
The leader's request to Claude to show one question card as a picture: a diagram, one mockup, or three mockup options. Like an ask, it wakes Claude at once. Claude's picture shows on the card before its options, marked New.
_Avoid_: Ask (an ask wants words), Improve this diagram (it redraws a diagram that is already in the round)

**Mockup**:
One self-contained HTML file that Claude writes to show a layout, a colour or a flow on a question card, with an optional PNG screenshot. The page shows the screenshot as an image; "Open live" runs the mockup in a locked frame that cannot read the review page, its data or a secret link (ADR-0008).
_Avoid_: Prototype (a prototype is code to keep), preview (a preview is a deploy), diagram (a diagram is a drawing checked against the SVG allowlist)

**Final input**:
The one text that the leader edits from Claude's summary of the comments and sends to Claude with a submit.
_Avoid_: Feedback, summary (the summary is only its start)

**Left-out point**:
A useful point from the comments that the final input does not include yet, which the leader adds or dismisses before the submit.
_Avoid_: Missed comment, gap

**Submit**:
The leader's act that sends a round, with its final input, to Claude and wakes the Claude session.
_Avoid_: Send, publish (Claude publishes; the leader submits)

**Finish**:
The end of a review: Claude writes its result as one spec issue, and the review takes no more writes.
_Avoid_: Archive, close (a close records a result that already exists; a finish writes the spec issue)

**Stage**:
One of the five parts of the work: grill, spec, tickets, build and merge. Each stage is open, current or closed. The current stage is the workflow step. Claude closes a stage when its result exists; Claude or the leader reopens it, and the leader's reopen wakes Claude.
_Avoid_: Phase, step (the step is the workflow's name for the current stage), room

**Closed** (stage or review):
A closed stage holds its **result** (one https link, or an issue as owner/name#number, for example lcguid/agent-skills#86), its **focus** (one line on what the stage was about) and the time it closed. A review is closed when its last open stage closes, or when Claude closes it: it shows a Closed banner with the result and the focus, takes no comment, reply, pick or vote, and stays readable.
_Avoid_: Done, archived, finished (finished is the end with a spec issue)

**Mismatch** (GitHub check):
The current stage is behind what GitHub shows, for example every ticket is merged while the stage is still Build. The server checks it in code on each ticket refresh, with no LLM. A mismatch shows as a warning and writes one line to the event log, which wakes Claude; it clears when the stage moves or GitHub changes.
_Avoid_: Drift, error (nothing failed; the stage is behind), alert

**Estimate**:
When Claude expects a ticket to be done. Claude sets it with a command when the ticket starts; a ticket past its estimate and not done is late.
_Avoid_: Deadline, due date, ETA

**Timeline** (of the build):
The drawing above the ticket list on the Progress tab: one bar per ticket from its start to its done time, its estimate, or now, with a line for now. The page draws it from the live ticket list; Claude never publishes a round for it.
_Avoid_: Gantt chart, progress round

**Status** (of Claude):
One short line in the top bar of the review page: Waiting for you (what the leader must do, maybe with a link), or Working (what Claude does). Claude sets and clears it.
_Avoid_: Presence, state (the state of a round is something else)

**Progress tab**:
The last tab of the review page, after Now, Review and Workflow: Claude's status in full, then the timeline, then the ticket list. The status in the top bar opens it.
_Avoid_: Dashboard, progress meter (the meter in the top bar counts decided questions)

**Now tab**:
The tab of the review page that opens first, before Review, Workflow and Progress: where we are (the five stages), Your turn, what Claude is doing, and the closed stages with their result and focus.
_Avoid_: Home (the Home is one page for every review of a project), dashboard, room

**Tracked batch**:
A lane of the Home backed by one GitHub issue and its sub-issues, for example a list of fixes in issue #81. Claude adds it with the `batch` command. It has stages, to-dos, Claude's status and tickets (the sub-issues) like a review, but no document, so it takes no round.
_Avoid_: Epic, milestone, project (a project holds every review and batch)

**Lane**:
One topic in flight on the Home's Now tab: a review or a tracked batch, with its five stages. A topic whose review is closed leaves the lanes and shows under Closed topics.
_Avoid_: Row, swimlane, card

**Tab**:
One view of a page, picked in its top bar: Now, Review, Workflow and Progress on a review page; Now, Reviews and Progress on the Home. A tab keeps its name in the address, for example `#progress`.
_Avoid_: Room (the review room is the whole skill), view, page (a page holds tabs)

**Your turn**:
The list of every to-do on the Now tab, each with its button: Open PR, Copy, Go (to the question card) or Answer. On the Home, Your turn holds the to-dos of every lane, each with its topic in front. With no to-do, it says "All done. Nothing is waiting for you."
_Avoid_: Inbox, tasks, Waiting for you (that is Claude's status in the top bar)

**To-do**:
One thing the leader must do. A **found** to-do comes from a fact the server already has: open question cards in the latest round, a command that is ready to type, or a sign-off request; it leaves by itself when its fact changes, and nobody ticks it. An **added** to-do is one that only Claude knows, for example "Answer in the terminal"; Claude adds it with a text, a kind and maybe a link or a command, and clears it; the leader ticks it with Done, which wakes Claude.
_Avoid_: Task, ticket (a ticket is a GitHub issue), action item

**Sign-off request**:
A ticket's pull request that waits for the leader, at its head commit: a found to-do with Open PR and Sign off, and a Sign off button on its Progress row. It names the exact commit and each check of that commit. It leaves when the leader signs off that commit, and it comes back when a new commit arrives.
_Avoid_: Approval request, review request (that is GitHub's)

**Sign-off**:
The leader's word, given in the review room with the leader link, that Claude may merge one pull request at exactly one commit. It is stored in the review with the commit, the leader, the time and a state: valid, voided (a new commit or a closed pull request) or merged. Only the leader link makes one, and only while every check of the commit is green. It wakes Claude, and the server records it on GitHub with a comment. The comment alone is not a sign-off (ADR-0010).
_Avoid_: Approval, OK, LGTM
