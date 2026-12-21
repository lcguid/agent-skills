"""review-room: tests at seam 1, the local server's HTTP interface.

Each test starts a real server on a temporary data folder and talks to it the
way the page and Claude's commands do. Nothing here reads the data files.
"""
import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CLI = os.path.join(REPO, "skills", "review-room", "scripts", "review_room.py")


def run(*args, env):
    out = subprocess.run([sys.executable, "-I", CLI, *args], env=env, capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        raise AssertionError(f"review_room.py {' '.join(args)} failed: {out.stderr}")
    return out.stdout


def read_line(stream, timeout=10):
    """One line of server output, or "" if none arrives in time (never hang).

    The pipe is unbuffered, so readline() takes exactly one line and never
    pulls the next one into a buffer that select() cannot see.
    """
    ready, _, _ = select.select([stream], [], [], timeout)
    return stream.readline().decode() if ready else ""


class ReviewServer(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="review-room-test-")
        self.env = dict(os.environ, REVIEW_ROOM_HOME=self.home)
        started = json.loads(run("new", "--topic", "CSV export", "--project", "demo", env=self.env))
        self.review = started["review"]
        self.leader = started["leader_token"]
        self.server = subprocess.Popen(
            [sys.executable, "-I", CLI, "serve", "--review", self.review, "--port", "0"],
            env=self.env, stdout=subprocess.PIPE, bufsize=0)
        ready = read_line(self.server.stdout).split()   # "ready <base-url>"
        self.assertEqual(ready[0], "ready")
        self.base = ready[1]
        self.leader_line = read_line(self.server.stdout).split()   # "leader <link>"

    def tearDown(self):
        self.server.terminate()
        self.server.wait(timeout=10)
        self.server.stdout.close()
        shutil.rmtree(self.home, ignore_errors=True)

    def get(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def test_starting_a_review_gives_the_leader_a_link_and_keeps_data_out_of_the_repo(self):
        self.assertTrue(self.review.startswith(self.home))
        self.assertEqual(self.leader_line, ["leader", f"{self.base}/?t={self.leader}"])

    def test_the_leader_link_serves_the_page(self):
        status, body = self.get(f"/?t={self.leader}")
        self.assertEqual(status, 200)
        self.assertIn("<title>", body)

    def post(self, path, payload):
        req = urllib.request.Request(self.base + path, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def test_claude_publishes_a_round_and_the_page_data_shows_it(self):
        round_file = os.path.join(self.home, "round.json")
        with open(round_file, "w") as f:
            json.dump({"blocks": [{"id": "problem", "type": "section", "title": "Problem",
                                   "text": "Reviews happen in a terminal."}]}, f)
        run("publish", "--review", self.review, "--file", round_file, env=self.env)
        status, body = self.get(f"/api/state?t={self.leader}")
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertEqual(state["round"], 1)
        self.assertEqual(state["blocks"][0]["title"], "Problem")
        self.assertEqual(state["topic"], "CSV export")

    def test_publishing_needs_the_leader_link(self):
        status, _ = self.post("/api/rounds?t=not-a-token", {"blocks": []})
        self.assertEqual(status, 403)

    def test_a_wrong_or_missing_link_is_refused(self):
        self.assertEqual(self.get("/?t=not-a-token")[0], 403)
        self.assertEqual(self.get("/")[0], 403)


if __name__ == "__main__":
    unittest.main()
