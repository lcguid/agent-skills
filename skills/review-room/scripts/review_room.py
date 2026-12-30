#!/usr/bin/env python3
"""review-room: the local review server and Claude's commands.

Python 3, standard library only. Claude uses the commands; the page and the
commands both go through the server's HTTP interface. Review data lives under
REVIEW_ROOM_HOME (default ~/.review-room), one folder per project and topic.
"""
import argparse
import base64
import json
import os
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

# The diagrams module sits next to this script. "python3 -I" does not put the script's folder on the
# path, so name it here: it is this skill's own code, not a file from the current folder.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import diagrams  # noqa: E402
import mockups  # noqa: E402
import project  # noqa: E402
import signoffs  # noqa: E402
import spec_issue  # noqa: E402
import stages  # noqa: E402
import tickets  # noqa: E402
import todos  # noqa: E402
import workflow  # noqa: E402

PAGE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "page")
LOCK = threading.Lock()
WAIT_POLL_S = 1.0         # how often the wait command asks for new events
MAX_BODY = 1_000_000          # bytes; a round is text, not uploads
MAX_NAME = 60                 # characters in an invited person's name
MAX_NOTE = 1000               # characters in the leader's note with a pick
PRESENT_S = 10                # a page that said "I am open" this recently counts as open now (it says so every 3 s)
TICKETS_EVERY_S = float(os.environ.get("REVIEW_ROOM_TICKETS_S") or 60)       # how often the server reads the tickets
GH_TIMEOUT_S = float(os.environ.get("REVIEW_ROOM_GH_TIMEOUT_S") or tickets.GH_TIMEOUT_S)
BLOCK_TYPES = {"section"}     # grows as the page learns new kinds of block
ITEM_TYPES = {"paragraph", "item", "question", "diagram"}   # the blocks a section holds; each is commentable
# A question card's texts come in one of two shapes. title is the question itself in both. A card opens with
# its "context" (where the thing shows, what happens today, one example) and says what the pick "changes".
# Rounds before context-first cards used "problem", "decide" and "why"; the server still takes that shape.
CONTEXT_SHAPE = ("context", "changes")
OLDER_SHAPE = ("problem", "decide", "why")
QUESTION_TEXTS = ("title",) + CONTEXT_SHAPE + OLDER_SHAPE   # every text a card may hold
QUOTABLE = ("title", "text", "caption") + CONTEXT_SHAPE + OLDER_SHAPE   # the block fields a comment may quote
RATINGS = ("user_experience", "correctness", "risk", "cost")   # each 1 to 5, alone or with a reason; 5 is best
IMPORTANCE = ("Skim", "Check", "Decide carefully", "Your call")
DRAWINGS = ("svg", "mermaid")   # the two kinds of drawing a diagram holds; it holds exactly one
# What the leader can ask for with "Show me" on a question card: a diagram, one mockup, or three mockup options.
SHOW_ME_CHOICES = ("diagram", "mockup", "options")
PICTURE_FIELDS = ("title", "caption") + DRAWINGS   # the fields of a diagram that Claude adds to a card
# The fields of each block type that a proposal from the chat may change: the presentation only.
# Ids, types, options, ratings, the recommendation and the importance change only in a round.
PRESENTATION = {"section": ("title", "text"), "paragraph": ("text",), "item": ("text",),
                "question": QUESTION_TEXTS, "diagram": ("title", "caption") + DRAWINGS}
# The permission rules: for each action, the roles that may do it, and what a refused person reads.
# Every handler asks allowed() before it acts, so the rules live here and nowhere else. A revoked or
# unknown link has no role at all, so "read" refuses nobody today; it is the gate a later role uses.
PERMISSIONS = {
    "read": ({"leader", "claude", "invited"}, "You cannot read this review."),
    "read_events": ({"leader", "claude"}, "Only the leader and Claude can read the event log."),
    "publish": ({"leader"}, "Only the leader can publish a round."),
    "comment": ({"leader", "invited"}, "Claude replies to comments but does not start them."),
    "reply": ({"leader", "claude", "invited"}, "You cannot reply to this comment."),
    "reply_note": ({"claude"}, "Only Claude replies to a note on a pick. Reply in the note's thread."),
    "pick": ({"leader"}, "Only the leader picks an option."),
    "submit": ({"leader"}, "Only the leader can submit a round to Claude."),
    "invite": ({"leader"}, "Only the leader can make, list or revoke invite links."),
    "close_comments": ({"leader"}, "Only the leader can close or reopen comments."),
    "blind": ({"leader"}, "Only the leader can make a round blind."),
    "keep_state": ({"leader"}, "Only the leader chooses to keep comments closed or the round blind in the next round."),
    "vote": ({"invited"}, "Only invited people vote. The leader picks an option, and the pick decides."),
    "done": ({"invited"}, "Only invited people mark that they are done reviewing."),
    "presence": ({"leader", "invited"}, "Only the leader and invited people have a page that can be open."),
    "read_activity": ({"leader", "claude"}, "Only the leader and Claude can read the activity and who is done."),
    "read_final": ({"leader", "claude"}, "Only the leader and Claude can read the final input."),
    "draft_final": ({"claude"}, "Only Claude drafts the final input. The leader edits it."),
    "edit_final": ({"leader"}, "Only the leader can edit the final input."),
    "chat": ({"leader", "claude"}, "Only the leader chats with Claude."),
    "propose": ({"claude"}, "Only Claude proposes a change to the page. The leader applies it."),
    "apply": ({"leader"}, "Only the leader applies a change that Claude proposes."),
    "improve_diagram": ({"leader"}, "Only the leader asks Claude to improve a diagram."),
    "set_workflow": ({"claude"}, "Only Claude sets the workflow step, its checklist, and the command to type."),
    "prepare_step": ({"leader"}, "Only the leader asks Claude to prepare the next step, or stops waiting for it."),
    "link_tickets": ({"claude"}, "Only Claude links the spec issue whose tickets the Workflow tab lists."),
    "estimate_tickets": ({"claude"}, "Only Claude sets when a ticket should be done."),
    "set_status": ({"claude"}, "Only Claude says that it waits for the leader, or what it is doing."),
    "finish": ({"claude"}, "Only Claude finishes a review, when the leader asks. It writes the spec issue."),
    "ask": ({"leader"}, "Only the leader asks Claude about a block. You can read the asks and Claude's clarifications."),
    "clarify": ({"claude"}, "Only Claude clarifies an ask."),
    "show_me": ({"leader"}, "Only the leader asks Claude to show a question card as a picture."),
    "attach_diagram": ({"claude"}, "Only Claude adds a diagram to a question card."),
    "publish_mockup": ({"claude"}, "Only Claude publishes a mockup on a question card."),
    "dismiss_show_me": ({"leader"}, "Only the leader dismisses a Show me request."),
    "close_stage": ({"claude"}, "Only Claude closes a stage, with its result. The leader can reopen it."),
    "close_review": ({"claude"}, "Only Claude closes a review, with its result. The leader can reopen it."),
    "reopen": ({"leader", "claude"}, "Only the leader and Claude reopen a closed stage or a closed review."),
    "read_todos": ({"leader", "claude"}, "Only the leader and Claude read the to-dos. They are the leader's."),
    "add_todo": ({"claude"}, "Only Claude adds a to-do. The page finds the others by itself."),
    "clear_todo": ({"claude"}, "Only Claude clears a to-do. The leader ticks it."),
    "tick_todo": ({"leader"}, "Only the leader ticks a to-do."),
    # A sign-off lets Claude merge a pull request at one commit (ADR-0010), so only the leader's own link makes one.
    "sign_off": ({"leader"}, "Only the leader signs off. Claude merges only what the leader signed off."),
    "read_signoffs": ({"leader", "claude"}, "Only the leader and Claude read the sign-offs."),
    # The Home of the project. Only the project's own leader link has the role "home"; no link of a review
    # has it, so a review link never opens the Home, and the Home link is not a link into any review.
    "read_home": ({"home"}, "This link opens one review, not the Home. Open the review with it."),
}
# The writes that the state of the latest round limits, on top of the table above. One rule for all
# of them: an open round takes them from every role the table allows; in the states below, only from
# the roles listed. A submitted round takes them from nobody, until Claude publishes the next round.
# An ask and a Show me request are the leader's, so closed comments do not stop them; a submitted round,
# a finished review and a closed review do.
ROUND_WRITES = {"comment", "reply", "pick", "vote", "done", "ask", "show_me"}
WRITERS_WHILE = {
    "closed": ({"leader"}, "The leader closed comments for round {n}. You can still read the page."),
    "submitted": (set(), "Round {n} is submitted. You can write again when Claude publishes the next round."),
    "finished": (set(), "The review is finished, and its result is a spec issue. You can still read the page."),
    "review_closed": (set(), "The review is closed. You can still read the page."),
}
OLDER_SERVER_CHECK_S = 3   # how long the server trusts its last check for an older server of a review
COMMENT_STATES = ("open", "closed")
LEFT_OUT_STATES = ("open", "added", "dismissed")   # a left-out point is undecided, in the final input, or not
# The roles that read every comment of a blind round. Every other role reads only what it wrote there.
SEES_BLIND_ROUNDS = {"leader", "claude"}
# The roles whose chat message adds a line to the event log, so it wakes the Claude session.
# Claude's own answer wakes nobody. A reopen of a stage or of the review wakes Claude the same way.
CHAT_WAKES = {"leader"}
REOPEN_WAKES = {"leader"}
# The page files that the server sends without a link: code, the rating scales, styles and the bundled reading font
# (Atkinson Hyperlegible Next, SIL Open Font License; the licence is fonts/OFL.txt next to the files).
STATIC = {"/page.js": ("page.js", "text/javascript; charset=utf-8"),
          "/common.js": ("common.js", "text/javascript; charset=utf-8"),
          "/home.js": ("home.js", "text/javascript; charset=utf-8"),
          "/theme.js": ("theme.js", "text/javascript; charset=utf-8"),
          "/scales.js": ("scales.js", "text/javascript; charset=utf-8"),
          "/page.css": ("page.css", "text/css; charset=utf-8"),
          # The tab icon. Its own <style> picks the colour for a light or a dark browser theme; it needs no
          # script and loads nothing.
          # icon-new.svg is the same icon with a green dot: the page shows it while its tab has changes the
          # reader has not seen.
          **{f"/{name}": (name, "image/svg+xml", "default-src 'none'; style-src 'unsafe-inline'")
             for name in ("icon.svg", "icon-new.svg")},
          **{f"/fonts/AtkinsonHyperlegibleNext-{part}.woff2": (f"fonts/AtkinsonHyperlegibleNext-{part}.woff2", "font/woff2")
             for part in ("latin", "latin-ext")}}


def home():
    return os.environ.get("REVIEW_ROOM_HOME") or os.path.join(os.path.expanduser("~"), ".review-room")


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "review"


def state_path(review):
    return os.path.join(review, "state.json")


def load(review):
    with open(state_path(review), encoding="utf-8") as f:
        return json.load(f)


def save(review, state):
    """Write atomically; the file holds secret links, so only the owner may read it."""
    tmp = state_path(review) + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)
    os.replace(tmp, state_path(review))


def project_of(review, state):
    """The review's project. A review made before "new" stored it has it only as its parent folder's name."""
    return state.get("project") or os.path.basename(os.path.dirname(os.path.abspath(review)))


def latest_round(state):
    return state["rounds"][-1] if state["rounds"] else {"number": 0, "blocks": []}


def events_path(review):
    return os.path.join(review, "events.log")


def read_events(review):
    """Every line of the event log, oldest first. Each line is one JSON object."""
    try:
        with open(events_path(review), encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]
    except FileNotFoundError:
        return []


def now():
    return time.strftime(tickets.TIME_FORMAT, time.gmtime())


def append_event(review, event):
    """Add one line to the event log, which the Claude session watches. Call it under LOCK."""
    event = {"n": len(read_events(review)) + 1, **event, "at": now()}
    fd = os.open(events_path(review), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")
    return event


def own_content(block):
    """What a reader sees of the block itself, without the blocks it holds."""
    return {key: value for key, value in block.items() if key != "blocks"}


def new_blocks(state):
    """The ids of the blocks that are new or changed since the round before the latest one.

    A block that the leader changed with Apply counts as Claude published it: it is "updated", not new.
    """
    if len(state["rounds"]) < 2:
        return []
    before = {b["id"]: own_content(b) for b in walk(state["rounds"][-2]["blocks"])}
    latest = state["rounds"][-1]
    published = latest.get("published", {})
    return [b["id"] for b in walk(latest["blocks"]) if before.get(b["id"]) != published.get(b["id"], own_content(b))]


def walk(blocks):
    """Every block of a round, sections first and then the items they hold."""
    for block in blocks:
        yield block
        yield from block.get("blocks") or []


def changes_problem(changes):
    """Why a round's "what changed" list is not usable, or None."""
    if not isinstance(changes, list) or not all(isinstance(c, str) and c.strip() for c in changes):
        return "\"changes\" must be a list of non-empty texts, one for each change."
    return None


def filled(value):
    return isinstance(value, str) and bool(value.strip())


def is_score(value):
    return type(value) is int and 1 <= value <= 5


def rating_ok(rating):
    """A rating is a score from 1 to 5, or {"score": n, "why": "a short reason"}."""
    if isinstance(rating, dict):
        return set(rating) == {"score", "why"} and is_score(rating["score"]) and filled(rating["why"])
    return is_score(rating)


def shape_problem(card):
    """Why the texts of a question card are not usable, or None. A card uses one shape, and every field of it."""
    where = f"question {card['id']!r}"
    new, old = ([field for field in shape if field in card] for shape in (CONTEXT_SHAPE, OLDER_SHAPE))
    if new and old:
        return (f"The {where} mixes {', '.join(new)} with {', '.join(old)}. Give \"context\" and \"changes\" "
                f"only; \"problem\", \"decide\" and \"why\" are the shape of older rounds.")
    for field in ("title",) + (OLDER_SHAPE if old else CONTEXT_SHAPE):
        if not filled(card.get(field)):
            return f"The {where} needs a non-empty text \"{field}\"."
    return None


def question_problem(card):
    """Why a question card is not usable, or None. The page shows every field, so each one is required."""
    where = f"question {card['id']!r}"
    problem = shape_problem(card)
    if problem:
        return problem
    options = card.get("options")
    if not isinstance(options, list) or len(options) < 2:
        return f"The {where} needs \"options\": a list of at least two options."
    ids = set()
    for option in options:
        if not isinstance(option, dict) or not filled(option.get("id")):
            return f"Each option of the {where} must be an object with a non-empty text \"id\"."
        if option["id"] in ids:
            return f"Two options of the {where} have the id {option['id']!r}."
        ids.add(option["id"])
        for field in ("label", "example", "weakness"):
            if not filled(option.get(field)):
                return f"Option {option['id']!r} of the {where} needs a non-empty text \"{field}\"."
        ratings = option.get("ratings")
        if (not isinstance(ratings, dict) or set(ratings) != set(RATINGS) or
                not all(rating_ok(ratings[r]) for r in RATINGS)):
            return (f"Option {option['id']!r} of the {where} needs \"ratings\" with exactly "
                    f"{', '.join(RATINGS)}. Each is a whole number from 1 to 5 (5 is best), or "
                    f"{{\"score\": 4, \"why\": \"a short reason\"}} with such a number and a non-empty reason.")
    if card.get("recommended") not in ids:
        return f"The \"recommended\" option of the {where} must be the id of one of its options."
    if card.get("importance") not in IMPORTANCE:
        return f"The \"importance\" of the {where} must be one of: {', '.join(IMPORTANCE)}."
    return None


ITEM_CHECKS = {"question": question_problem, "diagram": diagrams.diagram_problem}   # the item types with more fields


def round_problem(blocks):
    """Why a round cannot be published, or None. Every id must be unique, so a comment can anchor to it."""
    if not isinstance(blocks, list):
        return "A round needs a list of blocks."
    seen = set()
    for block in blocks:
        if not isinstance(block, dict) or not filled(block.get("id")):
            return "Each block must be an object with a non-empty text \"id\"."
        if block.get("type") not in BLOCK_TYPES:
            return f"Unknown block type {block.get('type')!r}; known types: {', '.join(sorted(BLOCK_TYPES))}."
        items = block.get("blocks", [])
        if not isinstance(items, list):
            return f"The \"blocks\" of {block['id']!r} must be a list."
        for item in items:
            if not isinstance(item, dict) or not filled(item.get("id")):
                return f"Each block inside {block['id']!r} must be an object with a non-empty text \"id\"."
            if item.get("type") not in ITEM_TYPES:
                return (f"Unknown block type {item.get('type')!r} inside {block['id']!r}; "
                        f"known types: {', '.join(sorted(ITEM_TYPES))}.")
            problem = ITEM_CHECKS[item["type"]](item) if item["type"] in ITEM_CHECKS else None
            if problem:
                return problem
    for block in walk(blocks):
        if block["id"] in seen:
            return f"Two blocks have the id {block['id']!r}; each id must be unique in a round."
        seen.add(block["id"])
    return None


def cmd_new(args):
    print(json.dumps(make_review(args.project, args.topic, args.leader)))


def make_review(project_name, topic, leader_name, **more):
    """Make the folder and the state of a new review (or tracked batch) with its leader and Claude links; return
    the folder and the two tokens. more goes into the state as it is."""
    review = os.path.join(home(), slug(project_name), slug(topic))
    if os.path.exists(state_path(review)):
        sys.exit(f"A review for this topic already exists: {review}\n"
                 "Serve it with: review_room.py serve --review <that folder>")
    # A new project folder is the owner's only: it holds the Home link (project.json) and every review.
    os.makedirs(os.path.dirname(review), mode=0o700, exist_ok=True)
    os.makedirs(review, mode=0o700, exist_ok=True)
    os.chmod(review, 0o700)
    leader, claude = secrets.token_urlsafe(18), secrets.token_urlsafe(18)
    save(review, {"topic": topic, "project": project_name,
                  "people": [{"name": leader_name, "role": "leader", "token": leader},
                             {"name": "Claude", "role": "claude", "token": claude}],
                  "rounds": [], "comments": [], **more})
    return {"review": review, "leader_token": leader, "claude_token": claude}


def cmd_batch(args):
    """Add a tracked batch to the project: a lane of the Home backed by one GitHub issue and its sub-issues. It
    has stages, to-dos and Claude's status like a review, and no document. Its tickets are the issue's sub-issues,
    which the server reads like a spec issue's tickets."""
    if not tickets.repo_ok(args.repo):
        sys.exit("--repo must be a GitHub repository as owner/name, for example lcguid/agent-skills.")
    if not tickets.spec_ok(args.issue):
        sys.exit("--issue must be the number of the issue that holds the batch's sub-issues, for example 81.")
    made = make_review(args.project, args.topic, args.leader, batch={"repo": args.repo, "number": args.issue},
                       tickets=tickets.link(None, args.repo, args.issue))
    print(json.dumps({**made, "issue": tickets.issue_url(args.repo, args.issue)}))


def name_problem(name):
    """Why a name for an invited person is not usable, or None."""
    if not isinstance(name, str) or not name.strip():
        return "An invite needs a non-empty \"name\"."
    if len(name.strip()) > MAX_NAME:
        return f"A name has at most {MAX_NAME} characters."
    if not name.strip().isprintable():
        return "A name is one line of text, without control characters."
    return None


def text_problem(text):
    """Why a comment or reply text is not usable, or None."""
    if not isinstance(text, str) or not text.strip():
        return "A comment needs a non-empty \"text\"."
    return None


def words(text):
    """Text with every run of white space made one space, so a quote matches across line breaks."""
    return " ".join(str(text).split())


def plain_text(block):
    """The words of a block that a quote may select. A question card adds the text of its options."""
    parts = [block.get(key) for key in QUOTABLE]
    for option in block.get("options") or []:
        parts += [option.get(key) for key in ("label", "example", "weakness")]
    return words(" ".join(str(part or "") for part in parts))


def refusal(person, action, round_):
    """Why this person may not do the action in this round (the latest one), or None when they may."""
    roles, message = PERMISSIONS[action]
    if person["role"] not in roles:
        return message
    if action in ROUND_WRITES:
        writers, message = WRITERS_WHILE.get(write_state(round_), (roles, None))
        if person["role"] not in writers:
            return message.format(n=round_["number"])
    return None


def may(person, action, round_):
    """True when the permission rules let this person do the action in this round."""
    return refusal(person, action, round_) is None


def write_state(round_):
    """open, closed, submitted, finished or review_closed: the state that decides who writes in the round."""
    if round_.get("finished"):
        return "finished"
    if round_.get("review_closed"):
        return "review_closed"
    return "submitted" if round_.get("submitted") else round_.get("comments", "open")


def writing_round(state):
    """The latest round as the permission rules see it: with "review_closed" while the review is closed."""
    return {**latest_round(state), "review_closed": bool(state.get("closed"))}


def round_state(round_):
    """What every reader sees of the state of a round."""
    return {"round": round_["number"], "comments": round_.get("comments", "open"),
            "blind": bool(round_.get("blind")), "submitted": bool(round_.get("submitted"))}


def next_round_state(round_):
    """The state that the next round starts in: open and not blind, unless the leader keeps it closed or blind."""
    keep = round_.get("next_round", {})
    return {"comments": keep.get("comments", "open"), "blind": bool(keep.get("blind"))}


def state_change(payload):
    """(changes, None) for the "comments" and "blind" that a request changes, or (None, why they are not usable)."""
    changes = {key: payload[key] for key in ("comments", "blind") if key in payload}
    if not changes:
        return None, "Say what to change: \"comments\" (open or closed), \"blind\" (true or false), or both."
    if changes.get("comments", "open") not in COMMENT_STATES:
        return None, "\"comments\" must be \"open\" or \"closed\"."
    if not isinstance(changes.get("blind", False), bool):
        return None, "\"blind\" must be true or false."
    return changes, None


def visible_comments(state, person):
    """The comments this person receives. What someone else wrote in a blind round stays hidden from a
    role outside SEES_BLIND_ROUNDS, also in later rounds; a reply from the leader or Claude does not."""
    comments = state.get("comments", [])
    if person["role"] in SEES_BLIND_ROUNDS:
        return comments
    shown = blind_filter(state, person)
    return [dict(c, replies=[r for r in c["replies"] if shown(r) or r["role"] in SEES_BLIND_ROUNDS])
            for c in comments if shown(c)]


def with_thread_state(comments):
    """Each comment with the state of its thread, worked out from the messages and never stored:
    "answered" when the last message is Claude's, "waiting" (for Claude) when it is anyone else's."""
    return [dict(c, state="answered" if (c["replies"] or [c])[-1]["role"] == "claude" else "waiting")
            for c in comments]


def blind_filter(state, person):
    """For a role outside SEES_BLIND_ROUNDS: a test that is true for a record (comment, reply or vote)
    this person receives. They receive what they wrote, and what anyone wrote in a round that is not blind."""
    blind = {r["number"] for r in state["rounds"] if r.get("blind")}
    me = link_id(person)
    return lambda record: record["by"] == me or record["round"] not in blind


def visible_votes(state, person):
    """The votes on the cards of the latest round that this person receives. A vote cast in a blind
    round stays hidden from a role outside SEES_BLIND_ROUNDS, unless it is their own, as comments do."""
    votes = on_current_cards(state, state.get("votes", []))
    if person["role"] in SEES_BLIND_ROUNDS:
        return votes
    return [v for v in votes if blind_filter(state, person)(v)]


def is_done(person, round_):
    return round_["number"] in person.get("done", [])


def link_id(person):
    """Which link wrote something: the invite id, or "leader" or "claude". Two links can share a name."""
    return person.get("id", person["role"])


def invited_people(state):
    return [p for p in state["people"] if p["role"] == "invited"]


def on_current_cards(state, records):
    """The records (the leader's picks, or votes) that name an option of a question card in the latest round.

    A record is kept when a card leaves the round, and it counts again if the card
    comes back; a record of an option that the card no longer has does not count.
    """
    options = {b["id"]: {o["id"] for o in b["options"]}
               for b in walk(latest_round(state)["blocks"]) if b["type"] == "question"}
    return [r for r in records if r["option"] in options.get(r["question"], ())]


def current_answers(state):
    """The leader's picks for the question cards of the latest round."""
    return on_current_cards(state, state.get("answers", []))


def chosen_option(round_, payload):
    """The question card and option that a pick or a vote names in this round, or (None, why it is not usable)."""
    card = question_card(round_, payload.get("question"))
    if card is None:
        return None, f"There is no question {payload.get('question')!r} in round {round_['number']}."
    if payload.get("option") not in [o["id"] for o in card["options"]]:
        return None, f"Question {card['id']!r} has no option {payload.get('option')!r}."
    return card, None


def log_activity(state, kind, record, **fields):
    """Add one line to the activity panel's list: who did what, on which block, in which round, and when."""
    state.setdefault("activity", []).append({"type": kind, "author": record["author"], "by": record["by"],
                                             "round": record["round"], **fields, "at": record["at"]})


def is_ask(comment):
    return comment.get("kind") == "ask"


def round_comments(state, number):
    """The comments written in this round. The left-out check and the comment statuses look at these.
    An ask and its clarifications are not among them: they stay out of the final input."""
    return [c for c in state.get("comments", []) if c["round"] == number and not is_ask(c)]


def stale_round(state, number, after_submit=False):
    """Why the round that a request names is not the latest round, or None. A 409 problem.
    A submitted round is stale too, unless the request is one that a submitted round still takes."""
    if not state["rounds"]:
        return "There is no round yet."
    latest = latest_round(state)
    if number != latest["number"]:
        return (f"Claude published round {latest['number']} after round {number}. "
                "Reload the page and read it first.")
    if latest.get("submitted") and not after_submit:
        return f"Round {latest['number']} is already submitted. Claude answers it in the next round."
    return None


def submitted_round(state):
    """The latest round that the leader submitted, or None. Its notes are the ones Claude replies to."""
    return next((r for r in reversed(state["rounds"]) if r.get("submitted")), None)


def note_thread(state, round_number, question):
    """The thread that a note of this round on this question card became, or None before Claude replies."""
    return next((c for c in state.get("comments", []) if c["block"] == question
                 and (c.get("note") or {}).get("round") == round_number), None)


def notes_view(state):
    """The notes on the picks of the submitted round, each with the id of its thread once Claude replied."""
    round_ = submitted_round(state)
    if round_ is None:
        return {"round": None, "notes": []}
    return {"round": round_["number"],
            "notes": [dict(n, thread=(note_thread(state, round_["number"], n["question"]) or {}).get("id"))
                      for n in round_.get("notes", [])]}


def round_number(payload):
    """The "round" number a request names, or None when it is missing or not a whole number."""
    number = payload.get("round")
    return None if not isinstance(number, int) or isinstance(number, bool) else number


def draft_problem(payload, ids):
    """Why Claude's draft of the final input is not usable, or None. ids: the comments of the round."""
    if not filled(payload.get("summary")):
        return "A draft needs a non-empty \"summary\": the text that starts the leader's final input."

    def unknown(names):
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            return "must be a list of comment ids, for example [\"c1\", \"c3\"]"
        missing = [n for n in names if n not in ids]
        return f"names comments that are not in this round: {', '.join(missing)}" if missing else None

    problem = unknown(payload.get("covers", []))
    if problem:
        return f"\"covers\" {problem}."
    points = payload.get("left_out", [])
    if not isinstance(points, list):
        return "\"left_out\" must be a list of points."
    for point in points:
        if not isinstance(point, dict) or not filled(point.get("text")):
            return "Each left-out point must be an object with a non-empty \"text\"."
        problem = unknown(point.get("comments", []))
        if problem:
            return f"The \"comments\" of a left-out point {problem}."
    return None


def proposal_problem(proposal, round_):
    """Why a change that Claude proposes in the chat is not usable, or None.

    A proposal names existing blocks of the round and gives new text for their presentation fields only.
    """
    blocks = proposal.get("blocks") if isinstance(proposal, dict) else None
    if not isinstance(blocks, list) or not blocks:
        return "A proposal needs \"blocks\": a list of the blocks it changes, for example [{\"id\": \"us-1\", \"text\": \"...\"}]."
    known = {b["id"]: b for b in walk(round_["blocks"])}
    seen = set()
    for change in blocks:
        if not isinstance(change, dict) or not isinstance(change.get("id"), str) or change["id"] not in known:
            return f"Each change must name a block of round {round_['number']} by its \"id\"."
        if change["id"] in seen:
            return f"Two changes name block {change['id']!r}. Put all its new text in one change."
        seen.add(change["id"])
        fields = PRESENTATION[known[change["id"]]["type"]]
        other = sorted(set(change) - {"id"} - set(fields))
        if other:
            return (f"A proposal changes only the presentation. Block {change['id']!r} can change "
                    f"{', '.join(fields)}, not {', '.join(other)}. Answers and decisions change in a round.")
        if len(change) < 2:
            return f"The change of block {change['id']!r} gives no new text."
        for field in fields:
            if field in change and not filled(change[field]):
                return f"The new \"{field}\" of block {change['id']!r} must be a non-empty text."
        if known[change["id"]]["type"] == "question":
            shape = OLDER_SHAPE if any(field in known[change["id"]] for field in OLDER_SHAPE) else CONTEXT_SHAPE
            other = [field for field in change if field in QUESTION_TEXTS and field not in ("title",) + shape]
            if other:
                return (f"Question {change['id']!r} keeps its shape, so a proposal never mixes the two shapes. "
                        f"It can change title, {', '.join(shape)}, not {', '.join(other)}.")
        kinds = [kind for kind in DRAWINGS if kind in change]
        if len(kinds) > 1:
            return f"The change of block {change['id']!r} gives both an svg and a mermaid drawing. Give one."
        if kinds:
            _, problem = diagrams.drawing(change, "check-")
            if problem:
                return f"The new drawing of block {change['id']!r} cannot be drawn. {problem}"
    return None


def with_drawings(blocks, prefix):
    """The blocks as the page reads them: each diagram, or each proposed drawing, also holds its "drawing",
    a tree of plain data that the page turns into SVG elements. The round itself keeps only the source."""
    def view(block):
        block = dict(block)
        if "blocks" in block:
            block["blocks"] = [view(b) for b in block["blocks"]]
        if any(kind in block for kind in DRAWINGS):
            block["drawing"], _ = diagrams.drawing(block, f"{prefix}{block['id']}-")
        return block
    return [view(b) for b in blocks]


def question_card(round_, question_id):
    """The question card with this id in the round, or None."""
    return next((b for b in walk(round_["blocks"]) if b["id"] == question_id and b["type"] == "question"), None)


def pictures_view(state):
    """The Show me requests and the pictures on the cards, as every reader sees them. A request is
    "answered" once a picture names it, "dismissed" once the leader dismissed it, and "waiting" (for
    Claude) before; worked out, never stored. A mockup is only its title, caption and two routes.
    Each diagram also holds its drawing, as a diagram block does."""
    return {"requests": [dict(r, state=request_state(state, r)) for r in state.get("show_me", [])],
            "pictures": with_drawings(state.get("pictures", []), "pic-")}


def request_state(state, request):
    """answered (a picture names it), dismissed (by the leader) or waiting (for Claude)."""
    if any(p["request"] == request["id"] for p in state.get("pictures", [])):
        return "answered"
    return "dismissed" if request.get("dismissed") else "waiting"


def picture_problem(diagram, picture_id):
    """Why a diagram that Claude adds to a card is not usable, or None. It is checked as a diagram block is."""
    if not isinstance(diagram, dict):
        return "\"diagram\" must be an object: a \"title\", an optional \"caption\", and one of \"svg\" or \"mermaid\"."
    extra = sorted(set(diagram) - set(PICTURE_FIELDS))
    if extra:
        return f"A diagram on a card holds only {', '.join(PICTURE_FIELDS)}; remove {', '.join(extra)}."
    return diagrams.diagram_problem({"id": picture_id, **diagram})


def picture_target(state, payload, kind):
    """The question card and the Show me request (or None) that a picture from Claude names, as
    (question, request, None); or (None, None, (status, why)) when the picture cannot go there.
    A picture answers a waiting request on a card of the latest round, or comes unasked with "question".
    kind is "diagram" or "mockups": a diagram answers a diagram request, mockups a mockup or options request."""
    question = payload.get("question")
    request = None
    if "request" in payload:
        request = next((r for r in state.get("show_me", []) if r["id"] == payload["request"]), None)
        if request is None:
            return None, None, (404, f"There is no Show me request {payload['request']!r}.")
        if question is not None and question != request["question"]:
            return None, None, (400, f"Request {request['id']} is on question {request['question']!r}, "
                                     f"not {question!r}. Give one of them.")
        question = request["question"]
    latest = latest_round(state)
    if question_card(latest, question) is None:
        return None, None, (400, f"Name a \"request\" or a \"question\": there is no question card "
                                 f"{question!r} in round {latest['number']}.")
    if request is not None:
        if kind == "diagram" and request["choice"] != "diagram":
            return None, None, (409, f"Request {request['id']} asks for {request['choice']!r} (a mockup), "
                                     "not a diagram.")
        if kind == "mockups" and request["choice"] == "diagram":
            return None, None, (409, f"Request {request['id']} asks for a diagram, not mockups.")
        if request_state(state, request) == "dismissed":
            return None, None, (409, f"The leader dismissed request {request['id']}. Do not answer it.")
        if request_state(state, request) == "answered":
            return None, None, (409, f"Request {request['id']} is already answered. Add another {kind} "
                                     "to the card with \"question\".")
    return question, request, None


def chat_view(messages):
    """The chat as the page reads it: a proposed drawing also holds the drawing that the leader sees."""
    return [dict(m, proposal=dict(m["proposal"], blocks=with_drawings(m["proposal"]["blocks"], f"p-{m['id']}-")))
            if m.get("proposal") else m for m in messages]


def improve_problem(round_, diagram_id):
    """Why "Improve this diagram" cannot name this block, or None. Only a Mermaid diagram is improved."""
    block = isinstance(diagram_id, str) and next((b for b in walk(round_["blocks"]) if b["id"] == diagram_id), None)
    if not block or block["type"] != "diagram":
        return f"There is no diagram {diagram_id!r} in round {round_['number']}."
    if "mermaid" not in block:
        return f"Diagram {diagram_id!r} is already a hand-drawn SVG. Ask in the chat what to change."
    return None


def workflow_of(state):
    """The workflow of the review, kept in the state; a review that has none starts at the first step."""
    return state.setdefault("workflow", workflow.start())


def finished_view(state):
    """The end of the review as every reader sees it: the spec issue that holds its result, or None."""
    finished = state.get("finished")
    return finished and {**finished, "url": tickets.issue_url(finished["repo"], finished["spec"])}


def ended_problem(state):
    """Why the review takes no new round or submit, or None: it is finished or closed. A 409 problem."""
    finished = finished_view(state)
    if finished:
        return f"The review is finished. Its result is the spec issue {finished['url']}."
    if state.get("closed"):
        return f"The review is closed. Its result is {state['closed']['result']}. A reopen opens it again."
    return None


def batch_problem(state):
    """Why a tracked batch takes no round, or None for a review: a batch has no document. A 409 problem."""
    if state.get("batch"):
        return ("This is a tracked batch. It has no document, so it takes no round. "
                "Its stages, to-dos and status work as in a review.")
    return None


def already_finished(finished):
    return f"This review is already finished. Its result is the spec issue {finished['url']}."


def tickets_page(state):
    """The tickets as every reader sees them, with Claude's estimates and which ones are late now. A pull request
    that waits for the leader says whether the leader signed off its head commit ("signed_off": who and when)."""
    shown = tickets.view(state.get("tickets"), state.get("estimates"), now())
    for ticket in shown.get("list") or []:
        pr = ticket["needs_approval"]
        if pr:
            signed = signoffs.valid_for(state.get("signoffs"), pr["repo"], pr["number"], pr["commit"])
            ticket["needs_approval"] = {**pr, "signed_off": signed and {k: signed[k] for k in ("id", "by", "at", "commit")}}
    return shown


def signoffs_page(state):
    """The sign-off requests and the sign-offs, as the leader and Claude read them."""
    return signoffs.view(tickets_page(state).get("list"), state.get("signoffs"))


def closed_stages(state):
    return state.setdefault("stages", {})


def flow_view(state):
    """The workflow step as every reader sees it; the diagram marks the closed stages as done."""
    return workflow.view(workflow_of(state), stages.closed_steps(closed_stages(state)))


def workflow_page(state):
    """The workflow bar and the Workflow tab: the step, the stages, the tickets, the end of the review, and
    Claude's status."""
    flow = workflow_of(state)
    return {**flow_view(state), "stages": stages.view(closed_stages(state), flow["step"]),
            "closed": state.get("closed"), "warning": warning_view(state), "tickets": tickets_page(state),
            "finished": finished_view(state), "status": state.get("status")}


def mismatch_of(state):
    """The GitHub check, now: the current stage when the last refresh of the spec issue shows that the work is
    past it, with the spec issue's link; or None. A closed review is never checked."""
    if state.get("closed"):
        return None
    tracker = state.get("tickets")
    found = stages.mismatch(closed_stages(state), workflow_of(state)["step"], tickets.facts(tracker))
    return found and {**found, "url": tickets.issue_url(tracker["repo"], tracker["spec"])}


def same_mismatch(kept, found):
    """One mismatch lasts while the same fact is ahead of the current stage, whatever that stage is: a closed
    spec issue wakes Claude once, not once for each open stage that Claude then closes."""
    return bool(kept and found) and kept["fact"] == found["fact"]


def check_stages(review, state):
    """Compare the current stage with GitHub after a refresh. A new mismatch writes one line to the event log,
    which wakes Claude, and stays the warning until it clears: the stage moves, or GitHub changes. Call it under
    LOCK; it runs no gh."""
    found, kept = mismatch_of(state), state.get("warning")
    if found is None:
        state.pop("warning", None)
    elif not same_mismatch(kept, found):
        event = append_event(review, {"type": "mismatch", **found})
        state["warning"] = {"stage": found["stage"], "fact": found["fact"], "since": event["at"]}


def settle_warning(state):
    """Forget a kept mismatch that cleared, at once: the next refresh that finds it again writes a new event.
    Call it after every change to the stages, the step or the linked spec issue."""
    if not same_mismatch(state.get("warning"), mismatch_of(state)):
        state.pop("warning", None)


def warning_view(state):
    """The warning as every reader sees it, or None. It shows only after the refresh wrote its event, and it
    clears at once when the stage moves."""
    found, kept = mismatch_of(state), state.get("warning")
    return {**found, "since": kept["since"]} if same_mismatch(kept, found) else None


def open_cards(state):
    """The ids of the question cards in the latest round that wait for the leader's pick: none while the leader
    cannot pick (a submitted round, a finished or a closed review)."""
    if not may({"role": "leader"}, "pick", writing_round(state)):
        return []
    picked = {answer["question"] for answer in current_answers(state)}
    return [b["id"] for b in walk(latest_round(state)["blocks"]) if b["type"] == "question" and b["id"] not in picked]


def todos_page(state):
    """Every to-do, found and added, as the leader and Claude read it."""
    found = todos.found(open_cards(state), workflow_of(state)["ready"], signoffs_page(state)["requests"])
    return {"todos": todos.view(found, state.get("todos", []))}


def track_tickets(review, wake, elsewhere):
    """The ticket tracker of one review: read the spec issue's tickets with gh on a timer, off the request path.

    gh runs without LOCK, so no request waits for GitHub. A result for a spec issue that Claude changed
    in the meantime is dropped. wake starts a refresh at once, for example when Claude links a spec issue.
    While elsewhere() names an older server of the review, that server writes the review, so this one skips.
    """
    while True:
        wake.clear()   # before the read: a link that Claude makes during the read starts the next one at once
        try:
            if elsewhere(review):
                wake.wait(TICKETS_EVERY_S)
                continue
            with LOCK:
                linked = load(review).get("tickets")
            if linked:
                result = tickets.fetch(linked["repo"], linked["spec"], GH_TIMEOUT_S)
                with LOCK:
                    state = load(review)
                    tracker = state.get("tickets")
                    if tracker and (tracker["repo"], tracker["spec"]) == (linked["repo"], linked["spec"]):
                        tickets.record(tracker, result, now())
                        if result[1] is None:
                            signoffs.settle(state.get("signoffs"), tracker["pulls"], now())
                        check_stages(review, state)
                        save(review, state)
        except Exception as e:   # noqa: BLE001 — the tracker must outlive one bad refresh
            print(f"The ticket tracker skipped a refresh: {e}", file=sys.stderr, flush=True)
        wake.wait(TICKETS_EVERY_S)


def record_signoff(review, signoff):
    """Write the GitHub comment of a new sign-off, then keep whether it worked. It runs in its own thread, so no
    request waits for GitHub; gh runs without LOCK."""
    error = signoffs.post_comment(signoff, GH_TIMEOUT_S)
    with LOCK:
        state = load(review)
        kept = next((s for s in state.get("signoffs", []) if s["id"] == signoff["id"]), None)
        if kept:
            kept.update(comment="failed" if error else "posted", comment_error=error)
            save(review, state)


HOME_READER = {"role": "leader"}   # the Home shows each review as the review's own leader reads it


def lane_view(name, state, older):
    """One lane of the Home: a review or a tracked batch, as its leader reads it on its own Now tab. It holds
    the leader's link into it and no other link of the review: never Claude's link or an invited person's."""
    leader, batch, flow = role_token(state, "leader"), state.get("batch"), workflow_of(state)
    return {"slug": name, "topic": state["topic"], "round": latest_round(state)["number"],
            "finished": bool(state.get("finished")), "elsewhere": older is not None,
            "link": leader and (f"{older}/?t={leader}" if older else f"/r/{name}/?t={leader}"),
            "path": f"/r/{name}" if leader and not older else None,   # where the Home sends a tick, with the leader's link
            "kind": "batch" if batch else "review",
            "issue": batch and {**batch, "url": tickets.issue_url(batch["repo"], batch["number"])},
            "stages": stages.view(closed_stages(state), flow["step"]), "closed": state.get("closed"),
            "warning": warning_view(state), "status": state.get("status"), "preparing": flow["preparing"],
            "next_name": workflow.next_step(flow["step"]) and workflow.name(workflow.next_step(flow["step"])),
            "todos": todos_page(state)["todos"] if may(HOME_READER, "read_todos", writing_round(state)) else [],
            "tickets": tickets_page(state)}


def empty_final():
    """A final input with no text and no points: what a round has before Claude drafts or the leader writes."""
    return {"summary": "", "text": "", "covers": [], "left_out": []}


def add_point(final, text, comments, source):
    """Add one open left-out point; source is "draft" (Claude wrote it) or "check" (the left-out check found it)."""
    final["left_out"].append({"id": f"l{len(final['left_out']) + 1}", "text": text, "comments": comments,
                              "state": "open", "from": source})


def open_points(final):
    return sum(p["state"] == "open" for p in final["left_out"])


def leader_changed(final):
    """True when the leader edited the text or decided a point, so a new draft would erase their work."""
    return final["text"] != final["summary"] or any(p["state"] != "open" for p in final["left_out"])


def left_out_check(final, comments):
    """Add a left-out point for each comment that the final input does not name yet; return how many.

    It runs when Claude drafts and again when the leader submits, so a comment written after the
    draft is not lost by mistake.
    """
    named = set(final["covers"]) | {c for p in final["left_out"] for c in p["comments"]}
    added = 0
    for comment in comments:
        if comment["id"] not in named:
            add_point(final, f"{comment['author']}: {comment['text']}", [comment["id"]], "check")
            added += 1
    return added


def final_input(final):
    """Exactly the text Claude receives: the leader's text, then each left-out point the leader added."""
    added = [p["text"] for p in final["left_out"] if p["state"] == "added"]
    parts = [final["text"].strip()]
    if added:
        parts.append("Points added from the left-out list:\n" + "\n".join(f"- {t}" for t in added))
    return "\n\n".join(part for part in parts if part)


def final_view(round_):
    """What the leader and Claude read of the final input of a round, with its preview."""
    final = round_.get("final") or empty_final()
    return {"round": round_["number"], "started": "final" in round_, **final, "open": open_points(final),
            "preview": final_input(final), "submitted": bool(round_.get("submitted"))}


def give_statuses(state, round_):
    """After a submit with a final input: mark each comment of the round "included" or "not_included"."""
    final = round_["final"]
    included = set(final["covers"]) | {c for p in final["left_out"] if p["state"] == "added" for c in p["comments"]}
    for comment in round_comments(state, round_["number"]):
        comment["status"] = "included" if comment["id"] in included else "not_included"


class Handler(BaseHTTPRequestHandler):
    project = None   # the project folder; each request sets self.review to the folder of the review it is in
    review = None
    trackers = {}    # review folder -> the event that makes its ticket tracker refresh at once
    seen = {}   # (review folder, link id) -> time.monotonic() of the last "the page is open"; kept in memory only
    older = {}  # review folder -> (time.monotonic() of the check, the URL of an older server of it, or None)
    shared = threading.Lock()   # guards the three dicts above, apart from LOCK, so no request waits on a check

    def log_message(self, fmt, *args):
        pass

    @classmethod
    def elsewhere(cls, review):
        """The URL of a server of an older version that still serves this review alone, or None. The check
        runs at most every OLDER_SERVER_CHECK_S seconds for a review, and never under LOCK."""
        with cls.shared:
            checked = cls.older.get(review)
        if checked and time.monotonic() - checked[0] < OLDER_SERVER_CHECK_S:
            return checked[1]
        with LOCK:
            state = load(review)
        url = project.older_server(review, state["topic"], role_token(state, "claude"))
        with cls.shared:
            cls.older[review] = (time.monotonic(), url)
        return url

    @classmethod
    def track(cls, review):
        """Start the ticket tracker of a review once, when the server first meets the review."""
        with cls.shared:
            if review in cls.trackers:
                return
            cls.trackers[review] = threading.Event()
        threading.Thread(target=track_tickets, args=(review, cls.trackers[review], cls.elsewhere), daemon=True).start()

    def enter(self, name, query):
        """Make the review with this route name the one this request is in. Return True, or send why not."""
        review = project.review_folder(self.project, name)
        if review is None:
            self.send(404, "Not found.")
            return False
        self.review = review
        url = self.elsewhere(review)
        if url is not None:
            if self.person(query) is None:
                self.send(403, "This link is not valid.")
            else:
                self.send(409, f"This review is still served by its own server at {url}. Open it there, "
                               "or stop that server and reload this page.")
            return False
        self.track(review)
        return True

    def route(self, url):
        """For a path inside a review (/r/<name>/...): enter the review and return the url with the path in the
        review. None: the path is outside every review (the Home's). False: the review refused it, and the
        refusal is sent; the caller sends nothing more."""
        match = project.ROUTE.fullmatch(url.path)
        if match is None:
            return None
        if not self.enter(match.group(1), parse_qs(url.query)):
            return False
        return url._replace(path=match.group(2) or "/")

    def home_person(self, token):
        """Who a link at the root is: the Home's leader {"role": "home"}, a person of one review of the
        project with "review" set to the review's route name, or None. Each token is compared in constant time."""
        if not token or not token.isascii():
            return None
        if secrets.compare_digest(project.leader_token(self.project), token):
            return {"name": "Leader", "role": "home"}
        for name in project.reviews(self.project):
            with LOCK:
                people = load(os.path.join(self.project, name))["people"]
            if any(secrets.compare_digest(p["token"], token) for p in people):
                person = link_owner(people, token)   # None for a revoked link
                return person and {**person, "review": name}
        return None

    def get_home(self, url):
        """The Home of the project at /, and its data. A review's link at / goes on to its own review."""
        if url.path not in ("/", "/api/home"):
            return self.send(404, "Not found.")
        token = (parse_qs(url.query).get("t") or [""])[0]
        person = self.home_person(token)
        if person is None:
            return self.send(403, "This link is not valid.")
        if url.path == "/" and person["role"] != "home":   # a link from before the Home, or an invited link
            return self.redirect(f"/r/{person['review']}/?t={quote(token, safe='')}")
        if not self.allowed(person, "read_home"):
            return None
        if url.path == "/":
            with open(os.path.join(PAGE_DIR, "home.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        return self.send(200, json.dumps(self.home_view()), "application/json")

    def home_view(self):
        """What the Home shows: one lane for each review and tracked batch of the project (see lane_view). A
        review that an older server still serves links to that server. A batch that Claude added since the
        server started gets its ticket tracker here."""
        shown, name_of_project = [], os.path.basename(self.project)
        for name in project.reviews(self.project):
            review = os.path.join(self.project, name)
            older = self.elsewhere(review)
            if older is None:
                self.track(review)
            with LOCK:
                state = load(review)
            name_of_project = project_of(review, state)
            shown.append(lane_view(name, state, older))
        return {"project": name_of_project, "reviews": shown}

    def redirect(self, location):
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")   # the URL holds the secret link
        self.send_header("Content-Length", "0")
        self.end_headers()

    def person(self, query):
        token = (query.get("t") or [""])[0]
        with LOCK:
            people = load(self.review)["people"]
        return link_owner(people, token)

    def allowed(self, person, action, state=None):
        """True when the person may do the action; otherwise send the refusal and return False.

        A write that the round's state limits (ROUND_WRITES) needs the review state, read under LOCK.
        """
        if action in ROUND_WRITES and state is None:
            raise ValueError(f"{action!r} needs the review state")
        message = refusal(person, action, writing_round(state) if state else {})
        if message is None:
            return True
        self.send(403, message)
        return False

    def send(self, code, body, ctype="text/plain; charset=utf-8", policy="default-src 'self'"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", policy)
        self.send_header("Referrer-Policy", "no-referrer")   # the URL holds the secret link
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path in STATIC:
            return self.send_static(url.path)
        inside = self.route(url)
        if inside is None:
            return self.get_home(url)
        return inside and self.get_review(inside)

    def send_static(self, path):
        """Page code, styles, the icon and the font: they hold no review data, so they need no link. The pages
        load them from the root; a review's path serves them too."""
        name, ctype, *policy = STATIC[path]
        with open(os.path.join(PAGE_DIR, name), "rb") as f:
            return self.send(200, f.read(), ctype, *policy)

    def get_review(self, url):
        """A GET inside the review: its page, its data and its mockups. url.path is the path in the review."""
        query = parse_qs(url.query)
        if url.path in STATIC:
            return self.send_static(url.path)
        if url.path.startswith("/mockups/"):
            return self.send_mockup(url)
        person = self.person(query)
        if person is None:
            return self.send(403, "This link is not valid.")
        if not self.allowed(person, "read"):
            return None
        if url.path == "/api/state":
            with LOCK:
                state = load(self.review)
            latest = latest_round(state)
            writing = writing_round(state)
            return self.send(200, json.dumps({"topic": state["topic"], "project": project_of(self.review, state),
                                              **round_state(latest),
                                              "blocks": with_drawings(latest["blocks"], "d-"),
                                              "changes": latest.get("changes", []),
                                              "new": new_blocks(state),
                                              "updated": latest.get("updated", []),
                                              "me": {"name": person["name"], "role": person["role"]},
                                              "done": is_done(person, latest),
                                              "by": link_id(person),
                                              "finished": bool(state.get("finished")),
                                              "closed": state.get("closed"),
                                              "can": sorted(a for a in PERMISSIONS if may(person, a, writing)),
                                              **({"next_round": next_round_state(latest)}
                                                 if may(person, "keep_state", latest) else {})}),
                             "application/json")
        if url.path == "/api/events":
            if not self.allowed(person, "read_events"):
                return None
            try:
                after = int((query.get("after") or ["0"])[0])
            except ValueError:
                return self.send(400, "\"after\" must be a whole number: the last event number you have seen.")
            with LOCK:
                events = read_events(self.review)
            return self.send(200, json.dumps({"events": [e for e in events if e["n"] > after]}),
                             "application/json")
        if url.path == "/api/comments":
            with LOCK:
                comments = with_thread_state(visible_comments(load(self.review), person))
            return self.send(200, json.dumps({"comments": comments}), "application/json")
        if url.path == "/api/answers":
            with LOCK:
                state = load(self.review)
            return self.send(200, json.dumps({"answers": current_answers(state)}), "application/json")
        if url.path == "/api/notes":
            with LOCK:
                notes = notes_view(load(self.review))
            return self.send(200, json.dumps(notes), "application/json")
        if url.path == "/api/votes":
            with LOCK:
                votes = visible_votes(load(self.review), person)
            return self.send(200, json.dumps({"votes": votes}), "application/json")
        if url.path == "/api/activity":
            if not self.allowed(person, "read_activity"):
                return None
            with LOCK:
                state = load(self.review)
            return self.send(200, json.dumps(self.activity(state)), "application/json")
        if url.path == "/api/invites":
            if not self.allowed(person, "invite"):
                return None
            with LOCK:
                state = load(self.review)
            return self.send(200, json.dumps({"invites": invited_people(state)}), "application/json")
        if url.path == "/api/final":
            if not self.allowed(person, "read_final"):
                return None
            with LOCK:
                state = load(self.review)
            return self.send(200, json.dumps(final_view(latest_round(state))), "application/json")
        if url.path == "/api/chat":
            if not self.allowed(person, "chat"):
                return None
            with LOCK:
                state = load(self.review)
            return self.send(200, json.dumps({"messages": chat_view(state.get("chat", []))}), "application/json")
        if url.path == "/api/workflow":
            with LOCK:
                state = load(self.review)
            return self.send(200, json.dumps(workflow_page(state)), "application/json")
        if url.path == "/api/tickets":
            with LOCK:
                state = load(self.review)
            return self.send(200, json.dumps(tickets_page(state)), "application/json")
        if url.path == "/api/pictures":
            with LOCK:
                state = load(self.review)
            return self.send(200, json.dumps(pictures_view(state)), "application/json")
        if url.path == "/api/todos":
            if not self.allowed(person, "read_todos"):
                return None
            with LOCK:
                state = load(self.review)
            return self.send(200, json.dumps(todos_page(state)), "application/json")
        if url.path == "/api/signoffs":
            if not self.allowed(person, "read_signoffs"):
                return None
            with LOCK:
                state = load(self.review)
            return self.send(200, json.dumps(signoffs_page(state)), "application/json")
        if url.path == "/":
            with open(os.path.join(PAGE_DIR, "index.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        return self.send(404, "Not found.")


    def send_mockup(self, url):
        """A mockup or its screenshot, on its own route and in the locked frame (ADR-0008). The route takes
        no link and sends nothing but the stored file: a mockup must never see a secret link or review data."""
        if url.query or "?" in self.path:
            return self.send(400, "A mockup route takes no link and no query.")
        found = mockups.read(self.review, url.path)
        if found is None:
            return self.send(404, "Not found.")
        data, ctype, policy = found
        return self.send(200, data, ctype, policy)

    def do_POST(self):
        inside = self.route(urlparse(self.path))
        if inside is None:
            return self.send(404, "Not found.")   # the Home takes no writes
        return inside and self.post_review(inside)

    def post_review(self, url):
        """A POST inside the review. url.path is the path in the review."""
        person = self.person(parse_qs(url.query))
        if person is None:
            return self.send(403, "This link is not valid.")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self.send(400, "The Content-Length header is not a number.")
        # Only Claude sends mockups, and a mockup with its screenshot is larger than a round.
        limit = (mockups.MAX_UPLOAD if url.path == "/api/pictures" and may(person, "publish_mockup", {})
                 else MAX_BODY)
        if length > limit:
            self.close_connection = True
            return self.send(413, f"The request body is larger than {limit} bytes.")
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self.send(400, "The request body is not valid JSON.")
        if not isinstance(payload, dict):
            return self.send(400, "The request body must be a JSON object.")
        if url.path == "/api/rounds":
            if not self.allowed(person, "publish"):
                return None
            blocks = payload.get("blocks")
            changes = payload.get("changes", [])
            problem = round_problem(blocks) or changes_problem(changes)
            if problem:
                return self.send(400, problem)
            with LOCK:
                state = load(self.review)
                problem = ended_problem(state) or batch_problem(state)
                if problem:
                    return self.send(409, problem)
                number = len(state["rounds"]) + 1
                start = next_round_state(latest_round(state))
                state["rounds"].append({"number": number, "blocks": blocks, "changes": changes, **start})
                save(self.review, state)
            return self.send(201, json.dumps({"round": number, **start}), "application/json")
        if url.path == "/api/submit":
            return self.submit(person, payload)
        if url.path == "/api/round":
            return self.set_round_state(person, payload)
        if url.path == "/api/round/next":
            return self.set_next_round_state(person, payload)
        if url.path == "/api/comments":
            return self.add_comment(person, payload)
        if url.path == "/api/asks":
            return self.add_comment(person, payload, "ask")
        if url.path == "/api/show-me":
            return self.show_me(person, payload)
        if url.path == "/api/pictures":
            if "mockups" in payload:
                return self.publish_mockups(person, payload)
            return self.attach_diagram(person, payload)
        if url.path == "/api/answers":
            return self.pick(person, payload)
        if url.path == "/api/votes":
            return self.vote(person, payload)
        if url.path == "/api/notes/replies":
            return self.reply_note(person, payload)
        if url.path == "/api/done":
            return self.mark_done(person, payload)
        if url.path == "/api/presence":
            if not self.allowed(person, "presence"):
                return None
            with Handler.shared:
                Handler.seen[(self.review, link_id(person))] = time.monotonic()
            return self.send(200, json.dumps({"present": True}), "application/json")
        if url.path == "/api/invites":
            return self.add_invite(person, payload)
        if url.path == "/api/final/draft":
            return self.draft_final(person, payload)
        if url.path == "/api/final":
            return self.edit_final(person, payload)
        if url.path == "/api/chat":
            return self.add_chat(person, payload)
        if url.path == "/api/workflow":
            return self.set_workflow(person, payload)
        if url.path == "/api/workflow/prepare":
            return self.prepare_step(person, payload)
        if url.path == "/api/workflow/ready":
            return self.step_ready(person, payload)
        if url.path == "/api/tickets":
            return self.link_tickets(person, payload)
        if url.path == "/api/tickets/estimate":
            return self.estimate_ticket(person, payload)
        if url.path == "/api/status":
            return self.set_status(person, payload)
        if url.path == "/api/finish":
            return self.finish_review(person, payload)
        if url.path == "/api/workflow/stop":
            return self.stop_waiting(person, payload)
        if url.path == "/api/stages/close":
            return self.close_stage(person, payload)
        if url.path == "/api/stages/reopen":
            return self.reopen_stage(person, payload)
        if url.path == "/api/review/close":
            return self.close_review(person, payload)
        if url.path == "/api/review/reopen":
            return self.reopen_review(person)
        if url.path == "/api/todos":
            return self.add_todo(person, payload)
        if url.path == "/api/signoffs":
            return self.sign_off(person, payload)
        match = re.fullmatch(r"/api/todos/([^/]+)/(clear|tick)", url.path)
        if match:
            return self.end_todo(person, unquote(match.group(1)), match.group(2))
        match = re.fullmatch(r"/api/chat/([^/]+)/apply", url.path)
        if match:
            return self.apply_proposal(person, unquote(match.group(1)))
        match = re.fullmatch(r"/api/final/left-out/([^/]+)", url.path)
        if match:
            return self.decide_left_out(person, unquote(match.group(1)), payload)
        match = re.fullmatch(r"/api/comments/([^/]+)/replies", url.path)
        if match:
            return self.add_reply(person, unquote(match.group(1)), payload)
        match = re.fullmatch(r"/api/show-me/([^/]+)/dismiss", url.path)
        if match:
            return self.dismiss_show_me(person, unquote(match.group(1)))
        match = re.fullmatch(r"/api/asks/([^/]+)/clarify", url.path)
        if match:
            return self.clarify(person, unquote(match.group(1)), payload)
        match = re.fullmatch(r"/api/invites/([^/]+)/revoke", url.path)
        if match:
            return self.revoke(person, unquote(match.group(1)))
        return self.send(404, "Not found.")

    def submit(self, person, payload):
        """The leader sends the round they read to Claude: record it and wake Claude through the event log."""
        if not self.allowed(person, "submit"):
            return None
        number = payload.get("round")
        if not isinstance(number, int) or isinstance(number, bool):
            return self.send(400, "A submit needs the \"round\" number that the leader read.")
        with LOCK:
            state = load(self.review)
            if not state["rounds"]:
                return self.send(409, "There is no round to submit yet.")
            problem = ended_problem(state)
            if problem:
                return self.send(409, problem)
            latest = latest_round(state)
            if number != latest["number"]:
                return self.send(409, f"Claude published round {latest['number']} after round {number}. "
                                      "Reload the page and read it before you submit.")
            if latest.get("submitted"):
                return self.send(409, f"Round {latest['number']} is already submitted. "
                                      "Claude answers it in the next round.")
            event = {"type": "submit", "round": latest["number"]}
            final = latest.get("final")
            if final:
                found = left_out_check(final, round_comments(state, latest["number"]))
                if found:
                    save(self.review, state)
                    return self.send(409, f"The left-out check found {found} new comment(s) that your input "
                                          f"does not cover. Add or dismiss the {found} new left-out point(s), "
                                          "then submit again.")
                still_open = open_points(final)
                if still_open:
                    return self.send(409, f"Decide each left-out point first: {still_open} still open. "
                                          "Add it to your input or dismiss it.")
                event["input"] = final_input(final)
                give_statuses(state, latest)
            latest["submitted"] = True
            # The notes of this round's picks, kept with the round: Claude replies to them after the
            # submit, and a new pick in the next round must not change what Claude replies to.
            latest["notes"] = [{"question": a["question"], "option": a["option"], "author": a["author"],
                                "note": a["note"]}
                               for a in current_answers(state) if a["round"] == latest["number"] and a.get("note")]
            save(self.review, state)
            event = append_event(self.review, event)
        return self.send(201, json.dumps(event), "application/json")

    def add_chat(self, person, payload):
        """One chat message. A message from the leader adds a line to the event log, which wakes Claude.

        Claude's answer may hold a proposal: new text for the presentation of some blocks of the round.
        """
        if not self.allowed(person, "chat"):
            return None
        if "proposal" in payload and not self.allowed(person, "propose"):
            return None
        if "improve" in payload and not self.allowed(person, "improve_diagram"):
            return None
        if not filled(payload.get("text")):
            return self.send(400, "A chat message needs a non-empty \"text\".")
        with LOCK:
            state = load(self.review)
            latest = latest_round(state)
            chat = state.setdefault("chat", [])
            message = {"id": f"m{len(chat) + 1}", "author": person["name"], "role": person["role"],
                       "round": latest["number"], "text": payload["text"].strip(), "at": now()}
            if "proposal" in payload:
                problem = proposal_problem(payload["proposal"], latest)
                if problem:
                    return self.send(400, problem)
                blocks = [{key: value.strip() if key != "id" else value for key, value in change.items()}
                          for change in payload["proposal"]["blocks"]]
                message["proposal"] = {"round": latest["number"], "blocks": blocks, "applied": False}
            if "improve" in payload:   # "Improve this diagram": a chat request that names the diagram
                problem = improve_problem(latest, payload["improve"])
                if problem:
                    return self.send(400, problem)
                message["improve"] = payload["improve"]
            chat.append(message)
            save(self.review, state)
            if person["role"] in CHAT_WAKES:
                event = {"type": "chat", "round": message["round"], "message": message["id"], "text": message["text"]}
                if "improve" in message:
                    event["improve"] = message["improve"]
                append_event(self.review, event)
        return self.send(201, json.dumps(message), "application/json")

    def set_workflow(self, person, payload):
        """Claude sets the current step of the flow and the checklist for the next step. A new step ends
        the working state and drops the command of the step before; the same step keeps them."""
        if not self.allowed(person, "set_workflow"):
            return None
        problem = workflow.set_problem(payload)
        if problem:
            return self.send(400, problem)
        with LOCK:
            state = load(self.review)
            flow = workflow_of(state)
            problem = stages.closed_step_problem(closed_stages(state), payload["step"])
            if problem:
                return self.send(409, problem)
            workflow.move(flow, payload["step"])
            settle_warning(state)
            flow.update(checklist=[{"text": line["text"].strip(), "done": line["done"]}
                                   for line in payload.get("checklist", [])])
            save(self.review, state)
        return self.send(200, json.dumps(flow_view(state)), "application/json")

    def close_stage(self, person, payload):
        """Claude closes a stage with its result and a focus line; a closed stage may close again with a new
        result. When the current stage closes, the next open stage becomes current. When the last open stage
        closes, the review closes with the same result."""
        if not self.allowed(person, "close_stage"):
            return None
        problem = stages.stage_problem(payload.get("stage")) or stages.close_problem(payload)
        if problem:
            return self.send(400, problem)
        with LOCK:
            state = load(self.review)
            closed = closed_stages(state)
            closed[payload["stage"]] = stages.record(payload, now())
            flow = workflow_of(state)
            workflow.move(flow, stages.after_close(closed, flow["step"]))
            review = state.get("closed")
            if stages.all_closed(closed) and (review is None or review["stage"] == payload["stage"]):
                state["closed"] = {**closed[payload["stage"]], "stage": payload["stage"]}   # a second close corrects it
            settle_warning(state)
            save(self.review, state)
            shown = workflow_page(state)
        return self.send(200, json.dumps(shown), "application/json")

    def reopen_stage(self, person, payload):
        """Claude or the leader reopens a closed stage, and a closed review opens again."""
        if not self.allowed(person, "reopen"):
            return None
        stage = payload.get("stage")
        problem = stages.stage_problem(stage)
        if problem:
            return self.send(400, problem)
        with LOCK:
            state = load(self.review)
            if stage not in closed_stages(state):
                return self.send(409, f"The stage {stage} is not closed.")
            shown = self.reopen(person, state, stage)
        return self.send(200, json.dumps(shown), "application/json")

    def close_review(self, person, payload):
        """Claude closes the review with its result and a focus line. Everyone still reads it; nobody writes."""
        if not self.allowed(person, "close_review"):
            return None
        problem = stages.close_problem(payload)
        if problem:
            return self.send(400, problem)
        with LOCK:
            state = load(self.review)
            # A review that the close of a stage closed keeps that stage, so a reopen opens the stage again.
            state["closed"] = {**stages.record(payload, now()), "stage": (state.get("closed") or {}).get("stage")}
            settle_warning(state)
            save(self.review, state)
            shown = workflow_page(state)
        return self.send(200, json.dumps(shown), "application/json")

    def reopen_review(self, person):
        """Claude or the leader reopens a closed review. When the close of a stage closed it, that stage
        opens again too."""
        if not self.allowed(person, "reopen"):
            return None
        with LOCK:
            state = load(self.review)
            if not state.get("closed"):
                return self.send(409, "The review is not closed.")
            shown = self.reopen(person, state, state["closed"]["stage"])
        return self.send(200, json.dumps(shown), "application/json")

    def reopen(self, person, state, stage):
        """Open the stage (None: no stage) and the review; the leader's reopen adds a line to the event log,
        so it wakes Claude. Call it under LOCK; return the workflow page."""
        closed = closed_stages(state)
        closed.pop(stage, None)
        flow = workflow_of(state)
        if stage and stages.current(closed, flow["step"]) is None:   # every other stage is closed too
            workflow.move(flow, stages.STEP_OF[stage])
        state.pop("closed", None)
        settle_warning(state)
        save(self.review, state)
        if person["role"] in REOPEN_WAKES:
            append_event(self.review, {"type": "reopen", "stage": stage})
        return workflow_page(state)

    def add_todo(self, person, payload):
        """Claude adds a to-do that only it knows, for the leader's "Your turn"."""
        if not self.allowed(person, "add_todo"):
            return None
        problem = todos.add_problem(payload)
        if problem:
            return self.send(400, problem)
        with LOCK:
            state = load(self.review)
            added = state.setdefault("todos", [])
            if len(added) >= todos.MAX_TODOS:
                return self.send(409, f"There are already {todos.MAX_TODOS} open to-dos. Clear the ones that are done.")
            number = state.get("todo_next", 1)   # a counter, so an id never comes back
            state["todo_next"] = number + 1
            todo = todos.record(payload, f"t{number}", now())
            added.append(todo)
            save(self.review, state)
        return self.send(201, json.dumps({**todo, "found": False}), "application/json")

    def end_todo(self, person, todo_id, how):
        """Claude clears an added to-do, or the leader ticks it; the leader's tick adds a line to the event
        log, so it wakes Claude. A found to-do ends only when its fact changes."""
        if not self.allowed(person, "clear_todo" if how == "clear" else "tick_todo"):
            return None
        with LOCK:
            state = load(self.review)
            added = state.get("todos", [])
            todo = next((t for t in added if t["id"] == todo_id), None)
            if todo is None:
                return self.send(404, f"There is no added to-do {todo_id!r}. "
                                      "A found to-do leaves by itself when its fact changes.")
            added.remove(todo)
            save(self.review, state)
            if how == "tick":
                append_event(self.review, {"type": "todo_done", "todo": todo["id"], "kind": todo["kind"],
                                           "text": todo["text"]})
            shown = todos_page(state)
        return self.send(200, json.dumps(shown), "application/json")

    def sign_off(self, person, payload):
        """The leader signs off a pull request at the head commit they read, while every check is green. The
        sign-off wakes Claude through the event log; then the server records it on GitHub, off the request path."""
        if not self.allowed(person, "sign_off"):
            return None
        problem = signoffs.sign_problem(payload)
        if problem:
            return self.send(400, problem)
        with LOCK:
            state = load(self.review)
            made = state.setdefault("signoffs", [])
            request = next((r for r in signoffs_page(state)["requests"]
                            if (r["repo"], r["pr"]) == (payload["repo"], payload["pr"])), None)
            problem = signoffs.refusal(request, payload, made)
            if problem:
                return self.send(409, problem)
            number = state.get("signoff_next", 1)   # a counter, so an id never comes back
            state["signoff_next"] = number + 1
            signoff = signoffs.record(request, person["name"], f"so{number}", now())
            made.append(signoff)
            save(self.review, state)
            append_event(self.review, {"type": "signoff", "signoff": signoff["id"], "repo": signoff["repo"],
                                       "pr": signoff["pr"], "commit": signoff["commit"], "kind": signoff["kind"],
                                       "url": signoff["url"]})
        threading.Thread(target=record_signoff, args=(self.review, signoff), daemon=True).start()
        return self.send(201, json.dumps(signoff), "application/json")

    def prepare_step(self, person, payload):
        """The leader asks Claude to prepare the next step: a line in the event log wakes Claude, and the
        page shows that Claude is working until Claude says the step is ready."""
        if not self.allowed(person, "prepare_step"):
            return None
        if payload.get("step") not in workflow.STEP_IDS:
            return self.send(400, "\"Prepare the next step\" needs the \"step\" that the leader read.")
        with LOCK:
            state = load(self.review)
            flow = workflow_of(state)
            problem = workflow.stale_problem(flow, payload["step"]) or workflow.last_step_problem(flow)
            if problem:
                return self.send(409, problem)
            following = workflow.next_step(flow["step"])
            if flow["preparing"]:
                return self.send(409, f"Claude is already preparing {workflow.name(following)}.")
            flow.update(preparing=True, ready=None)
            save(self.review, state)
            event = append_event(self.review, {"type": "prepare", "step": flow["step"], "next": following})
        return self.send(201, json.dumps(event), "application/json")

    def step_ready(self, person, payload):
        """Claude says that the next step is ready, with the exact command the leader types to start it."""
        if not self.allowed(person, "set_workflow"):
            return None
        problem = workflow.ready_problem(payload)
        if problem:
            return self.send(400, problem)
        with LOCK:
            state = load(self.review)
            flow = workflow_of(state)
            problem = workflow.last_step_problem(flow)
            if problem:
                return self.send(409, problem)
            ready = {"step": workflow.next_step(flow["step"]), "command": payload["command"].strip()}
            if "note" in payload:
                ready["note"] = payload["note"].strip()
            flow.update(preparing=False, ready=ready)
            save(self.review, state)
        return self.send(200, json.dumps(flow_view(state)), "application/json")

    def stop_waiting(self, person, payload):
        """The leader stops waiting for Claude to prepare the next step, for example when the Claude session
        ended. The working state ends, and the leader can ask again."""
        if not self.allowed(person, "prepare_step"):
            return None
        if payload.get("step") not in workflow.STEP_IDS:
            return self.send(400, "\"Stop waiting\" needs the \"step\" that the leader read.")
        with LOCK:
            state = load(self.review)
            flow = workflow_of(state)
            problem = workflow.stale_problem(flow, payload["step"])
            if problem:
                return self.send(409, problem)
            if not flow["preparing"]:
                return self.send(409, "Claude is not preparing the next step now.")
            flow["preparing"] = False
            save(self.review, state)
        return self.send(200, json.dumps(flow_view(state)), "application/json")

    def link_tickets(self, person, payload):
        """Claude names the spec issue whose sub-issues the Workflow tab lists. The tracker reads them at once."""
        if not self.allowed(person, "link_tickets"):
            return None
        problem = tickets.link_problem(payload)
        if problem:
            return self.send(400, problem)
        with LOCK:
            state = load(self.review)
            state["tickets"] = tickets.link(state.get("tickets"), payload["repo"], payload["spec"])
            settle_warning(state)
            save(self.review, state)
            shown = tickets_page(state)
        self.trackers[self.review].set()
        return self.send(200, json.dumps(shown), "application/json")

    def estimate_ticket(self, person, payload):
        """Claude sets when a ticket should be done, or clears it with "at": null. It is kept apart from the
        list that the tracker reads from GitHub, so every refresh keeps it."""
        if not self.allowed(person, "estimate_tickets"):
            return None
        problem = tickets.estimate_problem(payload)
        if problem:
            return self.send(400, problem)
        key = tickets.estimate_key(payload["repo"], payload["ticket"])
        with LOCK:
            state = load(self.review)
            estimates = state.setdefault("estimates", {})
            if payload.get("at") is None:
                estimates.pop(key, None)
            else:
                estimates[key] = tickets.utc(payload["at"])
            save(self.review, state)
            shown = tickets_page(state)
        return self.send(200, json.dumps(shown), "application/json")

    def set_status(self, person, payload):
        """Claude's status in the top bar: Waiting for you (a reason and maybe a link), Working, or none."""
        if not self.allowed(person, "set_status"):
            return None
        problem = workflow.status_problem(payload)
        if problem:
            return self.send(400, problem)
        with LOCK:
            state = load(self.review)
            state["status"] = workflow.status(payload, now())
            save(self.review, state)
        return self.send(200, json.dumps(state["status"]), "application/json")

    def finish_review(self, person, payload):
        """Claude ends the review after it wrote the spec issue: the review keeps the issue, takes no new
        writes, and the workflow bar shows the command for the tickets. The page reads it all; gh does not run here."""
        if not self.allowed(person, "finish"):
            return None
        problem = tickets.link_problem(payload)
        if not problem and not workflow.one_line(payload.get("title")):
            problem = f"\"title\" must be the one-line title of the spec issue, at most {workflow.MAX_LINE} characters."
        if problem:
            return self.send(400, problem)
        with LOCK:
            state = load(self.review)
            if not state["rounds"]:
                return self.send(409, "There is no round yet. Publish the document before you finish the review.")
            if state.get("finished"):
                return self.send(409, already_finished(finished_view(state)))
            state["finished"] = {"repo": payload["repo"], "spec": payload["spec"],
                                 "title": payload["title"].strip(), "at": now()}
            latest_round(state)["finished"] = True
            workflow.finish(workflow_of(state), payload["spec"])
            save(self.review, state)
            shown = workflow_page(state)
        return self.send(200, json.dumps(shown), "application/json")

    def apply_proposal(self, person, message_id):
        """The leader applies a change that Claude proposed: the latest round shows the new text, marked
        "updated". It stays the same round; answers and decisions change only in a round."""
        if not self.allowed(person, "apply"):
            return None
        with LOCK:
            state = load(self.review)
            message = next((m for m in state.get("chat", []) if m["id"] == message_id), None)
            if message is None:
                return self.send(404, f"There is no chat message {message_id!r}.")
            proposal = message.get("proposal")
            if proposal is None:
                return self.send(400, f"Chat message {message_id!r} proposes no change.")
            if proposal["applied"]:
                return self.send(409, f"The change of chat message {message_id!r} is already applied.")
            problem = stale_round(state, proposal["round"])
            if problem:
                return self.send(409, problem)
            latest = latest_round(state)
            blocks = {b["id"]: b for b in walk(latest["blocks"])}
            published = latest.setdefault("published", {})
            for change in proposal["blocks"]:
                block = blocks[change["id"]]
                published.setdefault(block["id"], own_content(block))
                if any(kind in change for kind in DRAWINGS):   # a new drawing replaces the old one, of either kind
                    for kind in DRAWINGS:
                        block.pop(kind, None)
                block.update({key: value for key, value in change.items() if key != "id"})
            changed = [change["id"] for change in proposal["blocks"]]
            updated = latest.setdefault("updated", [])
            updated += [i for i in changed if i not in updated]
            proposal["applied"] = True
            save(self.review, state)
            append_event(self.review, {"type": "apply", "round": latest["number"], "message": message_id,
                                       "blocks": changed})
        return self.send(200, json.dumps(message), "application/json")

    def open_final_round(self, person, action, payload):
        """Check a change to the final input of the latest round. Call it under LOCK.

        Return (state, round) when the change may go ahead; otherwise send the refusal and return (None, None).
        """
        if not self.allowed(person, action):
            return None, None
        number = round_number(payload)
        if number is None:
            self.send(400, "A change to the final input needs the \"round\" number that you read.")
            return None, None
        state = load(self.review)
        problem = stale_round(state, number)
        if problem:
            self.send(409, problem)
            return None, None
        return state, latest_round(state)

    def draft_final(self, person, payload):
        """Claude writes the summary draft and the left-out list; the draft starts the leader's text.

        A new draft replaces the one before. When the leader already edited the text or decided a point,
        the draft must say "replace": true, so the leader's work is not erased by mistake.
        """
        with LOCK:
            state, latest = self.open_final_round(person, "draft_final", payload)
            if state is None:
                return None
            comments = round_comments(state, latest["number"])
            problem = draft_problem(payload, {c["id"] for c in comments})
            if problem:
                return self.send(400, problem)
            if latest.get("final") and leader_changed(latest["final"]) and payload.get("replace") is not True:
                return self.send(409, "The leader already edited the final input or decided a left-out point. "
                                      "Draft again only when the leader asks, with \"replace\": true.")
            summary = payload["summary"].strip()
            final = {**empty_final(), "summary": summary, "text": summary, "covers": list(payload.get("covers", []))}
            for point in payload.get("left_out", []):
                add_point(final, point["text"].strip(), list(point.get("comments", [])), "draft")
            left_out_check(final, comments)
            latest["final"] = final
            save(self.review, state)
        return self.send(200, json.dumps(final_view(latest)), "application/json")

    def edit_final(self, person, payload):
        """The leader edits the text of the final input. Without a draft, this starts the final input."""
        if not isinstance(payload.get("text"), str):
            return self.send(400, "An edit of the final input needs its \"text\".")
        with LOCK:
            state, latest = self.open_final_round(person, "edit_final", payload)
            if state is None:
                return None
            latest.setdefault("final", empty_final())
            latest["final"]["text"] = payload["text"]
            save(self.review, state)
        return self.send(200, json.dumps(final_view(latest)), "application/json")

    def decide_left_out(self, person, point_id, payload):
        """The leader adds one left-out point to the final input, dismisses it, or makes it open again."""
        if payload.get("state") not in LEFT_OUT_STATES:
            return self.send(400, f"\"state\" must be one of: {', '.join(LEFT_OUT_STATES)}.")
        with LOCK:
            state, latest = self.open_final_round(person, "edit_final", payload)
            if state is None:
                return None
            point = next((p for p in (latest.get("final") or {}).get("left_out", []) if p["id"] == point_id), None)
            if point is None:
                return self.send(404, f"There is no left-out point {point_id!r}.")
            point["state"] = payload["state"]
            save(self.review, state)
        return self.send(200, json.dumps(final_view(latest)), "application/json")

    def set_round_state(self, person, payload):
        """The leader closes or reopens comments, or makes the round blind or lifts it, for the round they read."""
        changes, problem = state_change(payload)
        if problem:
            return self.send(400, problem)
        if "comments" in changes and not self.allowed(person, "close_comments"):
            return None
        if "blind" in changes and not self.allowed(person, "blind"):
            return None
        number = round_number(payload)
        if number is None:
            return self.send(400, "A change of the round state needs the \"round\" number that the leader read.")
        with LOCK:
            state = load(self.review)
            problem = ended_problem(state) or stale_round(state, number, after_submit=True)
            if problem:
                return self.send(409, problem)
            latest = latest_round(state)
            if latest.get("submitted"):
                return self.send(409, f"Round {latest['number']} is submitted. "
                                      "Change the state of the next round when Claude publishes it.")
            latest.update(changes)
            save(self.review, state)
        return self.send(200, json.dumps(round_state(latest)), "application/json")

    def set_next_round_state(self, person, payload):
        """The leader chooses the state that the next round starts in: comments kept closed, the round kept blind.
        The choice belongs to the round the leader read, also after its submit; the next publish applies it."""
        if not self.allowed(person, "keep_state"):
            return None
        changes, problem = state_change(payload)
        if problem:
            return self.send(400, problem)
        number = round_number(payload)
        if number is None:
            return self.send(400, "A choice for the next round needs the \"round\" number that the leader read.")
        with LOCK:
            state = load(self.review)
            problem = ended_problem(state) or stale_round(state, number, after_submit=True)
            if problem:
                return self.send(409, problem)
            latest = latest_round(state)
            latest["next_round"] = {**next_round_state(latest), **changes}
            save(self.review, state)
        return self.send(200, json.dumps({**round_state(latest), "next_round": next_round_state(latest)}),
                         "application/json")

    def add_invite(self, person, payload):
        """The leader invites one named person: a new secret link that acts under that name."""
        if not self.allowed(person, "invite"):
            return None
        name = payload.get("name")
        problem = name_problem(name)
        if problem:
            return self.send(400, problem)
        name = name.strip()
        with LOCK:
            state = load(self.review)
            # Each comment must name one person, so two people with a link never share a name.
            if any(p["name"].casefold() == name.casefold() for p in state["people"] if not p.get("revoked")):
                return self.send(409, f"{name!r} already has a link. Give this person a different name.")
            invited = {"id": f"i{len(invited_people(state)) + 1}", "name": name, "role": "invited",
                     "token": secrets.token_urlsafe(18), "revoked": False, "invited_at": now()}
            state["people"].append(invited)
            save(self.review, state)
        return self.send(201, json.dumps(invited), "application/json")

    def revoke(self, person, invite_id):
        """The leader stops one invite link. The person's comments stay; revoking twice changes nothing."""
        if not self.allowed(person, "invite"):
            return None
        with LOCK:
            state = load(self.review)
            invited = next((p for p in invited_people(state) if p["id"] == invite_id), None)
            if invited is None:
                return self.send(404, f"There is no invite {invite_id!r}.")
            if not invited["revoked"]:
                invited.update(revoked=True, revoked_at=now())
                save(self.review, state)
        return self.send(200, json.dumps(invited), "application/json")

    def pick(self, person, payload):
        """The leader picks one option of a question card in the latest round, with an optional note;
        a new pick replaces the old one, note and all. "at" says when it was saved, for the note box."""
        with LOCK:
            state = load(self.review)
            if not self.allowed(person, "pick", state):
                return None
            latest = latest_round(state)
            card, problem = chosen_option(latest, payload)
            note = payload.get("note", "")
            if not problem and (not isinstance(note, str) or len(note) > MAX_NOTE):
                problem = f"A \"note\" with a pick is optional text of at most {MAX_NOTE} characters."
            if problem:
                return self.send(400, problem)
            answer = {"question": card["id"], "option": payload["option"], "author": person["name"],
                      "round": latest["number"], "at": now()}
            if note.strip():
                answer["note"] = note.strip()
            answers = state.setdefault("answers", [])
            at = next((i for i, a in enumerate(answers) if a["question"] == card["id"]), len(answers))
            answers[at:at + 1] = [answer]   # a new pick replaces the old one in its place
            save(self.review, state)
        return self.send(201, json.dumps(answer), "application/json")

    def activity(self, state):
        """The activity panel: each comment, reply and vote, newest first, and the people with a link,
        with who is done reviewing the latest round and who has the page open now."""
        latest = latest_round(state)
        with Handler.shared:
            seen = {by: at for (review, by), at in Handler.seen.items() if review == self.review}
        now_ = time.monotonic()
        people = [{"name": p["name"], "role": p["role"], "by": link_id(p),
                   "done": p["role"] == "invited" and is_done(p, latest),
                   "present": link_id(p) in seen and now_ - seen[link_id(p)] <= PRESENT_S}
                  for p in state["people"] if p["role"] in ("leader", "invited") and not p.get("revoked")]
        return {"round": latest["number"], "activity": state.get("activity", [])[::-1], "people": people}

    def vote(self, person, payload):
        """An invited person votes for one option of a question card; a new vote replaces their old one."""
        with LOCK:
            state = load(self.review)
            if not self.allowed(person, "vote", state):
                return None
            latest = latest_round(state)
            card, problem = chosen_option(latest, payload)
            if problem:
                return self.send(400, problem)
            vote = {"question": card["id"], "option": payload["option"], "author": person["name"],
                    "by": link_id(person), "round": latest["number"], "at": now()}
            votes = [v for v in state.get("votes", []) if (v["question"], v["by"]) != (card["id"], vote["by"])]
            state["votes"] = votes + [vote]
            log_activity(state, "vote", vote, block=card["id"], option=vote["option"])
            save(self.review, state)
        return self.send(201, json.dumps(vote), "application/json")

    def mark_done(self, person, payload):
        """An invited person says "I'm done reviewing" the round they read, or takes it back."""
        number, done = payload.get("round"), payload.get("done")
        if not isinstance(number, int) or isinstance(number, bool):
            return self.send(400, "A done mark needs the \"round\" number that the person read.")
        if not isinstance(done, bool):
            return self.send(400, "\"done\" must be true or false.")
        with LOCK:
            state = load(self.review)
            if not self.allowed(person, "done", state):
                return None
            latest = latest_round(state)
            if number != latest["number"]:
                return self.send(409, f"Claude published round {latest['number']} after round {number}. "
                                      "Reload the page and read it first.")
            me = next(p for p in state["people"] if link_id(p) == link_id(person))
            rounds = [n for n in me.get("done", []) if n != number]
            me["done"] = rounds + [number] if done else rounds
            save(self.review, state)
        return self.send(200, json.dumps({"round": number, "done": done}), "application/json")

    def add_comment(self, person, payload, action="comment"):
        """A new conversation on one block of the latest round, or on a quoted selection of it.

        With action "ask", it is the leader's ask to Claude: a line in the event log wakes Claude at once.
        """
        problem = text_problem(payload.get("text"))
        selection = payload.get("quote")
        with LOCK:
            state = load(self.review)
            if not self.allowed(person, action, state):
                return None
            if problem:
                return self.send(400, problem)
            latest = latest_round(state)
            block = next((b for b in walk(latest["blocks"]) if b["id"] == payload.get("block")), None)
            if block is None:
                return self.send(400, f"There is no block {payload.get('block')!r} in round {latest['number']}.")
            if selection is not None and (not isinstance(selection, str) or not selection.strip()
                                          or words(selection) not in plain_text(block)):
                return self.send(400, f"The quote is not text of block {block['id']!r}.")
            comments = state.setdefault("comments", [])
            comment = {"id": f"c{len(comments) + 1}", "block": block["id"],
                       "quote": words(selection) if selection else None,
                       "author": person["name"], "by": link_id(person),
                       "role": person["role"], "round": latest["number"],
                       "text": payload["text"].strip(), "replies": [], "at": now()}
            if action == "ask":
                comment["kind"] = "ask"
            comments.append(comment)
            log_activity(state, action, comment, block=block["id"], comment=comment["id"], text=comment["text"])
            save(self.review, state)
            if action == "ask":
                append_event(self.review, {"type": "ask", "round": comment["round"], "ask": comment["id"],
                                           "block": comment["block"], "quote": comment["quote"],
                                           "text": comment["text"]})
        return self.send(201, json.dumps(comment), "application/json")

    def add_reply(self, person, comment_id, payload):
        """A reply in the conversation of one comment, from anyone whose role may reply."""
        problem = text_problem(payload.get("text"))
        with LOCK:
            state = load(self.review)
            if not self.allowed(person, "reply", state):
                return None
            if problem:
                return self.send(400, problem)
            # A comment that this person does not receive (in a blind round) is not there for them.
            if comment_id not in {c["id"] for c in visible_comments(state, person)}:
                return self.send(404, f"There is no comment {comment_id!r}.")
            comment = next(c for c in state["comments"] if c["id"] == comment_id)
            if is_ask(comment) and person["role"] == "claude":
                return self.send(400, f"{comment_id} is an ask. Answer it with the clarify command.")
            reply = new_reply(state, person, payload["text"])
            comment["replies"].append(reply)
            log_activity(state, "reply", reply, block=comment["block"], comment=comment["id"], text=reply["text"])
            save(self.review, state)
        return self.send(201, json.dumps(reply), "application/json")

    def clarify(self, person, ask_id, payload):
        """Claude answers the leader's ask with a clarification: a reply in the ask's thread. It wakes nobody.
        It is still taken after a submit, so an answer is not lost; a finished review takes none."""
        if not self.allowed(person, "clarify"):
            return None
        problem = text_problem(payload.get("text"))
        if problem:
            return self.send(400, problem)
        with LOCK:
            state = load(self.review)
            problem = ended_problem(state)
            if problem:
                return self.send(409, problem)
            ask = next((c for c in state.get("comments", []) if c["id"] == ask_id and is_ask(c)), None)
            if ask is None:
                return self.send(404, f"There is no ask {ask_id!r}.")
            reply = {**new_reply(state, person, payload["text"]), "kind": "clarification"}
            ask["replies"].append(reply)
            log_activity(state, "clarification", reply, block=ask["block"], comment=ask["id"], text=reply["text"])
            save(self.review, state)
        return self.send(201, json.dumps(reply), "application/json")

    def show_me(self, person, payload):
        """The leader asks Claude to show a question card as a diagram, one mockup or three mockup options.
        Like an ask, a line in the event log wakes Claude at once."""
        with LOCK:
            state = load(self.review)
            if not self.allowed(person, "show_me", state):
                return None
            latest = latest_round(state)
            if question_card(latest, payload.get("question")) is None:
                return self.send(400, f"There is no question card {payload.get('question')!r} in round {latest['number']}.")
            if payload.get("choice") not in SHOW_ME_CHOICES:
                return self.send(400, "Show me needs a \"choice\": diagram, mockup or options.")
            requests = state.setdefault("show_me", [])
            request = {"id": f"s{len(requests) + 1}", "question": payload["question"], "choice": payload["choice"],
                       "author": person["name"], "by": link_id(person), "role": person["role"],
                       "round": latest["number"], "at": now()}
            requests.append(request)
            save(self.review, state)
            append_event(self.review, {"type": "show_me", "round": request["round"], "request": request["id"],
                                       "question": request["question"], "choice": request["choice"]})
        return self.send(201, json.dumps(dict(request, state="waiting")), "application/json")

    def attach_diagram(self, person, payload):
        """Claude adds a diagram to a question card of the latest round: the answer to a Show me request,
        or unasked. It shows under the card and wakes nobody. It is still taken after a submit, as a
        clarification is; a finished review takes none."""
        if not self.allowed(person, "attach_diagram"):
            return None
        with LOCK:
            state = load(self.review)
            problem = ended_problem(state)
            if problem:
                return self.send(409, problem)
            pictures = state.setdefault("pictures", [])
            picture_id = f"p{len(pictures) + 1}"
            question, request, refused = picture_target(state, payload, "diagram")
            if refused:
                return self.send(*refused)
            latest = latest_round(state)
            problem = picture_problem(payload.get("diagram"), picture_id)
            if problem:
                return self.send(400, problem)
            picture = {"id": picture_id, "question": question, "request": request and request["id"],
                       **{key: value.strip() for key, value in payload["diagram"].items()},
                       "author": person["name"], "by": link_id(person), "role": person["role"],
                       "round": latest["number"], "after_submit": bool(latest.get("submitted")), "at": now()}
            pictures.append(picture)
            save(self.review, state)
        return self.send(201, json.dumps(picture), "application/json")

    def publish_mockups(self, person, payload):
        """Claude publishes one to three mockups on a question card of the latest round: the answer to a
        mockup or options request, or unasked. Like a diagram, they show under the card and wake nobody;
        they are still taken after a submit, and a finished review takes none."""
        if not self.allowed(person, "publish_mockup"):
            return None
        if "diagram" in payload:
            return self.send(400, "A picture is a \"diagram\" or \"mockups\", not both.")
        with LOCK:
            state = load(self.review)
            problem = ended_problem(state)
            if problem:
                return self.send(409, problem)
            question, request, refused = picture_target(state, payload, "mockups")
            if refused:
                return self.send(*refused)
            problem = mockups.set_problem(payload.get("mockups"), request and request["choice"])
            if problem:
                return self.send(400, problem)
            latest = latest_round(state)
            pictures = state.setdefault("pictures", [])
            picture = {"id": f"p{len(pictures) + 1}", "kind": "mockups", "question": question,
                       "request": request and request["id"],
                       "mockups": [mockups.store(self.review, m) for m in payload["mockups"]],
                       "author": person["name"], "by": link_id(person), "role": person["role"],
                       "round": latest["number"], "after_submit": bool(latest.get("submitted")), "at": now()}
            pictures.append(picture)
            save(self.review, state)
        return self.send(201, json.dumps(picture), "application/json")

    def dismiss_show_me(self, person, request_id):
        """The leader dismisses a Show me request that still waits, so Claude no longer answers it. Claude
        may answer after the submit, so the leader may dismiss then too; a finished review takes nothing."""
        if not self.allowed(person, "dismiss_show_me"):
            return None
        with LOCK:
            state = load(self.review)
            problem = ended_problem(state)
            if problem:
                return self.send(409, problem)
            request = next((r for r in state.get("show_me", []) if r["id"] == request_id), None)
            if request is None:
                return self.send(404, f"There is no Show me request {request_id!r}.")
            state_now = request_state(state, request)
            if state_now != "waiting":
                return self.send(409, f"Request {request_id} is already {state_now}.")
            request["dismissed"] = now()
            save(self.review, state)
        return self.send(200, json.dumps(dict(request, state="dismissed")), "application/json")

    def reply_note(self, person, payload):
        """Claude replies to the leader's note on a pick of the submitted round. The note and the reply
        become a thread on the question card, so the leader can reply back. It wakes nobody: the
        leader reads it with the next round."""
        if not self.allowed(person, "reply_note"):
            return None
        problem = text_problem(payload.get("text"))
        if problem:
            return self.send(400, problem)
        with LOCK:
            state = load(self.review)
            problem = ended_problem(state)
            if problem:
                return self.send(409, problem)
            round_ = submitted_round(state)
            if round_ is None:
                return self.send(409, "No round is submitted yet. You reply to the notes on picks after the submit.")
            note = next((n for n in round_.get("notes", []) if n["question"] == payload.get("question")), None)
            if note is None:
                return self.send(404, f"Round {round_['number']} has no note on a pick of question "
                                      f"{payload.get('question')!r}.")
            thread = note_thread(state, round_["number"], note["question"])
            if thread is not None:
                return self.send(409, f"You already replied to this note. Reply in its thread {thread['id']} "
                                      "with the reply command.")
            comments = state.setdefault("comments", [])
            reply = new_reply(state, person, payload["text"])
            comment = {"id": f"c{len(comments) + 1}", "block": note["question"], "quote": None,
                       "author": note["author"], "by": "leader", "role": "leader", "round": round_["number"],
                       "text": note["note"], "note": {"option": note["option"], "round": round_["number"]},
                       "replies": [reply], "at": reply["at"]}
            comments.append(comment)
            log_activity(state, "reply", reply, block=comment["block"], comment=comment["id"], text=reply["text"])
            save(self.review, state)
        return self.send(201, json.dumps(comment), "application/json")


def link_owner(people, token):
    """The person whose link holds this token, or None. Each token is compared in constant time, and a
    revoked link can do nothing."""
    if not token or not token.isascii():
        return None
    person = next((p for p in people if secrets.compare_digest(p["token"], token)), None)
    return None if person is None or person.get("revoked") else person


def role_token(state, role):
    """The token of the review's leader or Claude link, or None in a review from before that role had one."""
    return next((p["token"] for p in state["people"] if p["role"] == role), None)


def new_reply(state, person, text):
    """One message in a thread, from this person, in the latest round."""
    return {"author": person["name"], "by": link_id(person), "role": person["role"],
            "round": latest_round(state)["number"], "text": text.strip(), "at": now()}


def server_url(review):
    """The address of the review on its server: under /r/<folder> on the project's server, or the root of a
    server of an older version while that server still serves this review alone."""
    review = os.path.abspath(review)
    try:
        state = load(review)
    except FileNotFoundError:
        sys.exit(f"There is no review in {review}. Start one with: review_room.py new")
    older = project.older_server(review, state["topic"], role_token(state, "claude"))
    if older:
        return older
    url = project.server_of(os.path.dirname(review))
    if url is None:
        sys.exit(f"No server serves this project yet. Start it with: review_room.py serve --review {review}")
    return f"{url}/r/{os.path.basename(review)}"


def token_of(review, role):
    token = role_token(load(review), role)
    if token is None:
        sys.exit(f"This review has no {role} link. It was started by an older version of review-room; "
                 "start a new review.")
    return token


def request(review, role, path, payload=None, query=""):
    """One request to the review server as the leader or as Claude; return the answer text."""
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(f"{server_url(review)}{path}?t={token_of(review, role)}{query}", data=data,
                                 headers={"Content-Type": "application/json"},
                                 method="GET" if data is None else "POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        sys.exit(f"The review server refused the request ({e.code}): {e.read().decode('utf-8')}")
    except urllib.error.URLError as e:
        sys.exit(f"The review server does not answer ({e.reason}). Start it with: review_room.py serve")


def call(review, role, path, payload=None):
    print(request(review, role, path, payload))


def cmd_publish(args):
    with open(args.file, encoding="utf-8") as f:
        payload = json.load(f)
    call(args.review, "leader", "/api/rounds", payload)


def with_link(review, invited):
    """An invited person as Claude's commands print them: the secret link instead of the bare token."""
    invited = dict(invited)
    invited["link"] = f"{server_url(review)}/?t={invited.pop('token')}"
    return invited


def cmd_invite(args):
    invited = json.loads(request(args.review, "leader", "/api/invites", {"name": args.name}))
    print(json.dumps(with_link(args.review, invited), ensure_ascii=False))


def cmd_invites(args):
    people = json.loads(request(args.review, "leader", "/api/invites"))["invites"]
    print(json.dumps({"invites": [with_link(args.review, p) for p in people]}, ensure_ascii=False))


def cmd_revoke(args):
    invited = json.loads(request(args.review, "leader", f"/api/invites/{quote(args.id, safe='')}/revoke", {}))
    print(json.dumps(with_link(args.review, invited), ensure_ascii=False))


def cmd_round(args):
    """Close or reopen comments, or make the latest round blind or lift it, as the leader asks. With --next-comments
    or --next-blind: the state that the next round starts in. Print the state after the last change."""
    number = json.loads(request(args.review, "leader", "/api/state"))["round"]

    def change(comments, blind):
        payload = {"round": number}
        if comments:
            payload["comments"] = comments
        if blind:
            payload["blind"] = blind == "on"
        return payload

    now = change(args.comments, args.blind)
    later = change(args.next_comments, args.next_blind)
    changes_now, changes_later = now.keys() - {"round"}, later.keys() - {"round"}
    shown = None
    if changes_now or not changes_later:   # with no change at all, the server says what is missing
        shown = request(args.review, "leader", "/api/round", now)
    if changes_later:
        shown = request(args.review, "leader", "/api/round/next", later)
    print(shown)


def cmd_comments(args):
    call(args.review, "claude", "/api/comments")


def cmd_answers(args):
    call(args.review, "claude", "/api/answers")


def cmd_votes(args):
    call(args.review, "claude", "/api/votes")


def cmd_activity(args):
    call(args.review, "claude", "/api/activity")


def cmd_reply(args):
    call(args.review, "claude", f"/api/comments/{quote(args.comment, safe='')}/replies", {"text": args.text})


def cmd_notes(args):
    call(args.review, "claude", "/api/notes")


def cmd_reply_note(args):
    call(args.review, "claude", "/api/notes/replies", {"question": args.question, "text": args.text})


def cmd_clarify(args):
    """Without --ask: print the asks that wait for a clarification. With --ask and --text: post one."""
    if (args.ask is None) != (args.text is None):
        sys.exit("Give --ask and --text together, for example: --ask c4 --text \"Yes. ...\"")
    if args.ask is not None:
        return call(args.review, "claude", f"/api/asks/{quote(args.ask, safe='')}/clarify", {"text": args.text})
    comments = json.loads(request(args.review, "claude", "/api/comments"))["comments"]
    waiting = [c for c in comments if is_ask(c) and c["state"] == "waiting"]
    print(json.dumps({"asks": waiting}, ensure_ascii=False))
    return None


def cmd_show_me(args):
    """Without --file: print the Show me requests that wait for you. With --file: add the diagram or the
    mockups in it to a question card, as the answer to --request, or unasked on --question."""
    if args.file is None:
        if args.request or args.question:
            sys.exit("Give --file with --request or --question, for example: --request s1 --file diagram.json")
        requests = json.loads(request(args.review, "claude", "/api/pictures"))["requests"]
        cards = {b["id"] for section in json.loads(request(args.review, "claude", "/api/state"))["blocks"]
                 for b in section.get("blocks", []) if b["type"] == "question"}
        print(json.dumps({"requests": [r for r in requests if r["state"] == "waiting" and r["question"] in cards]},
                         ensure_ascii=False))
        return None
    if (args.request is None) == (args.question is None):
        sys.exit("Give --request (the Show me request you answer) or --question (a card you show unasked), not both.")
    with open(args.file, encoding="utf-8") as f:
        picture = json.load(f)
    target = {"request": args.request} if args.request else {"question": args.question}
    if isinstance(picture, dict) and "mockups" in picture:
        return call(args.review, "claude", "/api/pictures", {**target, "mockups": mockup_files(args.file, picture)})
    return call(args.review, "claude", "/api/pictures", {**target, "diagram": picture})


def mockup_files(file, picture):
    """The mockups that a mockups JSON file lists, with each HTML file and screenshot read in. Their paths
    are relative to the JSON file. The server checks every one of them."""
    folder = os.path.dirname(os.path.abspath(file))
    found = []
    for entry in picture["mockups"] if isinstance(picture["mockups"], list) else []:
        if not isinstance(entry, dict) or not isinstance(entry.get("html"), str):
            sys.exit("Each mockup in the file needs \"title\" and \"html\" (the path of its HTML file), "
                     "and may have \"caption\" and \"screenshot\" (the path of a PNG file).")
        mockup = dict(entry)
        with open(os.path.join(folder, entry["html"]), encoding="utf-8") as f:
            mockup["html"] = f.read()
        if "screenshot" in entry:
            with open(os.path.join(folder, entry["screenshot"]), "rb") as f:
                mockup["screenshot"] = base64.b64encode(f.read()).decode("ascii")
        found.append(mockup)
    return found


def cmd_draft(args):
    """Write the summary draft and the left-out list into the leader's box, for the latest round."""
    with open(args.file, encoding="utf-8") as f:
        payload = json.load(f)
    if not isinstance(payload, dict):
        sys.exit("The draft file must hold one JSON object: {\"summary\": ..., \"covers\": [...], \"left_out\": [...]}.")
    payload["round"] = json.loads(request(args.review, "claude", "/api/state"))["round"]
    if args.replace:
        payload["replace"] = True
    call(args.review, "claude", "/api/final/draft", payload)


def cmd_final(args):
    call(args.review, "claude", "/api/final")


def cmd_chat(args):
    call(args.review, "claude", "/api/chat")


def cmd_say(args):
    """Answer the leader in the chat, and propose a change to the presentation with --propose."""
    payload = {"text": args.text}
    if args.propose:
        with open(args.propose, encoding="utf-8") as f:
            payload["proposal"] = json.load(f)
    call(args.review, "claude", "/api/chat", payload)


def cmd_workflow(args):
    """Set the step and its checklist from a file, or say the next step is ready; then print the workflow."""
    if args.file:
        with open(args.file, encoding="utf-8") as f:
            payload = json.load(f)
        if not isinstance(payload, dict):
            sys.exit("The workflow file must hold one JSON object: {\"step\": ..., \"checklist\": [...]}.")
        request(args.review, "claude", "/api/workflow", payload)
    if args.ready:
        payload = {"command": args.ready}
        if args.note:
            payload["note"] = args.note
        request(args.review, "claude", "/api/workflow/ready", payload)
    call(args.review, "claude", "/api/workflow")


def cmd_tickets(args):
    """Link the spec issue whose tickets the Workflow tab lists, then print the tickets as the page shows them."""
    if (args.spec is None) != (args.repo is None):
        sys.exit("Give --spec and --repo together, for example: --repo lcguid/agent-skills --spec 9")
    if args.spec is not None:
        request(args.review, "claude", "/api/tickets", {"repo": args.repo, "spec": args.spec})
    call(args.review, "claude", "/api/tickets")


DURATION_RE = re.compile(r"(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?")


def duration_s(text):
    """Seconds in a duration such as "90m", "2h" or "1d4h"; None when it is not one."""
    match = DURATION_RE.fullmatch(text.strip())
    if not match or not any(match.groups()):
        return None
    days, hours, minutes = (int(g or 0) for g in match.groups())
    return ((days * 24 + hours) * 60 + minutes) * 60


def cmd_estimate(args):
    """Set when a ticket of the linked spec issue should be done (--at a time, or --in a duration from now),
    or clear it; then print the tickets as the page shows them."""
    linked = json.loads(request(args.review, "claude", "/api/tickets"))
    if not linked["linked"]:
        sys.exit("Link the spec issue first, with the tickets command.")
    at = args.at
    if args.within is not None:
        seconds = duration_s(args.within)
        if seconds is None:
            sys.exit("--in must be a duration such as 90m, 2h or 1d4h.")
        at = time.strftime(tickets.TIME_FORMAT, time.gmtime(time.time() + seconds))
    request(args.review, "claude", "/api/tickets/estimate", {"repo": linked["repo"], "ticket": args.ticket, "at": at})
    call(args.review, "claude", "/api/tickets")


def cmd_status(args):
    """Set Claude's status in the top bar, or clear it; then print the status (null when there is none)."""
    if args.waiting is not None:
        payload = {"kind": "waiting", "text": args.waiting}
        if args.link:
            payload["link"] = args.link
    elif args.working is not None:
        payload = {"kind": "working", "text": args.working}
    elif args.clear:
        payload = {"kind": None}
    else:
        payload = None
    if args.link and args.waiting is None:
        sys.exit("--link goes with --waiting: the page where the leader acts.")
    if payload is not None:
        request(args.review, "claude", "/api/status", payload)
    print(json.dumps(json.loads(request(args.review, "claude", "/api/workflow"))["status"], ensure_ascii=False))


def cmd_finish(args):
    """End the review: write the spec issue with gh, record it on the page, and link its tickets.

    The checks run before gh, so a finish that they refuse creates no issue. If the server refuses after gh
    made the issue, the command says so and prints the issue's link, so it is not made twice.
    """
    with open(args.body_file, encoding="utf-8") as f:
        body = f.read()
    problem = spec_issue.problem(args.repo, args.title, body)
    if problem:
        sys.exit(problem)
    finished = json.loads(request(args.review, "claude", "/api/workflow"))["finished"]
    if finished:
        sys.exit(already_finished(finished))
    page = json.loads(request(args.review, "claude", "/api/state"))
    if not page["round"]:
        sys.exit("There is no round yet. Publish the document before you finish the review.")
    title = args.title.strip()
    number, why = spec_issue.create(args.repo, title,
                                    spec_issue.with_page_link(body, page["topic"], server_url(args.review) + "/"))
    if why:
        sys.exit(why)
    try:
        request(args.review, "claude", "/api/finish", {"repo": args.repo, "spec": number, "title": title})
        request(args.review, "claude", "/api/tickets", {"repo": args.repo, "spec": number})
    except SystemExit as e:
        sys.exit(f"{e.code}\nThe spec issue exists: {tickets.issue_url(args.repo, number)}. "
                 "Do not run finish again; tell the leader.")
    call(args.review, "claude", "/api/workflow")


def cmd_stage(args):
    """Close a stage with its result and focus, reopen a stage, close or reopen the review; then print the
    stages, the close of the review and the GitHub check's warning as JSON."""
    closing = args.close or args.close_review
    if bool(closing) != (args.result is not None and args.focus is not None):
        sys.exit("Give --result and --focus with --close or --close-review, and only then, for example: "
                 "--close grill --result lcguid/agent-skills#86 --focus \"The design of the stages.\"")
    if args.close:
        request(args.review, "claude", "/api/stages/close",
                {"stage": args.close, "result": args.result, "focus": args.focus})
    elif args.close_review:
        request(args.review, "claude", "/api/review/close", {"result": args.result, "focus": args.focus})
    elif args.reopen:
        request(args.review, "claude", "/api/stages/reopen", {"stage": args.reopen})
    elif args.reopen_review:
        request(args.review, "claude", "/api/review/reopen", {})
    shown = json.loads(request(args.review, "claude", "/api/workflow"))
    print(json.dumps({"stages": shown["stages"], "closed": shown["closed"], "warning": shown["warning"]},
                     ensure_ascii=False))


def cmd_todo(args):
    """Add a to-do for the leader, or clear one; then print every to-do, found and added, as JSON."""
    if (args.kind or args.link or args.todo_command) and args.add is None:
        sys.exit("--kind, --link and --command go with --add, for example: "
                 "--add \"Approve PR #77\" --kind approve --link https://github.com/owner/name/pull/77")
    if args.add is not None:
        payload = {"text": args.add}
        for field, value in (("kind", args.kind), ("link", args.link), ("command", args.todo_command)):
            if value:
                payload[field] = value
        request(args.review, "claude", "/api/todos", payload)
    elif args.clear:
        request(args.review, "claude", f"/api/todos/{quote(args.clear, safe='')}/clear", {})
    call(args.review, "claude", "/api/todos")


def cmd_signoffs(args):
    """Print the sign-off requests and the sign-offs, with their commits and states, as JSON."""
    call(args.review, "claude", "/api/signoffs")


def cmd_wait(args):
    """Block until the event log has a line after --after, print each new line, and exit.

    Without --after it waits only for lines written after it starts. Run it in
    the background: when it exits, the Claude session wakes and reads its output.
    """
    def events(after):
        return json.loads(request(args.review, "claude", "/api/events", query=f"&after={after}"))["events"]

    after = args.after
    if after is None:
        seen = events(0)
        after = seen[-1]["n"] if seen else 0
    end = None if args.timeout is None else time.monotonic() + args.timeout
    while True:
        new = events(after)
        if new:
            for event in new:
                print(json.dumps(event, ensure_ascii=False))
            return 0
        if end is not None and time.monotonic() >= end:
            print(f"No new event after event {after} in {args.timeout:g} seconds.", file=sys.stderr)
            return 2
        time.sleep(WAIT_POLL_S)


def cmd_serve(args):
    """Serve every review of the project on one port, or say where the project's server already runs.

    It prints "ready <url>" (of the review with --review), "leader <link>" (the review's leader link with
    --review, the Home link with --project) and "home <link>" (the Home link)."""
    if args.review:
        review = os.path.abspath(args.review)
        if not os.path.isfile(state_path(review)):
            sys.exit(f"There is no review in {review}. Start one with: review_room.py new")
        folder = os.path.dirname(review)
    else:
        review, folder = None, os.path.join(home(), slug(args.project))
        if not project.reviews(folder):
            sys.exit(f"The project {args.project!r} has no review yet. Start one with: review_room.py new")
    token = project.leader_token(folder)
    url = project.runs(folder, token)
    server = None
    if url is None:   # no server of this project runs yet: start it
        Handler.project = folder
        try:
            server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
        except OSError as e:
            sys.exit(f"Port {args.port} is not free ({e.strerror}). Give another one with --port.")
        url = f"http://127.0.0.1:{server.server_address[1]}"
        project.record_server(folder, url)
    base = f"{url}/r/{os.path.basename(review)}" if review else url
    print(f"ready {base}", flush=True)
    print(f"leader {base}/?t={token_of(review, 'leader')}" if review else f"leader {url}/?t={token}", flush=True)
    print(f"home {url}/?t={token}", flush=True)
    if server is None:
        return 0
    for name in project.reviews(folder):
        Handler.track(os.path.join(folder, name))
    server.serve_forever()
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="review_room.py")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("new", help="start a review for a topic")
    p.add_argument("--topic", required=True)
    p.add_argument("--project", default=os.path.basename(os.getcwd()))
    p.add_argument("--leader", default="Leader")
    p.set_defaults(func=cmd_new)
    p = sub.add_parser("batch", help="add a tracked batch to the project's Home: a lane backed by one GitHub issue "
                                     "and its sub-issues, with stages and to-dos but no document (Claude's command)")
    p.add_argument("--topic", required=True, help="the lane's name, for example \"Mockup fixes\"")
    p.add_argument("--project", default=os.path.basename(os.getcwd()))
    p.add_argument("--leader", default="Leader")
    p.add_argument("--repo", required=True, help="the GitHub repository of the issue, as owner/name")
    p.add_argument("--issue", type=int, required=True, help="the number of the issue that holds the sub-issues")
    p.set_defaults(func=cmd_batch)
    p = sub.add_parser("publish", help="publish a round (Claude's command)")
    p.add_argument("--review", required=True)
    p.add_argument("--file", required=True, help="JSON file: {\"blocks\": [...]}")
    p.set_defaults(func=cmd_publish)
    p = sub.add_parser("invite", help="make a secret link for one named person (Claude's command)")
    p.add_argument("--review", required=True)
    p.add_argument("--name", required=True, help="the name that the person's comments carry")
    p.set_defaults(func=cmd_invite)
    p = sub.add_parser("invites", help="list every invited person, with link and state, as JSON (Claude's command)")
    p.add_argument("--review", required=True)
    p.set_defaults(func=cmd_invites)
    p = sub.add_parser("revoke", help="stop one invite link at once (Claude's command)")
    p.add_argument("--review", required=True)
    p.add_argument("--id", required=True, help="the invite id from the invites command, for example i2")
    p.set_defaults(func=cmd_revoke)
    p = sub.add_parser("round", help="close or reopen comments, or make the latest round blind, now or in the next "
                                    "round (Claude's command)")
    p.add_argument("--review", required=True)
    p.add_argument("--comments", choices=COMMENT_STATES, help="open: everyone writes; closed: only the leader")
    p.add_argument("--blind", choices=("on", "off"), help="on: each invited person sees only their own comments")
    p.add_argument("--next-comments", choices=COMMENT_STATES,
                   help="the next round starts with comments open (the default) or kept closed")
    p.add_argument("--next-blind", choices=("on", "off"), help="on: the next round starts blind too (default: off)")
    p.set_defaults(func=cmd_round)
    p = sub.add_parser("comments", help="print every comment and its replies as JSON (Claude's command)")
    p.add_argument("--review", required=True)
    p.set_defaults(func=cmd_comments)
    p = sub.add_parser("answers", help="print the leader's pick for each question card as JSON (Claude's command)")
    p.add_argument("--review", required=True)
    p.set_defaults(func=cmd_answers)
    p = sub.add_parser("votes", help="print the invited people's votes on the question cards as JSON (Claude's command)")
    p.add_argument("--review", required=True)
    p.set_defaults(func=cmd_votes)
    p = sub.add_parser("activity", help="print the activity, who is done reviewing and who is here as JSON "
                                        "(Claude's command)")
    p.add_argument("--review", required=True)
    p.set_defaults(func=cmd_activity)
    p = sub.add_parser("reply", help="reply to a comment as Claude (Claude's command)")
    p.add_argument("--review", required=True)
    p.add_argument("--comment", required=True, help="the comment id, for example c3")
    p.add_argument("--text", required=True)
    p.set_defaults(func=cmd_reply)
    p = sub.add_parser("notes", help="print the leader's notes on the picks of the submitted round as JSON "
                                     "(Claude's command)")
    p.add_argument("--review", required=True)
    p.set_defaults(func=cmd_notes)
    p = sub.add_parser("reply-note", help="reply to the leader's note on a pick of the submitted round; the note "
                                          "and the reply become a thread on the card (Claude's command)")
    p.add_argument("--review", required=True)
    p.add_argument("--question", required=True, help="the question card of the note, for example q-format")
    p.add_argument("--text", required=True)
    p.set_defaults(func=cmd_reply_note)
    p = sub.add_parser("clarify", help="list the leader's asks that wait for you, or answer one with a "
                                       "clarification (Claude's command)")
    p.add_argument("--review", required=True)
    p.add_argument("--ask", help="the ask to answer: its comment id, for example c4")
    p.add_argument("--text", help="your clarification; it shows under the block the leader asked about")
    p.set_defaults(func=cmd_clarify)
    p = sub.add_parser("show-me", help="list the leader's Show me requests that wait for you, or add a diagram "
                                       "or mockups to a question card (Claude's command)")
    p.add_argument("--review", required=True)
    p.add_argument("--request", help="the Show me request you answer, for example s1")
    p.add_argument("--question", help="the question card you add a diagram to unasked, for example q-format")
    p.add_argument("--file", help="JSON file: the diagram, {\"title\": ..., \"caption\": ..., \"svg\" or \"mermaid\": ...}, "
                                  "or mockups, {\"mockups\": [{\"title\": ..., \"html\": \"a.html\", \"screenshot\": \"a.png\"}]}")
    p.set_defaults(func=cmd_show_me)
    p = sub.add_parser("draft", help="write the summary draft and the left-out list of the final input "
                                     "(Claude's command)")
    p.add_argument("--review", required=True)
    p.add_argument("--file", required=True, help="JSON file: {\"summary\": ..., \"covers\": [...], \"left_out\": [...]}")
    p.add_argument("--replace", action="store_true",
                   help="replace a final input that the leader already edited (only when the leader asks)")
    p.set_defaults(func=cmd_draft)
    p = sub.add_parser("final", help="print the final input of the latest round, with its preview, as JSON "
                                     "(Claude's command)")
    p.add_argument("--review", required=True)
    p.set_defaults(func=cmd_final)
    p = sub.add_parser("chat", help="print the chat with the leader as JSON (Claude's command)")
    p.add_argument("--review", required=True)
    p.set_defaults(func=cmd_chat)
    p = sub.add_parser("say", help="answer the leader in the chat as Claude (Claude's command)")
    p.add_argument("--review", required=True)
    p.add_argument("--text", required=True)
    p.add_argument("--propose", help="JSON file: {\"blocks\": [{\"id\": ..., \"text\": ...}]}, a change to the "
                                     "presentation that the leader applies with Apply")
    p.set_defaults(func=cmd_say)
    p = sub.add_parser("workflow", help="set the workflow step and its checklist, or say the next step is "
                                        "ready; print the workflow as JSON (Claude's command)")
    p.add_argument("--review", required=True)
    p.add_argument("--file", help="JSON file: {\"step\": \"spec\", \"checklist\": [{\"text\": ..., \"done\": false}]}")
    p.add_argument("--ready", metavar="COMMAND", help="the next step is ready: the exact command the leader types, "
                                                      "for example \"/to-spec\"")
    p.add_argument("--note", help="with --ready: one line that says what you prepared")
    p.set_defaults(func=cmd_workflow)
    p = sub.add_parser("tickets", help="link the spec issue whose tickets the Workflow tab lists; print the "
                                       "tickets as JSON (Claude's command)")
    p.add_argument("--review", required=True)
    p.add_argument("--repo", help="the GitHub repository of the spec issue, as owner/name")
    p.add_argument("--spec", type=int, help="the number of the spec issue, for example 9")
    p.set_defaults(func=cmd_tickets)
    p = sub.add_parser("estimate", help="set when a ticket should be done, or clear it; print the tickets as "
                                       "JSON (Claude's command)")
    p.add_argument("--review", required=True)
    p.add_argument("--ticket", type=int, required=True, help="the number of the ticket, for example 54")
    when = p.add_mutually_exclusive_group(required=True)
    when.add_argument("--at", help="a time with its zone, for example 2026-12-27T15:30:00Z")
    when.add_argument("--in", dest="within", metavar="DURATION", help="a duration from now: 90m, 2h or 1d4h")
    when.add_argument("--clear", action="store_true", help="the ticket has no estimate")
    p.set_defaults(func=cmd_estimate)
    p = sub.add_parser("status", help="show in the top bar that you wait for the leader, or what you are doing, "
                                     "or clear it; print the status as JSON (Claude's command)")
    p.add_argument("--review", required=True)
    kind = p.add_mutually_exclusive_group()
    kind.add_argument("--waiting", metavar="REASON", help="Waiting for you: what the leader must do, for example "
                                                          "\"Approve PR #61\"")
    kind.add_argument("--working", metavar="WHAT", help="Working: what you do now, for example \"Building #54\"")
    kind.add_argument("--clear", action="store_true", help="show no status")
    p.add_argument("--link", help="with --waiting: the https:// page where the leader acts")
    p.set_defaults(func=cmd_status)
    p = sub.add_parser("finish", help="end the review: write the spec issue with gh, and show the next step "
                                      "on the page (Claude's command; only when the leader asks)")
    p.add_argument("--review", required=True)
    p.add_argument("--repo", required=True, help="the GitHub repository for the spec issue, as owner/name")
    p.add_argument("--title", required=True, help="the title of the spec issue")
    p.add_argument("--body-file", required=True, help="Markdown file: the spec, in the /to-spec layout")
    p.set_defaults(func=cmd_finish)
    p = sub.add_parser("stage", help="close a stage with its result, reopen it, or close or reopen the review; "
                                     "print the stages as JSON (Claude's command)")
    p.add_argument("--review", required=True)
    action = p.add_mutually_exclusive_group()
    action.add_argument("--close", choices=stages.STAGE_IDS, help="close this stage; give --result and --focus")
    action.add_argument("--reopen", choices=stages.STAGE_IDS, help="reopen this closed stage")
    action.add_argument("--close-review", action="store_true", help="close the whole review; give --result and --focus")
    action.add_argument("--reopen-review", action="store_true", help="reopen the closed review")
    p.add_argument("--result", help="the result: an https:// link, or an issue as owner/name#number")
    p.add_argument("--focus", help="one line: what the stage was about")
    p.set_defaults(func=cmd_stage)
    p = sub.add_parser("todo", help="add a to-do to the leader's \"Your turn\", or clear one; print every to-do "
                                    "as JSON (Claude's command)")
    p.add_argument("--review", required=True)
    action = p.add_mutually_exclusive_group()
    action.add_argument("--add", metavar="TEXT", help="one line: what the leader does, for example "
                                                      "\"Answer in the terminal: is the export daily?\"")
    action.add_argument("--clear", metavar="ID", help="clear the added to-do with this id, for example t3")
    p.add_argument("--kind", choices=todos.KINDS, help="with --add: approve (Open PR), command (Copy) or answer "
                                                      "(Answer; the default)")
    p.add_argument("--link", help="with --add: the https:// page where the leader acts; an approve to-do needs it")
    p.add_argument("--command", dest="todo_command",
                   help="with --add --kind command: the exact command the leader types")
    p.set_defaults(func=cmd_todo)
    p = sub.add_parser("signoffs", help="print the sign-off requests and the leader's sign-offs, with their commits "
                                        "and states, as JSON (Claude's command)")
    p.add_argument("--review", required=True)
    p.set_defaults(func=cmd_signoffs)
    p = sub.add_parser("wait", help="wait for the leader's next submit, ask, Show me, chat message, \"Prepare the next "
                                    "step\", reopen, ticked to-do or sign-off and print it (Claude's command)")
    p.add_argument("--review", required=True)
    p.add_argument("--after", type=int, help="the last event number you have seen; default: wait for a new one")
    p.add_argument("--timeout", type=float, help="give up after this many seconds (exit code 2)")
    p.set_defaults(func=cmd_wait)
    p = sub.add_parser("serve", help="serve the Home and every review of the project on one port; when the "
                                     "project's server runs already, print its links and exit")
    which = p.add_mutually_exclusive_group(required=True)
    which.add_argument("--review", help="a review folder: serve its project, and print this review's links")
    which.add_argument("--project", help="a project name, as given to new: serve it, and print the Home link")
    p.add_argument("--port", type=int, default=8790)
    p.set_defaults(func=cmd_serve)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
