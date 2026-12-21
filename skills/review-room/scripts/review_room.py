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
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PAGE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "page")
LOCK = threading.Lock()
MAX_BODY = 1_000_000          # bytes; a round is text, not uploads
BLOCK_TYPES = {"section"}     # grows as the page learns new kinds of block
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


def round_problem(blocks):
    """Why a round cannot be published, or None."""
    if not isinstance(blocks, list):
        return "A round needs a list of blocks."
    for block in blocks:
        if not isinstance(block, dict) or not isinstance(block.get("id"), str):
            return "Each block must be an object with a text \"id\"."
        if block.get("type") not in BLOCK_TYPES:
            return f"Unknown block type {block.get('type')!r}; known types: {', '.join(sorted(BLOCK_TYPES))}."
    return None


def cmd_new(args):
    review = os.path.join(home(), slug(args.project), slug(args.topic))
    if os.path.exists(state_path(review)):
        sys.exit(f"A review for this topic already exists: {review}\n"
                 "Serve it with: review_room.py serve --review <that folder>")
    os.makedirs(review, mode=0o700, exist_ok=True)
    os.chmod(review, 0o700)
    token = secrets.token_urlsafe(18)
    save(review, {"topic": args.topic, "people": [{"name": args.leader, "role": "leader", "token": token}],
                  "rounds": []})
    print(json.dumps({"review": review, "leader_token": token}))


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
        if self.person(query) is None:
            return self.send(403, "This link is not valid.")
        if url.path == "/api/state":
            with LOCK:
                state = load(self.review)
            latest = state["rounds"][-1] if state["rounds"] else {"number": 0, "blocks": []}
            return self.send(200, json.dumps({"topic": state["topic"], "round": latest["number"],
                                              "blocks": latest["blocks"]}), "application/json")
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
        return self.send(404, "Not found.")


def server_url(review):
    with open(os.path.join(review, "server.json"), encoding="utf-8") as f:
        return json.load(f)["url"]


def leader_token(review):
    return next(p["token"] for p in load(review)["people"] if p["role"] == "leader")


def cmd_publish(args):
    with open(args.file, encoding="utf-8") as f:
        payload = json.load(f)
    req = urllib.request.Request(f"{server_url(args.review)}/api/rounds?t={leader_token(args.review)}",
                                 data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        print(r.read().decode("utf-8"))


def cmd_serve(args):
    Handler.review = args.review
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{server.server_address[1]}"
    with open(os.path.join(args.review, "server.json"), "w", encoding="utf-8") as f:
        json.dump({"url": url}, f)
    print(f"ready {url}", flush=True)
    print(f"leader {url}/?t={leader_token(args.review)}", flush=True)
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
    p = sub.add_parser("serve", help="serve the review page")
    p.add_argument("--review", required=True)
    p.add_argument("--port", type=int, default=8790)
    p.set_defaults(func=cmd_serve)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    sys.exit(main())
