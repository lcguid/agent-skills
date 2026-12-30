#!/usr/bin/env python3
"""review-room to-dos: what waits for the leader, in "Your turn" on the Now tab.

Python 3, standard library only. There are two kinds of to-do:

- A found to-do comes from a fact that the server already has: open question cards in the latest round,
  a command that is ready to type, or a sign-off request: a ticket's pull request that waits for the leader's
  sign-off at its head commit (kind "signoff", with the request in "request").
  The server finds them again on each read. They are not stored, nobody ticks them, and a found to-do
  leaves when its fact changes.
- An added to-do is one that only Claude knows, for example "Answer in the terminal". Claude adds it
  with a text, a kind and maybe a link or a command, and clears it. The leader ticks it, which wakes Claude.

The data shape of an added to-do, as the server keeps it in the review state ("todos", oldest first):

    {"id": "t3", "kind": "approve", "text": "Approve PR #77", "at": "2026-12-28T10:00:00Z",
     "link": "https://github.com/lcguid/agent-skills/pull/77"}      # "link" and "command" only when given
"""
import workflow

# The kinds of added to-do, and the button that each one gets on the page: an approval opens its pull request
# (Open PR), a command is copied (Copy), and an answer opens its link or the chat with Claude (Answer).
KINDS = ("approve", "command", "answer")
DEFAULT_KIND = "answer"
MAX_TODOS = 50          # added to-dos that are open at one time


def add_problem(payload):
    """Why Claude's new to-do is not usable, or None."""
    if not workflow.one_line(payload.get("text")):
        return (f"\"text\" must be one line of text, at most {workflow.MAX_LINE} characters: what the leader does, "
                "for example \"Answer in the terminal: is the export daily?\".")
    kind = payload.get("kind", DEFAULT_KIND)
    if kind not in KINDS:
        return f"\"kind\" must be one of: {', '.join(KINDS)}."
    if "link" in payload and not workflow.link_ok(payload["link"]):
        return f"\"link\" must be one https:// address, at most {workflow.MAX_LINK} characters."
    if kind == "approve" and "link" not in payload:
        return "An \"approve\" to-do needs the \"link\" of the pull request."
    if kind == "command" and not workflow.one_line(payload.get("command")):
        return "A \"command\" to-do needs the one-line \"command\" that the leader types, for example \"/to-tickets 81\"."
    if kind != "command" and "command" in payload:
        return "Only a \"command\" to-do has a \"command\"."
    if kind == "command" and "link" in payload:
        return "A \"command\" to-do has no \"link\": the leader types the command."
    return None


def record(payload, todo_id, at):
    """An added to-do as the server keeps it."""
    todo = {"id": todo_id, "kind": payload.get("kind", DEFAULT_KIND), "text": payload["text"].strip(), "at": at}
    for field in ("link", "command"):
        if field in payload:
            todo[field] = payload[field].strip()
    return todo


def found(open_cards, ready, signoff_requests):
    """The found to-dos, from the facts: the sign-off requests (pull requests that wait for the leader's sign-off,
    see signoffs.requests), the ready command, and the open question cards (their ids, in the order of the round)."""
    todos = []
    for request in signoff_requests or []:
        todos.append({"id": f"found-pr-{request['repo']}-{request['pr']}", "found": True, "kind": "signoff",
                      "text": f"Sign off PR #{request['pr']}: {request['ticket_title']}", "link": request["url"],
                      "request": request})
    if ready:
        todos.append({"id": "found-command", "found": True, "kind": "command",
                      "text": f"Type {ready['command']} in the terminal", "command": ready["command"]})
    if open_cards:
        cards = "question card" if len(open_cards) == 1 else "question cards"
        todos.append({"id": "found-questions", "found": True, "kind": "question",
                      "text": f"Pick on {len(open_cards)} {cards} in Review", "questions": list(open_cards)})
    return todos


def view(found_todos, added):
    """Every to-do as the leader and Claude read it: the found ones first, then the added ones, oldest first."""
    return found_todos + [{**todo, "found": False} for todo in added]
