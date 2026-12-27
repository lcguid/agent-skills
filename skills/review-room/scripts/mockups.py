#!/usr/bin/env python3
"""review-room: mockups, and the locked frame they run in (ADR-0008).

A mockup is one self-contained HTML file that Claude writes, with an optional PNG screenshot. The
review page must never let it run with access to the page, its data or a secret link. So the server
stores each mockup under a random name, serves it only on its own route, never with review data, and
always under a sandbox policy: scripts run, but in an opaque origin, with no network, no forms, no
popups and no top navigation. The page shows the screenshot as a plain image and opens the mockup only
in an <iframe sandbox="allow-scripts">. Each layer holds on its own if the other one fails.

Python 3, standard library only.
"""
import base64
import binascii
import os
import re
import secrets
import struct

MAX_HTML = 500_000            # bytes in one mockup's HTML file
MAX_PNG = 2_000_000           # bytes in one screenshot
MAX_TITLE = 120               # characters in a mockup's title
MAX_UPLOAD = 12_000_000       # bytes in one request that publishes mockups: three files and their screenshots, in base64
FIELDS = ("title", "caption", "html", "screenshot")
# How many mockups answer each kind of Show me request; a mockup that nobody asked for comes alone or in a set of up to three.
COUNTS = {"mockup": (1, "one mockup"), "options": (3, "three mockups")}
MOST_UNASKED = 3
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
PNG_END = b"\x00\x00\x00\x00IEND\xaeB`\x82"
# The route of a stored mockup: a random name of 32 lowercase hex digits, and ".png" for its screenshot.
ROUTE = re.compile(r"/mockups/([0-9a-f]{32})(\.png)?")
# The response policy of a mockup. "sandbox allow-scripts" gives the document an opaque origin, so it
# cannot read the review page, its storage or its cookies, and it has no forms, popups, modals or top
# navigation. The fetch rules below give it no network at all: everything it needs is inline.
FRAME_POLICY = "; ".join([
    "sandbox allow-scripts",
    "default-src 'none'",
    "script-src 'unsafe-inline'",
    "style-src 'unsafe-inline'",
    "img-src data: blob:",
    "font-src data:",
    "media-src data: blob:",
    "connect-src 'none'",
    "frame-src 'none'",
    "worker-src 'none'",
    "form-action 'none'",
    "base-uri 'none'",
])
SCREENSHOT_POLICY = "sandbox; default-src 'none'"   # an image opened on its own runs nothing either


def folder(review):
    return os.path.join(review, "mockups")


def png_problem(data):
    """Why these bytes are not a PNG image that the page may show, or None."""
    if len(data) > MAX_PNG:
        return f"A screenshot has at most {MAX_PNG} bytes; this one has {len(data)}."
    if not data.startswith(PNG_MAGIC) or data[12:16] != b"IHDR" or not data.endswith(PNG_END) or len(data) < 33:
        return "A screenshot must be a PNG image: it starts with the PNG signature and an IHDR chunk, and ends with IEND."
    width, height = struct.unpack(">II", data[16:24])
    if not (0 < width <= 10_000 and 0 < height <= 20_000):
        return "A screenshot must be a PNG image between 1 and 10000 pixels wide and 1 and 20000 pixels high."
    return None


def mockup_problem(mockup, n):
    """Why one mockup that Claude publishes is not usable, or None. On success it also holds the decoded screenshot."""
    where = f"Mockup {n + 1}"
    if not isinstance(mockup, dict):
        return f"{where} must be an object: a \"title\", an optional \"caption\", the \"html\" and an optional \"screenshot\"."
    extra = sorted(set(mockup) - set(FIELDS))
    if extra:
        return f"{where} holds only {', '.join(FIELDS)}; remove {', '.join(extra)}."
    title = mockup.get("title")
    if not isinstance(title, str) or not title.strip() or len(title) > MAX_TITLE or "\n" in title:
        return f"{where} needs a \"title\" of one line with at most {MAX_TITLE} characters."
    if not isinstance(mockup.get("caption", ""), str):
        return f"{where}: a \"caption\" is text."
    html = mockup.get("html")
    if not isinstance(html, str) or not html.strip():
        return f"{where} needs its \"html\": the text of one self-contained HTML file."
    size = len(html.encode("utf-8"))
    if size > MAX_HTML:
        return f"{where}: an HTML file has at most {MAX_HTML} bytes; this one has {size}."
    if "screenshot" in mockup:
        if not isinstance(mockup["screenshot"], str):
            return f"{where}: a \"screenshot\" is a PNG image in base64."
        try:
            data = base64.b64decode(mockup["screenshot"], validate=True)
        except (binascii.Error, ValueError):
            return f"{where}: the \"screenshot\" is not valid base64. A screenshot is a PNG image in base64."
        problem = png_problem(data)
        if problem:
            return f"{where}: {problem}"
    return None


def set_problem(mockups, choice):
    """Why this list of mockups does not answer a request for `choice` (None: shown unasked), or None."""
    if not isinstance(mockups, list) or not mockups:
        return "\"mockups\" must be a list of one to three mockups."
    if choice is None:
        if len(mockups) > MOST_UNASKED:
            return f"A card takes one to {MOST_UNASKED} mockups at a time; this list has {len(mockups)}."
    else:
        count, words = COUNTS[choice]
        if len(mockups) != count:
            return f"This request asks for exactly {words}; this list has {len(mockups)}."
    return next((p for p in (mockup_problem(m, n) for n, m in enumerate(mockups)) if p), None)


def store(review, mockup):
    """Write a checked mockup (and its screenshot) under a new random name; return what the page reads of it."""
    os.makedirs(folder(review), mode=0o700, exist_ok=True)
    name = secrets.token_hex(16)
    live = f"/mockups/{name}"
    write(os.path.join(folder(review), name + ".html"), mockup["html"].encode("utf-8"))
    screenshot = None
    if "screenshot" in mockup:
        write(os.path.join(folder(review), name + ".png"), base64.b64decode(mockup["screenshot"], validate=True))
        screenshot = live + ".png"
    return {"title": mockup["title"].strip(), "caption": mockup.get("caption", "").strip(),
            "live": live, "screenshot": screenshot}


def write(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def read(review, path):
    """The stored file at a mockup route, as (bytes, content type, policy), or None when there is none.

    Only a name the server made can match; the name never reaches the file system unchecked."""
    match = ROUTE.fullmatch(path)
    if not match:
        return None
    name, png = match.groups()
    file = os.path.join(folder(review), name + (".png" if png else ".html"))
    try:
        with open(file, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        return None
    if png:
        return data, "image/png", SCREENSHOT_POLICY
    return data, "text/html; charset=utf-8", FRAME_POLICY
