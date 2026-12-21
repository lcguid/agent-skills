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

**Round**:
One version of the living document that Claude publishes, which the leader submits back to Claude once.
_Avoid_: Iteration, revision, version

**Living document**:
The document that a review grows round by round, for a design usually a PRD in the `/to-spec` layout.
_Avoid_: Draft, report

**Block**:
One part of a round that people can comment on: a section, a paragraph, an item, a question card or a diagram. It keeps the same id in every round.
_Avoid_: Node, element, card (a question card is one kind of block)

**Question card**:
A block that asks the leader one open question, with options, ratings, a recommendation and an importance level.
_Avoid_: Poll, prompt

**Pick**:
The leader's choice of one option of a question card. The pick decides.
_Avoid_: Answer (on its own), vote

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
_Avoid_: Close, archive
