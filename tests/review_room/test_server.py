"""review-room: tests at seam 1, the local server's HTTP interface.

Each test starts a real server on a temporary data folder and talks to it the
way the page and Claude's commands do. Nothing here reads the data files.
These are medium tests: they use real processes and loopback HTTP.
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
        self.claude = started["claude_token"]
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

    def post(self, path, payload):
        req = urllib.request.Request(self.base + path, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def post_raw(self, path, data, length=None):
        req = urllib.request.Request(self.base + path, data=data, method="POST",
                                     headers={"Content-Type": "application/json",
                                              **({"Content-Length": str(length)} if length is not None else {})})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_starting_a_review_gives_the_leader_a_link_and_keeps_data_out_of_the_repo(self):
        self.assertTrue(self.review.startswith(self.home))
        self.assertEqual(self.leader_line, ["leader", f"{self.base}/?t={self.leader}"])

    def test_the_leader_link_serves_the_page(self):
        status, body = self.get(f"/?t={self.leader}")
        self.assertEqual(status, 200)
        self.assertIn("<title>", body)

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

    def test_starting_the_same_review_again_keeps_the_existing_one(self):
        again = subprocess.run([sys.executable, "-I", CLI, "new", "--topic", "CSV export", "--project", "demo"],
                               env=self.env, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(again.returncode, 0)
        self.assertIn("already exists", again.stderr)
        self.assertEqual(self.get(f"/?t={self.leader}")[0], 200)   # the old leader link still works

    def test_review_data_is_private_to_the_user(self):
        self.assertEqual(os.stat(self.review).st_mode & 0o777, 0o700)

    def test_a_round_with_an_unknown_block_type_is_rejected(self):
        status, body = self.post(f"/api/rounds?t={self.leader}",
                                 {"blocks": [{"id": "x", "type": "secton", "title": "T", "text": "x"}]})
        self.assertEqual(status, 400)
        self.assertIn("secton", body)

    def test_malformed_requests_get_a_clear_error_not_a_crash(self):
        self.assertEqual(self.post_raw(f"/api/rounds?t={self.leader}", b"[1, 2]"), 400)
        self.assertEqual(self.post(f"/api/rounds?t={self.leader}", {"blocks": ["not a block"]})[0], 400)
        self.assertEqual(self.get("/?t=%C3%A9t%C3%A9")[0], 403)

    def test_an_oversized_request_is_refused(self):
        self.assertEqual(self.post_raw(f"/api/rounds?t={self.leader}", b"{}", length=10_000_000), 413)

    def test_pages_carry_protective_headers(self):
        with urllib.request.urlopen(f"{self.base}/?t={self.leader}", timeout=10) as r:
            self.assertEqual(r.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertIn("default-src 'self'", r.headers.get("Content-Security-Policy", ""))

    def test_a_wrong_or_missing_link_is_refused(self):
        self.assertEqual(self.get("/?t=not-a-token")[0], 403)
        self.assertEqual(self.get("/")[0], 403)

    def test_every_item_of_a_round_keeps_its_own_id(self):
        round_ = {"blocks": [{"id": "stories", "type": "section", "title": "User stories", "blocks": [
            {"id": "stories-intro", "type": "paragraph", "text": "Each story is one item."},
            {"id": "us-1", "type": "item", "text": "As the leader, I want a page."}]}]}
        self.assertEqual(self.post(f"/api/rounds?t={self.leader}", round_)[0], 201)
        section = json.loads(self.get(f"/api/state?t={self.leader}")[1])["blocks"][0]
        self.assertEqual([b["id"] for b in section["blocks"]], ["stories-intro", "us-1"])

    def test_a_round_with_two_items_of_the_same_id_is_rejected(self):
        status, body = self.post(f"/api/rounds?t={self.leader}", {"blocks": [
            {"id": "stories", "type": "section", "title": "S", "blocks": [
                {"id": "us-1", "type": "item", "text": "a"}, {"id": "us-1", "type": "item", "text": "b"}]}]})
        self.assertEqual(status, 400)
        self.assertIn("us-1", body)

    def test_a_block_with_an_empty_id_is_rejected(self):
        for round_ in [{"blocks": [{"id": "", "type": "section", "title": "S"}]},
                       {"blocks": [{"id": "s", "type": "section", "title": "S",
                                    "blocks": [{"id": " ", "type": "item", "text": "a"}]}]}]:
            self.assertEqual(self.post(f"/api/rounds?t={self.leader}", round_)[0], 400)

    def test_an_item_of_an_unknown_type_inside_a_section_is_rejected(self):
        status, body = self.post(f"/api/rounds?t={self.leader}", {"blocks": [
            {"id": "s", "type": "section", "title": "S", "blocks": [{"id": "x", "type": "itme", "text": "a"}]}]})
        self.assertEqual(status, 400)
        self.assertIn("itme", body)

    # Comments in place. Roles today: the leader, Claude, and a wrong or missing link.

    STORIES = {"blocks": [{"id": "stories", "type": "section", "title": "User stories", "blocks": [
        {"id": "stories-intro", "type": "paragraph", "text": "Each story is one item."},
        {"id": "us-1", "type": "item", "text": "As the leader, I want a page, so that I read in a browser."}]}]}

    def publish_stories(self):
        self.assertEqual(self.post(f"/api/rounds?t={self.leader}", self.STORIES)[0], 201)

    def comments(self, token):
        status, body = self.get(f"/api/comments?t={token}")
        self.assertEqual(status, 200)
        return json.loads(body)["comments"]

    def test_the_leader_comments_on_one_list_item_and_it_is_kept_with_name_and_round(self):
        self.publish_stories()
        status, body = self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        self.assertEqual(status, 201)
        [comment] = self.comments(self.leader)
        self.assertEqual(comment["id"], json.loads(body)["id"])
        self.assertEqual((comment["block"], comment["author"], comment["round"], comment["text"]),
                         ("us-1", "Leader", 1, "Which browser?"))
        self.assertEqual(comment["replies"], [])

    def test_the_page_data_says_who_is_reading(self):
        me = lambda token: json.loads(self.get(f"/api/state?t={token}")[1])["me"]
        self.assertEqual(me(self.leader), {"name": "Leader", "role": "leader"})
        self.assertEqual(me(self.claude), {"name": "Claude", "role": "claude"})

    def test_the_leader_comments_on_a_whole_section(self):
        self.publish_stories()
        self.assertEqual(self.post(f"/api/comments?t={self.leader}", {"block": "stories", "text": "Good."})[0], 201)
        self.assertEqual(self.comments(self.leader)[0]["block"], "stories")

    def test_a_comment_can_quote_a_selection_of_its_item(self):
        self.publish_stories()
        status, _ = self.post(f"/api/comments?t={self.leader}",
                              {"block": "us-1", "quote": "read in a browser", "text": "Also on a phone?"})
        self.assertEqual(status, 201)
        self.assertEqual(self.comments(self.leader)[0]["quote"], "read in a browser")

    def test_a_quote_across_two_paragraphs_of_a_section_is_accepted(self):
        self.post(f"/api/rounds?t={self.leader}", {"blocks": [{"id": "problem", "type": "section",
                  "title": "Problem", "text": "First paragraph ends here.\n \n  Second one starts here."}]})
        status, _ = self.post(f"/api/comments?t={self.leader}",
                              {"block": "problem", "quote": "ends here.\n\nSecond one", "text": "Join them?"})
        self.assertEqual(status, 201)

    def test_a_quote_that_is_not_in_the_item_is_rejected(self):
        self.publish_stories()
        status, body = self.post(f"/api/comments?t={self.leader}",
                                 {"block": "us-1", "quote": "not in the story", "text": "x"})
        self.assertEqual(status, 400)
        self.assertIn("quote", body)

    def test_a_comment_on_an_item_that_is_not_in_the_round_is_rejected(self):
        self.publish_stories()
        status, body = self.post(f"/api/comments?t={self.leader}", {"block": "us-99", "text": "x"})
        self.assertEqual(status, 400)
        self.assertIn("us-99", body)

    def test_an_empty_comment_is_rejected(self):
        self.publish_stories()
        for text in ["", "   ", None, 7]:
            self.assertEqual(self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": text})[0], 400)

    def test_a_wrong_or_missing_link_cannot_read_or_write_comments(self):
        self.publish_stories()
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Kept"})
        cid = self.comments(self.leader)[0]["id"]
        for token in ["not-a-token", ""]:
            self.assertEqual(self.get(f"/api/comments?t={token}")[0], 403)
            self.assertEqual(self.post(f"/api/comments?t={token}", {"block": "us-1", "text": "x"})[0], 403)
            self.assertEqual(self.post(f"/api/comments/{cid}/replies?t={token}", {"text": "x"})[0], 403)
        self.assertEqual(len(self.comments(self.leader)), 1)
        self.assertEqual(self.comments(self.leader)[0]["replies"], [])

    def test_claude_reads_the_comments_and_replies_with_its_commands(self):
        self.publish_stories()
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        [comment] = json.loads(run("comments", "--review", self.review, env=self.env))["comments"]
        self.assertEqual(comment["text"], "Which browser?")
        run("reply", "--review", self.review, "--comment", comment["id"], "--text", "Any current browser.",
            env=self.env)
        [reply] = self.comments(self.leader)[0]["replies"]
        self.assertEqual((reply["author"], reply["round"], reply["text"]), ("Claude", 1, "Any current browser."))

    def test_the_leader_replies_in_the_same_conversation(self):
        self.publish_stories()
        _, body = self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        cid = json.loads(body)["id"]
        self.post(f"/api/comments/{cid}/replies?t={self.claude}", {"text": "Any current browser."})
        self.assertEqual(self.post(f"/api/comments/{cid}/replies?t={self.leader}", {"text": "Good."})[0], 201)
        self.assertEqual([r["author"] for r in self.comments(self.leader)[0]["replies"]], ["Claude", "Leader"])

    def test_claude_replies_but_does_not_start_comments_or_publish(self):
        self.publish_stories()
        self.assertEqual(self.post(f"/api/comments?t={self.claude}", {"block": "us-1", "text": "x"})[0], 403)
        self.assertEqual(self.post(f"/api/rounds?t={self.claude}", self.STORIES)[0], 403)
        self.assertEqual(self.comments(self.claude), [])

    def test_a_reply_to_an_unknown_comment_is_not_found(self):
        self.publish_stories()
        self.assertEqual(self.post(f"/api/comments/c999/replies?t={self.claude}", {"text": "x"})[0], 404)

    def test_an_empty_reply_is_rejected(self):
        self.publish_stories()
        _, body = self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        cid = json.loads(body)["id"]
        self.assertEqual(self.post(f"/api/comments/{cid}/replies?t={self.claude}", {"text": " "})[0], 400)

    def test_comments_stay_with_their_item_and_their_round_in_the_next_round(self):
        self.publish_stories()
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Round one"})
        self.publish_stories()
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Round two"})
        self.assertEqual([(c["block"], c["round"], c["text"]) for c in self.comments(self.leader)],
                         [("us-1", 1, "Round one"), ("us-1", 2, "Round two")])


if __name__ == "__main__":
    unittest.main()
