---
status: accepted
date: 2026-12-26
---

# The review room: comments post at once; only the submit waits

A comment or a reply on a review page is saved and shown to everyone who may see it as soon as its author saves it. Nothing is held back until the leader submits the round. The submit sends the leader's picks and the final input to Claude, and that is all it sends.

The leader chose this in the design refresh (spec #40). The mockup had staged comments until Submit, as a GitHub pull-request review does. Posting at once keeps the review a shared conversation: invited people see the leader's questions while they review, and the activity panel stays true.

## Considered Options

- **Stage comments until the submit, as in a GitHub review.** Rejected: invited people would see the leader's comments only after the submit, the blind-round and close-comments rules would need a second state for every comment, and a lost browser tab would lose drafts the server never saw.

## Consequences

- A reader who knows GitHub reviews may expect drafts. Do not add staging without a new decision; it changes who sees what and when.
- The final input, not the comments, is the leader's message to Claude. The submit dialog previews exactly that.
