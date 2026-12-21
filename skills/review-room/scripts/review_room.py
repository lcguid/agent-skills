#!/usr/bin/env python3
"""review-room: the local review server and Claude's commands.

Python 3, standard library only. Claude uses the commands; the page and the
commands both go through the server's HTTP interface. Review data lives under
REVIEW_ROOM_HOME (default ~/.review-room), one folder per project and topic.
"""
import argparse
import json
import os
import re
import secrets
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

PAGE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "page")
LOCK = threading.Lock()
MAX_BODY = 1_000_000          # bytes; a round is text, not uploads
BLOCK_TYPES = {"section"}     # grows as the page learns new kinds of block
ITEM_TYPES = {"paragraph", "item"}   # the blocks a section holds; each is commentable
STATIC = {"/page.js": ("page.js", "text/javascript; charset=utf-8"),
          "/page.css": ("page.css", "text/css; charset=utf-8")}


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


def latest_round(state):
    return state["rounds"][-1] if state["rounds"] else {"number": 0, "blocks": []}


def walk(blocks):
    """Every block of a round, sections first and then the items they hold."""
    for block in blocks:
        yield block
        yield from block.get("blocks") or []


def round_problem(blocks):
    """Why a round cannot be published, or None. Every id must be unique, so a comment can anchor to it."""
    if not isinstance(blocks, list):
        return "A round needs a list of blocks."
    seen = set()
    for block in blocks:
        if not isinstance(block, dict) or not isinstance(block.get("id"), str) or not block["id"].strip():
            return "Each block must be an object with a non-empty text \"id\"."
        if block.get("type") not in BLOCK_TYPES:
            return f"Unknown block type {block.get('type')!r}; known types: {', '.join(sorted(BLOCK_TYPES))}."
        items = block.get("blocks", [])
        if not isinstance(items, list):
            return f"The \"blocks\" of {block['id']!r} must be a list."
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip():
                return f"Each block inside {block['id']!r} must be an object with a non-empty text \"id\"."
            if item.get("type") not in ITEM_TYPES:
                return (f"Unknown block type {item.get('type')!r} inside {block['id']!r}; "
                        f"known types: {', '.join(sorted(ITEM_TYPES))}.")
    for block in walk(blocks):
        if block["id"] in seen:
            return f"Two blocks have the id {block['id']!r}; each id must be unique in a round."
        seen.add(block["id"])
    return None


def cmd_new(args):
    review = os.path.join(home(), slug(args.project), slug(args.topic))
    if os.path.exists(state_path(review)):
        sys.exit(f"A review for this topic already exists: {review}\n"
                 "Serve it with: review_room.py serve --review <that folder>")
    os.makedirs(review, mode=0o700, exist_ok=True)
    os.chmod(review, 0o700)
    leader, claude = secrets.token_urlsafe(18), secrets.token_urlsafe(18)
    save(review, {"topic": args.topic,
                  "people": [{"name": args.leader, "role": "leader", "token": leader},
                             {"name": "Claude", "role": "claude", "token": claude}],
                  "rounds": [], "comments": []})
    print(json.dumps({"review": review, "leader_token": leader, "claude_token": claude}))


def text_problem(text):
    """Why a comment or reply text is not usable, or None."""
    if not isinstance(text, str) or not text.strip():
        return "A comment needs a non-empty \"text\"."
    return None


def words(text):
    """Text with every run of white space made one space, so a quote matches across line breaks."""
    return " ".join(str(text).split())


def plain_text(block):
    """The words of a block that a quote may select."""
    return words(" ".join(str(block.get(key) or "") for key in ("title", "text")))


class Handler(BaseHTTPRequestHandler):
    review = None

    def log_message(self, fmt, *args):
        pass

    def person(self, query):
        token = (query.get("t") or [""])[0]
        if not token or not token.isascii():
            return None
        with LOCK:
            state = load(self.review)
        return next((p for p in state["people"] if secrets.compare_digest(p["token"], token)), None)

    def send(self, code, body, ctype="text/plain; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        query = parse_qs(url.query)
        if url.path in STATIC:   # page code and styles hold no review data
            name, ctype = STATIC[url.path]
            with open(os.path.join(PAGE_DIR, name), "rb") as f:
                return self.send(200, f.read(), ctype)
        person = self.person(query)
        if person is None:
            return self.send(403, "This link is not valid.")
        if url.path == "/api/state":
            with LOCK:
                state = load(self.review)
            latest = latest_round(state)
            return self.send(200, json.dumps({"topic": state["topic"], "round": latest["number"],
                                              "blocks": latest["blocks"],
                                              "me": {"name": person["name"], "role": person["role"]}}),
                             "application/json")
        if url.path == "/api/comments":
            with LOCK:
                comments = load(self.review).get("comments", [])
            return self.send(200, json.dumps({"comments": comments}), "application/json")
        if url.path == "/":
            with open(os.path.join(PAGE_DIR, "index.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        return self.send(404, "Not found.")


    def do_POST(self):
        url = urlparse(self.path)
        person = self.person(parse_qs(url.query))
        if person is None:
            return self.send(403, "This link is not valid.")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self.send(400, "The Content-Length header is not a number.")
        if length > MAX_BODY:
            self.close_connection = True
            return self.send(413, f"The request body is larger than {MAX_BODY} bytes.")
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self.send(400, "The request body is not valid JSON.")
        if not isinstance(payload, dict):
            return self.send(400, "The request body must be a JSON object.")
        if url.path == "/api/rounds":
            if person["role"] != "leader":
                return self.send(403, "Only the leader can publish a round.")
            blocks = payload.get("blocks")
            problem = round_problem(blocks)
            if problem:
                return self.send(400, problem)
            with LOCK:
                state = load(self.review)
                number = len(state["rounds"]) + 1
                state["rounds"].append({"number": number, "blocks": blocks})
                save(self.review, state)
            return self.send(201, json.dumps({"round": number}), "application/json")
        if url.path == "/api/comments":
            return self.add_comment(person, payload)
        match = re.fullmatch(r"/api/comments/([^/]+)/replies", url.path)
        if match:
            return self.add_reply(person, unquote(match.group(1)), payload)
        return self.send(404, "Not found.")

    def add_comment(self, person, payload):
        """A new conversation on one block of the latest round, or on a quoted selection of it."""
        if person["role"] != "leader":
            return self.send(403, "Only the leader can start a comment. Claude replies.")
        problem = text_problem(payload.get("text"))
        if problem:
            return self.send(400, problem)
        selection = payload.get("quote")
        with LOCK:
            state = load(self.review)
            latest = latest_round(state)
            block = next((b for b in walk(latest["blocks"]) if b["id"] == payload.get("block")), None)
            if block is None:
                return self.send(400, f"There is no block {payload.get('block')!r} in round {latest['number']}.")
            if selection is not None and (not isinstance(selection, str) or not selection.strip()
                                          or words(selection) not in plain_text(block)):
                return self.send(400, f"The quote is not text of block {block['id']!r}.")
            comments = state.setdefault("comments", [])
            comment = {"id": f"c{len(comments) + 1}", "block": block["id"],
                       "quote": words(selection) if selection else None, "author": person["name"],
                       "role": person["role"], "round": latest["number"],
                       "text": payload["text"].strip(), "replies": []}
            comments.append(comment)
            save(self.review, state)
        return self.send(201, json.dumps(comment), "application/json")

    def add_reply(self, person, comment_id, payload):
        """A reply in the conversation of one comment, from the leader or from Claude."""
        if person["role"] not in ("leader", "claude"):
            return self.send(403, "You cannot reply to this comment.")
        problem = text_problem(payload.get("text"))
        if problem:
            return self.send(400, problem)
        with LOCK:
            state = load(self.review)
            comment = next((c for c in state.get("comments", []) if c["id"] == comment_id), None)
            if comment is None:
                return self.send(404, f"There is no comment {comment_id!r}.")
            reply = {"author": person["name"], "role": person["role"],
                     "round": latest_round(state)["number"],
                     "text": payload["text"].strip()}
            comment["replies"].append(reply)
            save(self.review, state)
        return self.send(201, json.dumps(reply), "application/json")


def server_url(review):
    with open(os.path.join(review, "server.json"), encoding="utf-8") as f:
        return json.load(f)["url"]


def token_of(review, role):
    person = next((p for p in load(review)["people"] if p["role"] == role), None)
    if person is None:
        sys.exit(f"This review has no {role} link. It was started by an older version of review-room; "
                 "start a new review.")
    return person["token"]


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


def call(review, role, path, payload=None):
    print(request(review, role, path, payload))


def cmd_publish(args):
    with open(args.file, encoding="utf-8") as f:
        payload = json.load(f)
    call(args.review, "leader", "/api/rounds", payload)


def cmd_comments(args):
    call(args.review, "claude", "/api/comments")


def cmd_reply(args):
    call(args.review, "claude", f"/api/comments/{quote(args.comment, safe='')}/replies", {"text": args.text})


def cmd_serve(args):
    Handler.review = args.review
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{server.server_address[1]}"
    with open(os.path.join(args.review, "server.json"), "w", encoding="utf-8") as f:
        json.dump({"url": url}, f)
    print(f"ready {url}", flush=True)
    print(f"leader {url}/?t={token_of(args.review, 'leader')}", flush=True)
    server.serve_forever()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="review_room.py")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("new", help="start a review for a topic")
    p.add_argument("--topic", required=True)
    p.add_argument("--project", default=os.path.basename(os.getcwd()))
    p.add_argument("--leader", default="Leader")
    p.set_defaults(func=cmd_new)
    p = sub.add_parser("publish", help="publish a round (Claude's command)")
    p.add_argument("--review", required=True)
    p.add_argument("--file", required=True, help="JSON file: {\"blocks\": [...]}")
    p.set_defaults(func=cmd_publish)
    p = sub.add_parser("comments", help="print every comment and its replies as JSON (Claude's command)")
    p.add_argument("--review", required=True)
    p.set_defaults(func=cmd_comments)
    p = sub.add_parser("reply", help="reply to a comment as Claude (Claude's command)")
    p.add_argument("--review", required=True)
    p.add_argument("--comment", required=True, help="the comment id, for example c3")
    p.add_argument("--text", required=True)
    p.set_defaults(func=cmd_reply)
    p = sub.add_parser("serve", help="serve the review page")
    p.add_argument("--review", required=True)
    p.add_argument("--port", type=int, default=8790)
    p.set_defaults(func=cmd_serve)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    sys.exit(main())
