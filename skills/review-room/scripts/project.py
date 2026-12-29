#!/usr/bin/env python3
"""review-room: one server per project (ADR-0009).

A project is one folder under REVIEW_ROOM_HOME; each review of the project is a subfolder that holds a
state.json. One server serves all of them on one port: the Home at / and each review under
/r/<review folder>/. This module finds the reviews, keeps the project's own secret link (the Home link),
and finds the server that serves a review. Each review keeps its own secret links in its own state.

Python 3, standard library only.
"""
import json
import os
import re
import secrets
import urllib.error
import urllib.request

# A review's route names its folder. A folder name is what slug() makes: lowercase letters, digits and
# single hyphens. So a route never holds "/", "." or "%", and never reaches outside the project folder.
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
ROUTE = re.compile(r"/r/([^/]*)(/.*)?")
CHECK_TIMEOUT_S = 2   # how long a check waits for a server that may not run any more


def reviews(folder):
    """The folder names of the project's reviews, sorted. A subfolder without a state.json is not a review."""
    try:
        names = os.listdir(folder)
    except FileNotFoundError:
        return []
    return sorted(name for name in names if review_folder(folder, name))


def review_folder(folder, name):
    """The folder of the review with this route name, or None when the project has no such review."""
    if not NAME.fullmatch(name or ""):
        return None
    path = os.path.join(folder, name)
    return path if os.path.isfile(os.path.join(path, "state.json")) else None


def leader_token(folder):
    """The project's leader secret: the token of the Home link. The first call makes it. The file holds a
    secret, so only the owner may read it. It is written whole under a private name and then linked into
    place, which fails when the file exists: two servers that start at once keep one token, and neither
    ever reads a file that is half written."""
    path = os.path.join(folder, "project.json")
    if not os.path.exists(path):
        tmp = private_tmp(path)
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            json.dump({"leader_token": secrets.token_urlsafe(18)}, f)
        try:
            os.link(tmp, path)
        except FileExistsError:
            pass   # another server made it first; its token counts
        finally:
            os.unlink(tmp)
    with open(path, encoding="utf-8") as f:
        return json.load(f)["leader_token"]


def private_tmp(path):
    """A name next to path that only this process uses, for a file it writes whole before it moves it."""
    return f"{path}.{os.getpid()}.{secrets.token_hex(4)}.tmp"


def server_of(folder):
    """The URL in a folder's server.json: the project's server for a project folder; for a review folder,
    the server that an older version started for that one review. None when there is no file."""
    try:
        with open(os.path.join(folder, "server.json"), encoding="utf-8") as f:
            return json.load(f)["url"]
    except (FileNotFoundError, ValueError, KeyError):
        return None


def record_server(folder, url):
    """Write the project server's URL, so that the commands and a second serve find it."""
    tmp = private_tmp(os.path.join(folder, "server.json"))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"url": url}, f)
    os.replace(tmp, os.path.join(folder, "server.json"))


class NoAnswerInTime(Exception):
    """A server took the connection but did not answer in time: it may be busy, not stopped."""


def answer(url):
    """The JSON answer of a GET, or None when nothing listens or the answer is not 200 with JSON.
    Raise NoAnswerInTime when the server does not answer within CHECK_TIMEOUT_S."""
    try:
        with urllib.request.urlopen(url, timeout=CHECK_TIMEOUT_S) as r:
            return json.loads(r.read().decode("utf-8")) if r.status == 200 else None
    except TimeoutError as e:
        raise NoAnswerInTime(url) from e
    except urllib.error.URLError as e:
        if isinstance(e.reason, TimeoutError):
            raise NoAnswerInTime(url) from e
        return None
    except (OSError, ValueError):
        return None


def runs(folder, token):
    """The URL of the project's server when it runs and knows this project's Home link, or None."""
    url = server_of(folder)
    try:
        return url if url and answer(f"{url}/api/home?t={token}") is not None else None
    except NoAnswerInTime:
        return None


def older_server(review, topic, claude):
    """The URL of a server of an older version that still serves this one review at the root of its own
    port, or None. While it runs, it alone writes the review, so the project's server leaves it alone.
    The check asks that server for the review's state with Claude's link (claude, the token): only that
    review's server answers it with the review's topic. A server that takes the connection but does not
    answer in time counts as still running: a wrong "it stopped" would let two servers write one review."""
    url = server_of(review)
    if not url or not claude:
        return None
    try:
        found = answer(f"{url}/api/state?t={claude}")
    except NoAnswerInTime:
        return url
    return url if isinstance(found, dict) and found.get("topic") == topic else None
