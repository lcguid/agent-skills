"""review-room: tests at seam 1, the local server's HTTP interface.

Each test starts a real server on a temporary data folder and talks to it the
way the page and Claude's commands do. Nothing here reads the data files.
These are medium tests: they use real processes and loopback HTTP.
"""
import base64
import calendar
import json
import os
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import time
import urllib.request
import zlib

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CLI = os.path.join(REPO, "skills", "review-room", "scripts", "review_room.py")
FAKE_GH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_gh")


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
        # A fake gh comes first on the PATH, so no test ever calls GitHub. The ticket tracker refreshes
        # often and gives up on a slow gh soon, so a test sees a refresh without a long wait.
        self.env = dict(os.environ, REVIEW_ROOM_HOME=self.home, PATH=FAKE_GH + os.pathsep + os.environ["PATH"],
                        REVIEW_ROOM_TICKETS_S="0.2", REVIEW_ROOM_GH_TIMEOUT_S="1")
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

    def test_the_server_serves_the_bundled_reading_font_and_nothing_else_from_its_folder(self):
        for name in ["AtkinsonHyperlegibleNext-latin.woff2", "AtkinsonHyperlegibleNext-latin-ext.woff2"]:
            with urllib.request.urlopen(f"{self.base}/fonts/{name}", timeout=10) as r:
                self.assertEqual(r.status, 200)
                self.assertEqual(r.headers.get("Content-Type"), "font/woff2")
                self.assertEqual(r.read(4), b"wOF2")
        for path in ["/fonts/OFL.txt", "/fonts/other.woff2", "/fonts/../scripts/review_room.py"]:
            self.assertEqual(self.get(path)[0], 403, path)   # not a page file: refused like any request without a link

    def test_the_server_serves_the_early_theme_script_of_the_page(self):
        status, body = self.get("/theme.js")
        self.assertEqual(status, 200)
        self.assertIn("review-room:theme", body)
        status, page = self.get(f"/?t={self.leader}")
        self.assertIn('<script src="/theme.js"></script>', page.split("<body>")[0])   # it runs before the page shows

    def test_the_server_serves_the_rating_scales_before_the_page_script(self):
        status, body = self.get("/scales.js")
        self.assertEqual(status, 200)
        for name in ["Easy to use", "Gets it right", "Safe to do", "Cheap to build"]:
            self.assertIn(name, body)
        for key in ["user_experience", "correctness", "risk", "cost"]:   # the keys of "ratings" in a round
            self.assertIn(f"key: '{key}'", body)
        status, page = self.get(f"/?t={self.leader}")
        self.assertLess(page.index('<script src="/scales.js"></script>'), page.index('<script src="/page.js"></script>'))

    def test_the_page_data_names_the_project_that_new_stored(self):
        self.assertEqual(json.loads(self.get(f"/api/state?t={self.leader}")[1])["project"], "demo")

    def test_a_review_made_before_the_project_was_stored_reads_it_from_its_folder_name(self):
        # An old review is a fixture here: its state.json has no "project", like one made before #76.
        old = os.path.join(self.home, "agent-skills", "old-topic")
        os.makedirs(old)
        with open(os.path.join(self.review, "state.json")) as f:
            state = json.load(f)
        del state["project"]
        with open(os.path.join(old, "state.json"), "w") as f:
            json.dump(state, f)
        server = subprocess.Popen([sys.executable, "-I", CLI, "serve", "--review", old, "--port", "0"],
                                  env=self.env, stdout=subprocess.PIPE, bufsize=0)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait, timeout=10)
        self.addCleanup(server.terminate)
        base = read_line(server.stdout).split()[1]
        with urllib.request.urlopen(f"{base}/api/state?t={self.leader}", timeout=10) as r:
            self.assertEqual(json.loads(r.read())["project"], "agent-skills")

    def test_the_server_serves_the_tab_icon_from_its_own_files_for_both_browser_themes(self):
        with urllib.request.urlopen(f"{self.base}/icon.svg", timeout=10) as r:   # no link: it holds no review data
            self.assertEqual(r.status, 200)
            self.assertEqual(r.headers.get("Content-Type"), "image/svg+xml")
            self.assertEqual(r.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertIn("default-src 'none'", r.headers.get("Content-Security-Policy", ""))   # no script, no fetch
            icon = r.read().decode()
        self.assertIn("<svg", icon)
        self.assertIn("prefers-color-scheme: dark", icon)
        self.assertNotIn("<script", icon)
        self.assertNotRegex(icon.replace('xmlns="http://www.w3.org/2000/svg"', ""), r"https?:|//")   # no external request
        page = self.get(f"/?t={self.leader}")[1].split("<body>")[0]
        self.assertIn('<link rel="icon" href="/icon.svg" type="image/svg+xml">', page)

    def test_the_server_serves_the_tab_icon_with_a_green_dot_from_its_own_files(self):
        with urllib.request.urlopen(f"{self.base}/icon-new.svg", timeout=10) as r:   # no link: it holds no review data
            self.assertEqual(r.status, 200)
            self.assertEqual(r.headers.get("Content-Type"), "image/svg+xml")
            self.assertEqual(r.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertIn("default-src 'none'", r.headers.get("Content-Security-Policy", ""))   # no script, no fetch
            icon = r.read().decode()
        with urllib.request.urlopen(f"{self.base}/icon.svg", timeout=10) as r:
            plain = r.read().decode()
        self.assertIn('class="dot"', icon)
        self.assertNotIn('class="dot"', plain)
        self.assertIn("prefers-color-scheme: dark", icon)
        self.assertNotIn("<script", icon)
        self.assertNotRegex(icon.replace('xmlns="http://www.w3.org/2000/svg"', ""), r"https?:|//")   # no external request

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

    # Thread state: Waiting for Claude or Answered, worked out by the server from the messages.

    def thread_states(self, token):
        return [(c["text"], c["state"]) for c in self.comments(token)]

    def test_a_thread_waits_for_claude_until_claude_replies_and_waits_again_after_a_new_message(self):
        self.publish_stories()
        _, body = self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        cid = json.loads(body)["id"]
        self.assertEqual(self.thread_states(self.leader), [("Which browser?", "waiting")])
        self.post(f"/api/comments/{cid}/replies?t={self.claude}", {"text": "Any current browser."})
        self.assertEqual(self.thread_states(self.leader), [("Which browser?", "answered")])
        self.post(f"/api/comments/{cid}/replies?t={self.leader}", {"text": "And phones?"})
        self.assertEqual(self.thread_states(self.leader), [("Which browser?", "waiting")])

    def test_every_role_and_claudes_comments_command_receive_the_same_thread_state(self):
        self.publish_stories()
        ana = self.invite("Ana")
        _, body = self.post(f"/api/comments?t={ana}", {"block": "us-1", "text": "Phones too?"})
        self.post(f"/api/comments?t={self.leader}", {"block": "stories", "text": "Good list."})
        run("reply", "--review", self.review, "--comment", json.loads(body)["id"], "--text", "Yes.", env=self.env)
        want = [("Phones too?", "answered"), ("Good list.", "waiting")]
        for token in [self.leader, self.claude, ana]:
            self.assertEqual(self.thread_states(token), want)
        listed = json.loads(run("comments", "--review", self.review, env=self.env))["comments"]
        self.assertEqual([(c["text"], c["state"]) for c in listed], want)

    def test_a_reply_from_an_invited_person_after_claude_makes_the_thread_wait_again(self):
        self.publish_stories()
        ana = self.invite("Ana")
        _, body = self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        cid = json.loads(body)["id"]
        self.post(f"/api/comments/{cid}/replies?t={self.claude}", {"text": "Any current browser."})
        self.post(f"/api/comments/{cid}/replies?t={ana}", {"text": "Not on my old phone."})
        self.assertEqual(self.thread_states(self.leader), [("Which browser?", "waiting")])

    # Submit, the event log, and the next round on the same link.

    def state(self, token):
        status, body = self.get(f"/api/state?t={token}")
        self.assertEqual(status, 200)
        return json.loads(body)

    def events(self, token, after=0):
        status, body = self.get(f"/api/events?t={token}&after={after}")
        self.assertEqual(status, 200)
        return json.loads(body)["events"]

    def wait(self, *args, timeout="5"):
        """Claude's wait command; it returns when the event log has a new line."""
        return subprocess.run([sys.executable, "-I", CLI, "wait", "--review", self.review,
                               "--timeout", timeout, *args],
                              env=self.env, capture_output=True, text=True, timeout=30)

    def test_the_leader_submits_a_round_and_it_is_recorded_for_that_round(self):
        self.publish_stories()
        self.assertFalse(self.state(self.leader)["submitted"])
        status, body = self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(body)["round"], 1)
        self.assertTrue(self.state(self.leader)["submitted"])
        self.assertTrue(self.state(self.claude)["submitted"])

    def test_a_submit_appends_one_line_to_the_event_log(self):
        self.publish_stories()
        self.assertEqual(self.events(self.claude), [])
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        [event] = self.events(self.claude)
        self.assertEqual((event["n"], event["type"], event["round"]), (1, "submit", 1))
        self.assertEqual(self.events(self.claude, after=1), [])

    def test_a_round_is_submitted_once_and_the_next_round_can_be_submitted_again(self):
        self.publish_stories()
        self.assertEqual(self.post(f"/api/submit?t={self.leader}", {"round": 1})[0], 201)
        status, body = self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual(status, 409)
        self.assertIn("already", body)
        self.publish_stories()
        self.assertFalse(self.state(self.leader)["submitted"])
        self.assertEqual(self.post(f"/api/submit?t={self.leader}", {"round": 2})[0], 201)
        self.assertEqual([(e["n"], e["round"]) for e in self.events(self.leader)], [(1, 1), (2, 2)])

    def test_a_submit_names_the_round_the_leader_read_and_a_newer_round_refuses_it(self):
        self.publish_stories()
        self.publish_stories()
        status, body = self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual(status, 409)
        self.assertIn("round 2", body)
        for payload in [{}, {"round": "2"}]:
            self.assertEqual(self.post(f"/api/submit?t={self.leader}", payload)[0], 400)
        self.assertFalse(self.state(self.leader)["submitted"])
        self.assertEqual(self.events(self.leader), [])

    def test_nothing_can_be_submitted_before_the_first_round(self):
        status, _ = self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual(status, 409)
        self.assertEqual(self.events(self.leader), [])

    def test_only_the_leader_submits(self):
        self.publish_stories()
        for token in [self.claude, "not-a-token", ""]:
            self.assertEqual(self.post(f"/api/submit?t={token}", {"round": 1})[0], 403)
        self.assertFalse(self.state(self.leader)["submitted"])
        self.assertEqual(self.events(self.leader), [])

    def test_the_leader_and_claude_read_the_event_log_and_a_wrong_or_missing_link_does_not(self):
        self.publish_stories()
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual(len(self.events(self.leader)), 1)
        self.assertEqual(len(self.events(self.claude)), 1)
        for token in ["not-a-token", ""]:
            self.assertEqual(self.get(f"/api/events?t={token}&after=0")[0], 403)

    def test_a_bad_after_value_gets_a_clear_error(self):
        self.assertEqual(self.get(f"/api/events?t={self.claude}&after=soon")[0], 400)

    def test_claudes_wait_command_returns_the_submit_that_wakes_it(self):
        self.publish_stories()
        waiting = subprocess.Popen([sys.executable, "-I", CLI, "wait", "--review", self.review, "--after", "0"],
                                   env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(waiting.kill)
        self.assertIsNone(waiting.poll())   # nothing to wake it yet
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        out, _ = waiting.communicate(timeout=15)
        self.assertEqual(waiting.returncode, 0)
        [line] = out.splitlines()
        self.assertEqual((json.loads(line)["type"], json.loads(line)["round"]), ("submit", 1))

    def test_the_wait_command_returns_at_once_for_a_submit_it_has_not_seen(self):
        self.publish_stories()
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual(json.loads(self.wait("--after", "0").stdout)["n"], 1)

    def test_the_wait_command_without_after_waits_for_a_new_line_only(self):
        self.publish_stories()
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        quiet = self.wait(timeout="1")
        self.assertEqual(quiet.returncode, 2)
        self.assertEqual(quiet.stdout, "")
        self.assertIn("No new event", quiet.stderr)

    def test_a_republished_round_keeps_the_same_link_and_marks_changed_blocks_new(self):
        self.publish_stories()
        self.assertEqual(self.state(self.leader)["new"], [])   # the first round has nothing to compare with
        changed = {"changes": ["Story 1 now names the phone.", "Story 2 is new."],
                   "blocks": [{"id": "stories", "type": "section", "title": "User stories", "blocks": [
                       {"id": "stories-intro", "type": "paragraph", "text": "Each story is one item."},
                       {"id": "us-1", "type": "item", "text": "As the leader, I want a page on my phone."},
                       {"id": "us-2", "type": "item", "text": "As the leader, I want to invite people."}]}]}
        self.assertEqual(self.post(f"/api/rounds?t={self.leader}", changed)[0], 201)
        state = self.state(self.leader)   # the same leader link reads the new round
        self.assertEqual(state["round"], 2)
        self.assertEqual(sorted(state["new"]), ["us-1", "us-2"])
        self.assertEqual(state["changes"], ["Story 1 now names the phone.", "Story 2 is new."])

    def test_a_changed_section_title_marks_only_the_section_new(self):
        self.publish_stories()
        renamed = json.loads(json.dumps(self.STORIES))
        renamed["blocks"][0]["title"] = "Stories"
        self.post(f"/api/rounds?t={self.leader}", renamed)
        self.assertEqual(self.state(self.leader)["new"], ["stories"])

    def test_a_round_without_changes_has_an_empty_what_changed_list(self):
        self.publish_stories()
        self.assertEqual(self.state(self.leader)["changes"], [])

    def test_a_what_changed_list_that_is_not_plain_text_is_rejected(self):
        for changes in ["one string", [""], [7], {"a": 1}]:
            status, body = self.post(f"/api/rounds?t={self.leader}", dict(self.STORIES, changes=changes))
            self.assertEqual(status, 400)
            self.assertIn("changes", body)

    # Question cards and the leader's answers.

    @staticmethod
    def option(option_id, label, **ratings):
        return {"id": option_id, "label": label, "example": f"For example, {label.lower()}.",
                "weakness": f"The weakest point of {label.lower()}.",
                "ratings": {"user_experience": 4, "correctness": 5, "risk": 3, "cost": 2, **ratings}}

    def question(self, question_id="q-format", **fields):
        return {"id": question_id, "type": "question", "title": "Which file format does the export use?",
                "problem": "People open the export in different tools.",
                "decide": "The file format of the export.",
                "why": "A wrong format breaks every import.",
                "options": [self.option("csv", "CSV"), self.option("xlsx", "Excel workbook")],
                "recommended": "csv", "importance": "Decide carefully", **fields}

    def publish_questions(self, *questions):
        round_ = {"blocks": [{"id": "export", "type": "section", "title": "Export",
                              "blocks": list(questions) or [self.question()]}]}
        status, body = self.post(f"/api/rounds?t={self.leader}", round_)
        self.assertEqual(status, 201, body)

    def answers(self, token):
        status, body = self.get(f"/api/answers?t={token}")
        self.assertEqual(status, 200)
        return json.loads(body)["answers"]

    def test_a_question_card_is_published_with_every_field_in_its_section(self):
        self.publish_questions()
        [card] = self.state(self.leader)["blocks"][0]["blocks"]
        self.assertEqual(card, self.question())

    def test_a_question_card_that_misses_a_field_is_rejected_and_names_it(self):
        for field in ["title", "problem", "decide", "why", "options", "recommended", "importance"]:
            card = self.question()
            del card[field]
            status, body = self.post(f"/api/rounds?t={self.leader}", {"blocks": [
                {"id": "export", "type": "section", "title": "Export", "blocks": [card]}]})
            self.assertEqual(status, 400, field)
            self.assertIn(field, body)

    def test_a_question_card_with_bad_options_is_rejected(self):
        bad = {
            "one option": dict(options=[self.option("csv", "CSV")]),
            "two options with one id": dict(options=[self.option("csv", "CSV"), self.option("csv", "CSV again")]),
            "an option without an example": dict(options=[dict(self.option("csv", "CSV"), example=""),
                                                          self.option("xlsx", "Excel")]),
            "an option without its weakest point": dict(options=[
                {k: v for k, v in self.option("csv", "CSV").items() if k != "weakness"}, self.option("xlsx", "Excel")]),
            "a rating out of range": dict(options=[self.option("csv", "CSV", risk=6), self.option("xlsx", "Excel")]),
            "a rating that is not a number": dict(options=[self.option("csv", "CSV", cost="low"),
                                                           self.option("xlsx", "Excel")]),
            "a missing rating": dict(options=[dict(self.option("csv", "CSV"), ratings={"risk": 3}),
                                              self.option("xlsx", "Excel")]),
            "a recommendation that is not an option": dict(recommended="json"),
            "an unknown importance": dict(importance="Urgent"),
        }
        for name, fields in bad.items():
            status, _ = self.post(f"/api/rounds?t={self.leader}", {"blocks": [
                {"id": "export", "type": "section", "title": "Export", "blocks": [self.question(**fields)]}]})
            self.assertEqual(status, 400, name)

    def test_every_importance_level_is_accepted(self):
        for level in ["Skim", "Check", "Decide carefully", "Your call"]:
            self.publish_questions(self.question(importance=level))

    def test_a_rating_is_a_number_or_a_score_with_a_short_reason_and_both_shapes_mix(self):
        reasoned = self.option("csv", "CSV", correctness={"score": 3, "why": "dates become plain text"},
                               cost={"score": 5, "why": "a few lines of code"})
        self.publish_questions(self.question(options=[reasoned, self.option("xlsx", "Excel workbook")]))
        [card] = self.state(self.leader)["blocks"][0]["blocks"]
        self.assertEqual(card["options"][0]["ratings"],
                         {"user_experience": 4, "correctness": {"score": 3, "why": "dates become plain text"},
                          "risk": 3, "cost": {"score": 5, "why": "a few lines of code"}})
        self.assertEqual(card["options"][1]["ratings"]["correctness"], 5)

    def test_a_rating_with_a_bad_shape_is_rejected_and_the_message_names_both_shapes(self):
        for rating in [{"score": 6, "why": "too good"}, {"score": 0, "why": "too bad"}, {"score": 4},
                       {"why": "no score"}, {"score": 4, "why": ""}, {"score": 4, "why": "   "},
                       {"score": "4", "why": "text score"}, {"score": True, "why": "a boolean"},
                       {"score": 4, "why": 7}, {"score": 4, "why": "fine", "extra": 1}, "4", 4.0, None, []]:
            options = [self.option("csv", "CSV", correctness=rating), self.option("xlsx", "Excel")]
            status, body = self.post(f"/api/rounds?t={self.leader}", {"blocks": [
                {"id": "export", "type": "section", "title": "Export",
                 "blocks": [self.question(options=options)]}]})
            self.assertEqual(status, 400, rating)
            self.assertIn('"score"', body)
            self.assertIn('"why"', body)

    @staticmethod
    def without_time(answers):
        """The answers without "at", the time each was saved, which a test cannot know in advance."""
        return [{k: v for k, v in a.items() if k != "at"} for a in answers]

    def test_the_leader_picks_an_option_and_the_pick_is_stored_with_name_and_round(self):
        self.publish_questions()
        self.assertEqual(self.answers(self.leader), [])
        status, body = self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": "xlsx"})
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(body)["option"], "xlsx")
        self.assertEqual(self.without_time(self.answers(self.leader)),
                         [{"question": "q-format", "option": "xlsx", "author": "Leader", "round": 1}])

    def test_a_new_pick_replaces_the_one_before(self):
        self.publish_questions(self.question(), self.question("q-name"))
        self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": "xlsx"})
        self.post(f"/api/answers?t={self.leader}", {"question": "q-name", "option": "csv"})
        self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": "csv"})
        self.assertEqual([(a["question"], a["option"]) for a in self.answers(self.leader)],
                         [("q-format", "csv"), ("q-name", "csv")])

    def test_the_leader_adds_an_optional_note_to_a_pick_and_a_new_pick_replaces_it(self):
        self.publish_questions()
        status, body = self.post(f"/api/answers?t={self.leader}",
                                 {"question": "q-format", "option": "csv", "note": "  Ask finance first.  "})
        self.assertEqual(status, 201, body)
        self.assertEqual(self.without_time(self.answers(self.leader)),
                         [{"question": "q-format", "option": "csv", "author": "Leader", "round": 1,
                           "note": "Ask finance first."}])
        [answer] = json.loads(run("answers", "--review", self.review, env=self.env))["answers"]
        self.assertEqual(answer["note"], "Ask finance first.")   # Claude reads the note with the pick
        self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": "xlsx", "note": ""})
        self.assertEqual(self.without_time(self.answers(self.leader)),
                         [{"question": "q-format", "option": "xlsx", "author": "Leader", "round": 1}])

    def test_a_pick_says_when_the_server_saved_it_so_the_note_box_shows_the_time(self):
        self.publish_questions()
        status, body = self.post(f"/api/answers?t={self.leader}",
                                 {"question": "q-format", "option": "csv", "note": "Ask finance first."})
        self.assertEqual(status, 201, body)
        at = json.loads(body)["at"]
        self.assertRegex(at, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual([a["at"] for a in self.answers(self.leader)], [at])   # a reload reads the same time

    def test_a_note_that_is_not_short_text_is_rejected_and_the_pick_stays_as_it_was(self):
        self.publish_questions()
        self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": "csv"})
        for note in [7, ["a"], {"a": 1}, "x" * 1001]:
            status, body = self.post(f"/api/answers?t={self.leader}",
                                     {"question": "q-format", "option": "xlsx", "note": note})
            self.assertEqual(status, 400, note)
            self.assertIn("note", body)
        self.assertEqual([(a["option"], "note" in a) for a in self.answers(self.leader)], [("csv", False)])

    def test_only_the_leader_adds_a_note_to_a_pick(self):
        self.publish_questions()
        ana = self.invite("Ana")
        for token in [ana, self.claude, "not-a-token", ""]:
            status, _ = self.post(f"/api/answers?t={token}", {"question": "q-format", "option": "csv", "note": "Mine."})
            self.assertEqual(status, 403, token)
        self.assertEqual(self.answers(self.leader), [])

    def test_a_pick_must_name_a_question_of_the_round_and_one_of_its_options(self):
        self.publish_questions()
        self.post(f"/api/comments?t={self.leader}", {"block": "export", "text": "x"})
        for payload in [{"question": "q-none", "option": "csv"}, {"question": "export", "option": "csv"},
                        {"question": "q-format", "option": "json"}, {"question": "q-format"}, {}]:
            self.assertEqual(self.post(f"/api/answers?t={self.leader}", payload)[0], 400, payload)
        self.assertEqual(self.answers(self.leader), [])

    def test_only_the_leader_picks_an_option(self):
        self.publish_questions()
        for token in [self.claude, "not-a-token", ""]:
            self.assertEqual(self.post(f"/api/answers?t={token}", {"question": "q-format", "option": "csv"})[0],
                             403)
        self.assertEqual(self.answers(self.leader), [])

    def test_the_leader_and_claude_read_the_answers_and_a_wrong_or_missing_link_does_not(self):
        self.publish_questions()
        self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": "csv"})
        self.assertEqual(len(self.answers(self.leader)), 1)
        self.assertEqual(len(self.answers(self.claude)), 1)
        for token in ["not-a-token", ""]:
            self.assertEqual(self.get(f"/api/answers?t={token}")[0], 403)

    def test_claude_reads_the_answers_with_its_command(self):
        self.publish_questions()
        self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": "xlsx"})
        [answer] = json.loads(run("answers", "--review", self.review, env=self.env))["answers"]
        self.assertEqual((answer["question"], answer["option"]), ("q-format", "xlsx"))

    def test_a_pick_stays_when_the_next_round_keeps_the_question(self):
        self.publish_questions()
        self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": "xlsx"})
        self.publish_questions()
        self.assertEqual([(a["option"], a["round"]) for a in self.answers(self.leader)], [("xlsx", 1)])
        self.assertEqual(self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": "csv"})[0],
                         201)
        self.assertEqual([(a["option"], a["round"]) for a in self.answers(self.leader)], [("csv", 2)])

    def test_the_answers_hold_only_picks_for_cards_and_options_of_the_latest_round(self):
        self.publish_questions(self.question(), self.question("q-name"))
        self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": "xlsx"})
        self.post(f"/api/answers?t={self.leader}", {"question": "q-name", "option": "xlsx"})
        self.publish_questions(self.question(options=[self.option("csv", "CSV"), self.option("json", "JSON")]))
        self.assertEqual(self.answers(self.leader), [])   # q-name left; q-format lost the picked option
        self.publish_questions(self.question(), self.question("q-name"))
        self.assertEqual([a["question"] for a in self.answers(self.claude)], ["q-format", "q-name"])

    # Notes on picks: after a submit, Claude replies to each note, and the note becomes a thread.

    def submit_a_note(self, note="CSV, but only for Toronto?", option="csv"):
        """Round 1 with a question card, a pick with a note, and the submit."""
        self.publish_questions()
        self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": option, "note": note})
        status, body = self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual(status, 201, body)

    def notes(self, token=None):
        status, body = self.get(f"/api/notes?t={self.claude if token is None else token}")
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def reply_note(self, text="That is a third option.", token=None, **fields):
        return self.post(f"/api/notes/replies?t={self.claude if token is None else token}",
                         {"question": "q-format", "text": text, **fields})

    def test_claudes_notes_command_lists_the_notes_of_the_submitted_round(self):
        self.submit_a_note()
        listed = json.loads(run("notes", "--review", self.review, env=self.env))
        self.assertEqual(listed, {"round": 1, "notes": [
            {"question": "q-format", "option": "csv", "author": "Leader", "note": "CSV, but only for Toronto?",
             "thread": None}]})

    def test_there_are_no_notes_before_a_submit_and_a_pick_without_a_note_is_not_listed(self):
        self.publish_questions(self.question(), self.question("q-name"))
        self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": "csv", "note": "Why?"})
        self.assertEqual(self.notes(), {"round": None, "notes": []})
        self.post(f"/api/answers?t={self.leader}", {"question": "q-name", "option": "csv"})
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual([n["question"] for n in self.notes()["notes"]], ["q-format"])

    def test_the_notes_are_those_of_the_submitted_round_even_after_a_new_pick(self):
        self.submit_a_note()
        self.publish_questions()
        self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": "xlsx", "note": "Changed."})
        self.assertEqual([(n["option"], n["note"]) for n in self.notes()["notes"]],
                         [("csv", "CSV, but only for Toronto?")])
        self.post(f"/api/submit?t={self.leader}", {"round": 2})
        self.assertEqual(self.notes()["round"], 2)
        self.assertEqual([(n["option"], n["note"]) for n in self.notes()["notes"]], [("xlsx", "Changed.")])

    def test_a_note_carried_from_an_earlier_round_is_not_listed_again(self):
        self.submit_a_note()
        self.publish_questions()
        self.post(f"/api/submit?t={self.leader}", {"round": 2})
        self.assertEqual(self.notes(), {"round": 2, "notes": []})

    def test_claudes_reply_to_a_note_makes_the_note_and_the_reply_a_thread_on_the_question_card(self):
        self.submit_a_note()
        out = run("reply-note", "--review", self.review, "--question", "q-format",
                  "--text", "That is a third option. I add it in round 2.", env=self.env)
        thread = json.loads(out)
        for token in [self.leader, self.claude]:
            [c] = self.comments(token)
            self.assertEqual(c["id"], thread["id"])
            self.assertEqual((c["block"], c["author"], c["role"], c["by"], c["round"], c["text"]),
                             ("q-format", "Leader", "leader", "leader", 1, "CSV, but only for Toronto?"))
            self.assertEqual(c["note"], {"option": "csv", "round": 1})
            self.assertEqual([(r["author"], r["role"], r["text"]) for r in c["replies"]],
                             [("Claude", "claude", "That is a third option. I add it in round 2.")])
            self.assertEqual(c["state"], "answered")
        self.assertEqual(self.notes()["notes"][0]["thread"], thread["id"])

    def test_a_reply_to_a_note_wakes_nobody(self):
        self.submit_a_note()
        before = self.events(self.claude)
        self.assertEqual(self.reply_note()[0], 201)
        self.assertEqual(self.events(self.claude), before)

    def test_the_leader_replies_back_in_the_next_round_and_the_thread_waits_for_claude_again(self):
        self.submit_a_note()
        cid = json.loads(self.reply_note()[1])["id"]
        self.assertEqual(self.post(f"/api/comments/{cid}/replies?t={self.leader}", {"text": "Yes."})[0], 403)
        self.publish_questions()
        self.assertEqual(self.post(f"/api/comments/{cid}/replies?t={self.leader}", {"text": "Yes, add it."})[0], 201)
        [c] = self.comments(self.leader)
        self.assertEqual(c["state"], "waiting")
        self.assertEqual(self.post(f"/api/comments/{cid}/replies?t={self.claude}", {"text": "Done."})[0], 201)

    def test_a_note_thread_stays_out_of_the_next_rounds_left_out_check(self):
        self.submit_a_note()
        self.reply_note()
        self.publish_questions()
        status, body = self.draft("Nothing new.")
        self.assertEqual(status, 200, body)
        self.assertEqual(self.final()["left_out"], [])

    def test_only_claude_replies_to_a_note(self):
        self.submit_a_note()
        ana = self.invite("Ana")
        for token in [self.leader, ana]:
            status, body = self.reply_note(token=token)
            self.assertEqual(status, 403, token)
            self.assertIn("Only Claude", body)
        for token in ["not-a-token", ""]:
            self.assertEqual(self.reply_note(token=token)[0], 403)
        self.assertEqual(self.comments(self.leader), [])
        self.assertIn("reply_note", self.state(self.claude)["can"])
        self.assertNotIn("reply_note", self.state(self.leader)["can"])

    def test_claude_replies_to_a_note_once_and_then_in_its_thread(self):
        self.submit_a_note()
        cid = json.loads(self.reply_note()[1])["id"]
        status, body = self.reply_note("Again.")
        self.assertEqual(status, 409)
        self.assertIn(cid, body)
        self.assertEqual(len(self.comments(self.leader)), 1)

    def test_a_reply_to_a_note_that_is_not_there_is_refused_and_changes_nothing(self):
        self.publish_questions(self.question(), self.question("q-name"))
        self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": "csv", "note": "Why?"})
        status, body = self.reply_note()
        self.assertEqual(status, 409)   # no submitted round yet
        self.assertIn("submit", body)
        self.post(f"/api/answers?t={self.leader}", {"question": "q-name", "option": "csv"})
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        for question in ["q-name", "q-none", None]:
            self.assertEqual(self.reply_note(question=question)[0], 404, question)
        for text in ["", "   ", None, 7]:
            self.assertEqual(self.reply_note(text=text)[0], 400, text)
        self.assertEqual(self.comments(self.leader), [])

    def test_a_finished_review_takes_no_reply_to_a_note(self):
        self.submit_a_note()
        self.gh_creates_issue()
        self.assertEqual(self.finish().returncode, 0)
        status, body = self.reply_note()
        self.assertEqual(status, 409)
        self.assertIn("finished", body)

    def test_a_comment_can_quote_the_problem_of_a_question_card(self):
        self.publish_questions()
        status, _ = self.post(f"/api/comments?t={self.leader}",
                              {"block": "q-format", "quote": "different tools", "text": "Which tools?"})
        self.assertEqual(status, 201)

    def test_a_comment_can_quote_the_text_of_one_option(self):
        self.publish_questions()
        status, _ = self.post(f"/api/comments?t={self.leader}",
                              {"block": "q-format", "quote": "weakest point of excel", "text": "Why?"})
        self.assertEqual(status, 201)

    # Context-first cards: the context, the question as the title, and what the pick changes.

    def context_question(self, question_id="q-format", **fields):
        card = {k: v for k, v in self.question(question_id).items() if k not in ("problem", "decide", "why")}
        return dict(card, context="The export shows on the orders page. Today people copy rows by hand. "
                                  "For example, Ana pastes 200 rows into Excel every Monday.",
                    changes="The file that every store opens, and the tools that can read it.", **fields)

    def test_a_context_first_card_is_published_with_its_context_and_what_the_pick_changes(self):
        self.publish_questions(self.context_question())
        [card] = self.state(self.leader)["blocks"][0]["blocks"]
        self.assertEqual(card, self.context_question())

    def test_a_context_first_card_that_misses_a_field_is_rejected_and_names_it(self):
        for field in ["title", "context", "changes"]:
            card = self.context_question()
            del card[field]
            status, body = self.post(f"/api/rounds?t={self.leader}", {"blocks": [
                {"id": "export", "type": "section", "title": "Export", "blocks": [card]}]})
            self.assertEqual(status, 400, field)
            self.assertIn(field, body)

    def test_a_card_with_neither_shape_is_rejected_and_names_the_new_fields(self):
        card = {k: v for k, v in self.context_question().items() if k not in ("context", "changes")}
        status, body = self.post(f"/api/rounds?t={self.leader}", {"blocks": [
            {"id": "export", "type": "section", "title": "Export", "blocks": [card]}]})
        self.assertEqual(status, 400)
        self.assertIn("context", body)

    def test_a_card_that_mixes_the_old_and_the_new_fields_is_rejected(self):
        mixed = {"context and problem": self.context_question(problem="People use different tools."),
                 "changes and why": self.context_question(why="Every import depends on it."),
                 "old card with context": self.question(context="The export shows on the orders page."),
                 "old card with changes": self.question(changes="The file that every store opens.")}
        for name, card in mixed.items():
            status, body = self.post(f"/api/rounds?t={self.leader}", {"blocks": [
                {"id": "export", "type": "section", "title": "Export", "blocks": [card]}]})
            self.assertEqual(status, 400, name)
            self.assertIn("mixes", body, name)
        self.assertEqual(self.state(self.leader)["blocks"], [])

    def test_a_round_can_hold_an_old_card_and_a_context_first_card(self):
        self.publish_questions(self.question(), self.context_question("q-name"))
        cards = self.state(self.leader)["blocks"][0]["blocks"]
        self.assertEqual(cards, [self.question(), self.context_question("q-name")])

    def test_a_comment_can_quote_the_context_and_what_the_pick_changes(self):
        self.publish_questions(self.context_question())
        for quote in ["Ana pastes 200 rows", "tools that can read it"]:
            status, _ = self.post(f"/api/comments?t={self.leader}",
                                  {"block": "q-format", "quote": quote, "text": "Why?"})
            self.assertEqual(status, 201, quote)

    # Invited people: a secret link per person, made and revoked by Claude's commands for the leader.

    def invite(self, name):
        """Claude's invite command; return the token of the new link."""
        invited = json.loads(run("invite", "--review", self.review, "--name", name, env=self.env))
        self.assertTrue(invited["link"].startswith(f"{self.base}/?t="), invited)
        return invited["link"].split("?t=", 1)[1]

    def invites(self):
        status, body = self.get(f"/api/invites?t={self.leader}")
        self.assertEqual(status, 200)
        return json.loads(body)["invites"]

    def test_the_invite_command_makes_a_link_that_reads_the_page_under_the_persons_name(self):
        ana = self.invite("Ana")
        self.assertEqual(self.get(f"/?t={ana}")[0], 200)
        self.assertEqual(self.state(ana)["me"], {"name": "Ana", "role": "invited"})

    def test_an_invite_needs_a_name_that_is_not_empty_and_not_too_long(self):
        for name in ["", "   ", None, 7, "A" * 61, "Ana\nBen"]:
            status, _ = self.post(f"/api/invites?t={self.leader}", {"name": name})
            self.assertEqual(status, 400, name)
        self.assertEqual(self.post(f"/api/invites?t={self.leader}", {"name": "  Ana Lima  "})[0], 201)
        self.assertEqual([g["name"] for g in self.invites()], ["Ana Lima"])

    def test_an_invite_cannot_take_the_name_of_a_person_who_has_a_link(self):
        self.invite("Ana")
        for name in ["Ana", "ana", "Leader", "CLAUDE"]:
            status, body = self.post(f"/api/invites?t={self.leader}", {"name": name})
            self.assertEqual(status, 409, name)
            self.assertIn("already", body)

    def test_the_invites_command_lists_each_invited_person_with_link_and_state(self):
        ana = self.invite("Ana")
        self.invite("Ben")
        listed = json.loads(run("invites", "--review", self.review, env=self.env))["invites"]
        self.assertEqual([(g["id"], g["name"], g["revoked"]) for g in listed],
                         [("i1", "Ana", False), ("i2", "Ben", False)])
        self.assertEqual(listed[0]["link"], f"{self.base}/?t={ana}")
        self.assertNotIn("token", listed[0])

    def test_the_revoke_command_stops_a_link_at_once_and_keeps_the_persons_comments(self):
        self.publish_stories()
        ana = self.invite("Ana")
        self.assertEqual(self.post(f"/api/comments?t={ana}", {"block": "us-1", "text": "Kept after revoke"})[0], 201)
        revoked = json.loads(run("revoke", "--review", self.review, "--id", "i1", env=self.env))
        self.assertEqual((revoked["name"], revoked["revoked"]), ("Ana", True))
        self.assertIn("revoked_at", revoked)
        self.assertEqual(self.get(f"/?t={ana}")[0], 403)
        self.assertEqual(self.get(f"/api/state?t={ana}")[0], 403)
        self.assertEqual([(c["author"], c["text"]) for c in self.comments(self.leader)],
                         [("Ana", "Kept after revoke")])
        self.assertEqual([g["revoked"] for g in self.invites()], [True])

    def test_revoking_an_unknown_invite_is_not_found_and_revoking_twice_changes_nothing(self):
        self.assertEqual(self.post(f"/api/invites/i9/revoke?t={self.leader}", {})[0], 404)
        self.invite("Ana")
        _, first = self.post(f"/api/invites/i1/revoke?t={self.leader}", {})
        status, second = self.post(f"/api/invites/i1/revoke?t={self.leader}", {})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(first)["revoked_at"], json.loads(second)["revoked_at"])

    def test_after_a_revoke_the_name_can_be_invited_again_with_a_new_link(self):
        old = self.invite("Ana")
        self.post(f"/api/invites/i1/revoke?t={self.leader}", {})
        new = self.invite("Ana")
        self.assertNotEqual(old, new)
        self.assertEqual(self.get(f"/?t={old}")[0], 403)
        self.assertEqual(self.state(new)["me"]["name"], "Ana")

    def test_comments_from_an_old_and_a_new_link_with_the_same_name_stay_apart(self):
        self.publish_stories()
        old = self.invite("Ana")
        _, body = self.post(f"/api/comments?t={old}", {"block": "us-1", "text": "From the old link."})
        self.post(f"/api/invites/i1/revoke?t={self.leader}", {})
        new = self.invite("Ana")
        self.post(f"/api/comments?t={new}", {"block": "us-1", "text": "From the new link."})
        self.post(f"/api/comments/{json.loads(body)['id']}/replies?t={new}", {"text": "A reply."})
        first, second = self.comments(self.leader)
        self.assertEqual((first["by"], second["by"], first["replies"][0]["by"]), ("i1", "i2", "i2"))
        self.post(f"/api/comments/{first['id']}/replies?t={self.leader}", {"text": "Seen."})
        self.assertEqual(self.comments(self.leader)[0]["replies"][1]["by"], "leader")

    def test_an_invited_person_comments_and_replies_under_their_own_name(self):
        self.publish_stories()
        ana = self.invite("Ana")
        status, body = self.post(f"/api/comments?t={ana}",
                                 {"block": "us-1", "text": "Phones too?", "author": "Leader", "role": "leader"})
        self.assertEqual(status, 201)
        cid = json.loads(body)["id"]
        self.post(f"/api/comments/{cid}/replies?t={self.claude}", {"text": "Yes."})
        self.assertEqual(self.post(f"/api/comments/{cid}/replies?t={ana}", {"text": "Thanks.", "author": "Ben"})[0], 201)
        [comment] = self.comments(ana)
        self.assertEqual((comment["author"], comment["role"], comment["text"]), ("Ana", "invited", "Phones too?"))
        self.assertEqual([(r["author"], r["text"]) for r in comment["replies"]], [("Claude", "Yes."), ("Ana", "Thanks.")])

    def test_the_page_data_says_what_the_reader_may_do(self):
        ana = self.invite("Ana")
        self.assertEqual(sorted(self.state(ana)["can"]), ["comment", "done", "presence", "read", "reply", "vote"])
        self.assertEqual(sorted(self.state(self.claude)["can"]),
                         ["add_todo", "attach_diagram", "chat", "clarify", "clear_todo", "close_review", "close_stage",
                          "draft_final", "estimate_tickets", "finish", "link_tickets", "propose", "publish_mockup", "read",
                          "read_activity", "read_events", "read_final", "read_signoffs", "read_todos", "reopen", "reply", "reply_note",
                          "set_status", "set_workflow"])
        self.assertIn("submit", self.state(self.leader)["can"])
        self.assertIn("pick", self.state(self.leader)["can"])

    def test_pages_do_not_send_the_secret_link_to_other_sites(self):
        with urllib.request.urlopen(f"{self.base}/?t={self.leader}", timeout=10) as r:
            self.assertEqual(r.headers.get("Referrer-Policy"), "no-referrer")

    # The state of a round: comments open or closed, blind or not, and submitted.

    def set_round(self, token, **fields):
        round_ = fields.pop("round", None) or self.state(self.leader)["round"]
        return self.post(f"/api/round?t={token}", {"round": round_, **fields})

    def try_to_write(self, token, cid):
        """A comment, a reply and a pick from this link; return the three statuses."""
        return (self.post(f"/api/comments?t={token}", {"block": "us-1", "text": "Late."})[0],
                self.post(f"/api/comments/{cid}/replies?t={token}", {"text": "Late."})[0],
                self.post(f"/api/answers?t={token}", {"question": "q-format", "option": "csv"})[0])

    def publish_round_with_a_comment(self):
        self.publish_questions(self.question(), {"id": "us-1", "type": "item", "text": "A story."})
        _, body = self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "First."})
        return json.loads(body)["id"]

    def test_every_reader_sees_that_a_new_round_is_open_and_not_blind(self):
        self.publish_stories()
        ana = self.invite("Ana")
        for token in [self.leader, self.claude, ana]:
            state = self.state(token)
            self.assertEqual((state["comments"], state["blind"], state["submitted"]), ("open", False, False))

    def test_the_leader_closes_comments_and_an_invited_person_can_read_but_not_write(self):
        cid = self.publish_round_with_a_comment()
        ana = self.invite("Ana")
        status, body = self.set_round(self.leader, comments="closed")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["comments"], "closed")
        self.assertEqual(self.state(ana)["comments"], "closed")
        self.assertEqual(self.try_to_write(ana, cid)[:2], (403, 403))
        status, body = self.post(f"/api/comments?t={ana}", {"block": "us-1", "text": "Late."})
        self.assertIn("closed", body)
        self.assertEqual(len(self.comments(ana)), 1)   # reading still works
        self.assertEqual(sorted(self.state(ana)["can"]), ["presence", "read"])

    def test_while_comments_are_closed_only_the_leader_writes(self):
        cid = self.publish_round_with_a_comment()
        self.set_round(self.leader, comments="closed")
        self.assertEqual(self.try_to_write(self.leader, cid), (201, 201, 201))
        self.assertEqual(self.post(f"/api/comments/{cid}/replies?t={self.claude}", {"text": "Late."})[0], 403)
        self.assertNotIn("reply", self.state(self.claude)["can"])

    def test_the_leader_reopens_comments_and_invited_people_write_again(self):
        cid = self.publish_round_with_a_comment()
        ana = self.invite("Ana")
        self.set_round(self.leader, comments="closed")
        self.assertEqual(self.set_round(self.leader, comments="open")[0], 200)
        self.assertEqual(self.try_to_write(ana, cid)[:2], (201, 201))
        self.assertEqual(self.post(f"/api/comments/{cid}/replies?t={self.claude}", {"text": "Yes."})[0], 201)

    def test_a_submitted_round_takes_no_comment_reply_or_pick_from_anyone(self):
        cid = self.publish_round_with_a_comment()
        ana = self.invite("Ana")
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual(self.try_to_write(self.leader, cid), (403, 403, 403))
        self.assertEqual(self.try_to_write(ana, cid)[:2], (403, 403))
        status, body = self.post(f"/api/comments/{cid}/replies?t={self.claude}", {"text": "Late."})
        self.assertEqual(status, 403)
        self.assertIn("submitted", body)
        self.assertEqual(self.answers(self.leader), [])
        self.assertEqual([c["replies"] for c in self.comments(self.leader)], [[]])
        for token in [self.leader, self.claude, ana]:
            self.assertFalse({"comment", "reply", "pick"} & set(self.state(token)["can"]))

    def test_the_next_round_opens_comments_again_and_is_not_blind(self):
        self.publish_round_with_a_comment()
        ana = self.invite("Ana")
        self.set_round(self.leader, comments="closed", blind=True)
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        cid = self.publish_round_with_a_comment()
        self.assertEqual((self.state(ana)["comments"], self.state(ana)["blind"]), ("open", False))
        self.assertEqual(self.try_to_write(ana, cid)[:2], (201, 201))
        self.assertEqual(self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": "csv"})[0], 201)

    def test_the_round_state_names_the_round_the_leader_read(self):
        self.publish_stories()
        self.publish_stories()
        status, body = self.set_round(self.leader, round=1, comments="closed")
        self.assertEqual(status, 409)
        self.assertIn("round 2", body)
        self.assertEqual(self.state(self.leader)["comments"], "open")

    def test_a_bad_round_state_gets_a_clear_error_and_changes_nothing(self):
        self.publish_stories()
        for fields in [{"comments": "shut"}, {"blind": "yes"}, {"blind": 1}, {}]:
            self.assertEqual(self.set_round(self.leader, **fields)[0], 400, fields)
        self.assertEqual(self.post(f"/api/round?t={self.leader}", {"comments": "closed"})[0], 400)
        state = self.state(self.leader)
        self.assertEqual((state["comments"], state["blind"]), ("open", False))

    def test_the_round_state_cannot_change_before_the_first_round_or_after_a_submit(self):
        self.assertEqual(self.post(f"/api/round?t={self.leader}", {"round": 0, "comments": "closed"})[0], 409)
        self.publish_stories()
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        status, body = self.set_round(self.leader, blind=True)
        self.assertEqual(status, 409)
        self.assertIn("submitted", body)

    def test_in_a_blind_round_an_invited_person_receives_only_their_own_conversations(self):
        self.publish_stories()
        ana, ben = self.invite("Ana"), self.invite("Ben")
        _, leader_body = self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Leader's view."})
        self.assertEqual(self.set_round(self.leader, blind=True)[0], 200)
        self.assertTrue(self.state(ana)["blind"])
        _, ana_body = self.post(f"/api/comments?t={ana}", {"block": "us-1", "text": "Ana's view."})
        self.post(f"/api/comments?t={ben}", {"block": "us-1", "text": "Ben's view."})
        ana_cid = json.loads(ana_body)["id"]
        self.post(f"/api/comments/{ana_cid}/replies?t={self.claude}", {"text": "Claude answers Ana."})
        self.post(f"/api/comments/{ana_cid}/replies?t={self.leader}", {"text": "The leader answers Ana."})
        self.assertEqual(self.post(f"/api/comments/{ana_cid}/replies?t={ben}", {"text": "Ben on Ana."})[0], 404)
        [seen] = self.comments(ana)
        self.assertEqual(seen["text"], "Ana's view.")
        self.assertEqual([r["text"] for r in seen["replies"]], ["Claude answers Ana.", "The leader answers Ana."])
        self.assertEqual([c["text"] for c in self.comments(ben)], ["Ben's view."])
        self.assertEqual(self.post(f"/api/comments/{json.loads(leader_body)['id']}/replies?t={ana}",
                                   {"text": "x"})[0], 404)
        for token in [self.leader, self.claude]:   # the leader and Claude read every comment
            self.assertEqual(len(self.comments(token)), 3)

    def test_in_a_blind_round_a_reply_from_another_invited_person_stays_hidden(self):
        self.publish_stories()
        ana, ben = self.invite("Ana"), self.invite("Ben")
        _, body = self.post(f"/api/comments?t={ana}", {"block": "us-1", "text": "Ana's view."})
        cid = json.loads(body)["id"]
        self.post(f"/api/comments/{cid}/replies?t={ben}", {"text": "Ben replied before the round went blind."})
        self.set_round(self.leader, blind=True)
        self.assertEqual(self.comments(ana)[0]["replies"], [])
        self.assertEqual(self.comments(ben), [])
        self.set_round(self.leader, blind=False)   # the leader can lift it
        self.assertEqual(len(self.comments(ben)), 1)
        self.assertEqual(len(self.comments(ana)[0]["replies"]), 1)

    def test_a_blind_round_keeps_its_comments_hidden_and_an_earlier_open_round_stays_visible(self):
        self.publish_stories()
        ana, ben = self.invite("Ana"), self.invite("Ben")
        _, body = self.post(f"/api/comments?t={ben}", {"block": "us-1", "text": "Ben in the open round 1."})
        cid = json.loads(body)["id"]
        self.publish_stories()
        self.set_round(self.leader, blind=True)
        self.post(f"/api/comments?t={ben}", {"block": "us-1", "text": "Ben in the blind round 2."})
        self.post(f"/api/comments/{cid}/replies?t={ben}", {"text": "Ben adds in the blind round 2."})
        self.assertEqual([(c["text"], len(c["replies"])) for c in self.comments(ana)],
                         [("Ben in the open round 1.", 0)])
        self.post(f"/api/submit?t={self.leader}", {"round": 2})
        self.publish_stories()   # round 3 is open, and round 2 stays blind
        self.assertEqual([(c["text"], len(c["replies"])) for c in self.comments(ana)],
                         [("Ben in the open round 1.", 0)])
        self.assertEqual(len(self.comments(self.leader)), 2)

    def test_claudes_round_command_closes_reopens_and_blinds_the_latest_round(self):
        self.publish_stories()
        shown = json.loads(run("round", "--review", self.review, "--comments", "closed", "--blind", "on", env=self.env))
        self.assertEqual((shown["round"], shown["comments"], shown["blind"]), (1, "closed", True))
        run("round", "--review", self.review, "--comments", "open", env=self.env)
        state = self.state(self.leader)
        self.assertEqual((state["comments"], state["blind"]), ("open", True))
        run("round", "--review", self.review, "--blind", "off", env=self.env)
        self.assertFalse(self.state(self.leader)["blind"])

    # The leader's choice for the next round: keep comments closed, keep the round blind.

    def set_next(self, token, **fields):
        round_ = fields.pop("round", None) or self.state(self.leader)["round"]
        return self.post(f"/api/round/next?t={token}", {"round": round_, **fields})

    def test_a_new_round_has_no_choice_for_the_next_round_and_the_leader_sees_that(self):
        self.publish_stories()
        self.assertEqual(self.state(self.leader)["next_round"], {"comments": "open", "blind": False})

    def test_the_leader_keeps_comments_closed_and_the_round_blind_into_the_next_round(self):
        self.publish_round_with_a_comment()
        ana = self.invite("Ana")
        self.set_round(self.leader, comments="closed", blind=True)
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        status, body = self.set_next(self.leader, comments="closed", blind=True)   # after the submit: allowed
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["next_round"], {"comments": "closed", "blind": True})
        status, body = self.post(f"/api/rounds?t={self.leader}", {"blocks": self.state(self.leader)["blocks"]})
        self.assertEqual(json.loads(body), {"round": 2, "comments": "closed", "blind": True})
        for token in [self.leader, self.claude, ana]:
            state = self.state(token)
            self.assertEqual((state["round"], state["comments"], state["blind"]), (2, "closed", True))
        cid = self.comments(self.leader)[0]["id"]
        self.assertEqual(self.try_to_write(ana, cid)[:2], (403, 403))
        self.assertEqual(self.try_to_write(self.leader, cid), (201, 201, 201))
        self.assertEqual(self.state(self.leader)["next_round"], {"comments": "open", "blind": False})

    def test_the_choice_holds_for_one_round_and_the_round_after_it_opens_again(self):
        self.publish_stories()
        self.set_next(self.leader, comments="closed")
        self.publish_stories()
        self.assertEqual((self.state(self.leader)["comments"], self.state(self.leader)["blind"]), ("closed", False))
        self.publish_stories()
        self.assertEqual((self.state(self.leader)["comments"], self.state(self.leader)["blind"]), ("open", False))

    def test_the_leader_can_change_the_choice_until_claude_publishes(self):
        self.publish_stories()
        self.set_next(self.leader, comments="closed", blind=True)
        self.assertEqual(json.loads(self.set_next(self.leader, blind=False)[1])["next_round"],
                         {"comments": "closed", "blind": False})
        self.set_next(self.leader, comments="open")
        status, body = self.post(f"/api/rounds?t={self.leader}", self.STORIES)
        self.assertEqual(json.loads(body), {"round": 2, "comments": "open", "blind": False})

    def test_only_the_leader_sees_and_sets_the_choice_and_everyone_sees_the_round_state(self):
        self.publish_stories()
        ana = self.invite("Ana")
        self.set_next(self.leader, comments="closed")
        for token in [self.claude, ana]:
            self.assertNotIn("next_round", self.state(token))
            self.assertNotIn("keep_state", self.state(token)["can"])
        self.assertIn("keep_state", self.state(self.leader)["can"])
        for token in [self.claude, ana]:
            status, body = self.set_next(token, comments="open")
            self.assertEqual(status, 403)
            self.assertIn("Only the leader", body)
        self.assertEqual(self.state(self.leader)["next_round"], {"comments": "closed", "blind": False})

    def test_a_bad_choice_for_the_next_round_gets_a_clear_error_and_changes_nothing(self):
        self.publish_stories()
        for fields in [{"comments": "shut"}, {"blind": "yes"}, {"blind": 1}, {}]:
            self.assertEqual(self.set_next(self.leader, **fields)[0], 400, fields)
        self.assertEqual(self.post(f"/api/round/next?t={self.leader}", {"comments": "closed"})[0], 400)
        self.publish_stories()
        status, body = self.set_next(self.leader, round=1, comments="closed")
        self.assertEqual(status, 409)
        self.assertIn("round 2", body)
        self.assertEqual(self.state(self.leader)["next_round"], {"comments": "open", "blind": False})

    def test_there_is_no_choice_before_the_first_round_or_after_the_review_is_finished(self):
        self.assertEqual(self.post(f"/api/round/next?t={self.leader}", {"round": 0, "comments": "closed"})[0], 409)
        self.publish_stories()
        self.gh_creates_issue()
        self.assertEqual(self.finish().returncode, 0)
        status, body = self.set_next(self.leader, comments="closed")
        self.assertEqual(status, 409)
        self.assertIn("finished", body)

    def test_claudes_round_command_sets_the_choice_and_publish_says_the_new_round_state(self):
        self.publish_stories()
        shown = json.loads(run("round", "--review", self.review, "--next-comments", "closed",
                               "--next-blind", "on", env=self.env))
        self.assertEqual((shown["round"], shown["next_round"]), (1, {"comments": "closed", "blind": True}))
        round_file = os.path.join(self.home, "round.json")
        with open(round_file, "w") as f:
            json.dump(self.STORIES, f)
        published = json.loads(run("publish", "--review", self.review, "--file", round_file, env=self.env))
        self.assertEqual(published, {"round": 2, "comments": "closed", "blind": True})

    # Votes from invited people, "I'm done reviewing", and the activity panel.

    def votes(self, token):
        status, body = self.get(f"/api/votes?t={token}")
        self.assertEqual(status, 200)
        return json.loads(body)["votes"]

    def vote(self, token, option, question="q-format"):
        return self.post(f"/api/votes?t={token}", {"question": question, "option": option})

    def mark_done(self, token, done=True, round_=None):
        return self.post(f"/api/done?t={token}", {"round": round_ or self.state(self.leader)["round"], "done": done})

    def activity(self, token=None):
        status, body = self.get(f"/api/activity?t={token or self.leader}")
        self.assertEqual(status, 200)
        return json.loads(body)

    def test_an_invited_person_votes_and_the_vote_is_stored_with_name_and_round(self):
        self.publish_questions()
        ana = self.invite("Ana")
        status, body = self.vote(ana, "xlsx")
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(body)["option"], "xlsx")
        [vote] = self.votes(self.leader)
        self.assertEqual((vote["question"], vote["option"], vote["author"], vote["by"], vote["round"]),
                         ("q-format", "xlsx", "Ana", "i1", 1))
        self.assertIn("at", vote)

    def test_a_vote_is_one_per_person_and_question_and_a_new_vote_replaces_it(self):
        self.publish_questions(self.question(), self.question("q-name"))
        ana, ben = self.invite("Ana"), self.invite("Ben")
        self.vote(ana, "xlsx")
        self.vote(ben, "csv")
        self.vote(ana, "csv", question="q-name")
        self.vote(ana, "csv")
        self.assertEqual(sorted((v["author"], v["question"], v["option"]) for v in self.votes(self.leader)),
                         [("Ana", "q-format", "csv"), ("Ana", "q-name", "csv"), ("Ben", "q-format", "csv")])

    def test_votes_are_advice_and_the_leaders_pick_still_decides(self):
        self.publish_questions()
        ana, ben = self.invite("Ana"), self.invite("Ben")
        self.vote(ana, "xlsx")
        self.vote(ben, "xlsx")
        self.assertEqual(self.answers(self.leader), [])   # votes do not answer a question
        self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": "csv"})
        self.assertEqual([a["option"] for a in self.answers(self.leader)], ["csv"])

    def test_a_vote_must_name_a_question_of_the_round_and_one_of_its_options(self):
        self.publish_questions(self.question(), {"id": "us-1", "type": "item", "text": "A story."})
        ana = self.invite("Ana")
        for payload in [{"question": "q-none", "option": "csv"}, {"question": "us-1", "option": "csv"},
                        {"question": "q-format", "option": "json"}, {"question": "q-format"}, {}]:
            self.assertEqual(self.post(f"/api/votes?t={ana}", payload)[0], 400, payload)
        self.assertEqual(self.votes(self.leader), [])

    def test_only_invited_people_vote(self):
        self.publish_questions()
        for token in [self.leader, self.claude, "not-a-token", ""]:
            self.assertEqual(self.vote(token, "csv")[0], 403)
        self.assertEqual(self.votes(self.leader), [])

    def test_votes_follow_the_round_state_like_comments(self):
        self.publish_questions()
        ana = self.invite("Ana")
        self.set_round(self.leader, comments="closed")
        status, body = self.vote(ana, "csv")
        self.assertEqual(status, 403)
        self.assertIn("closed", body)
        self.set_round(self.leader, comments="open")
        self.assertEqual(self.vote(ana, "csv")[0], 201)
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        status, body = self.vote(ana, "xlsx")
        self.assertEqual(status, 403)
        self.assertIn("submitted", body)
        self.assertEqual([v["option"] for v in self.votes(self.leader)], ["csv"])

    def test_in_a_blind_round_an_invited_person_sees_only_their_own_votes(self):
        self.publish_questions()
        ana, ben = self.invite("Ana"), self.invite("Ben")
        self.set_round(self.leader, blind=True)
        self.vote(ana, "csv")
        self.vote(ben, "xlsx")
        self.assertEqual([v["author"] for v in self.votes(ana)], ["Ana"])
        self.assertEqual([v["author"] for v in self.votes(ben)], ["Ben"])
        for token in [self.leader, self.claude]:
            self.assertEqual(len(self.votes(token)), 2)
        self.set_round(self.leader, blind=False)
        self.assertEqual(len(self.votes(ana)), 2)

    def test_a_vote_from_an_earlier_open_round_stays_visible_in_a_blind_round(self):
        self.publish_questions()
        ana, ben = self.invite("Ana"), self.invite("Ben")
        self.vote(ben, "xlsx")
        self.publish_questions()
        self.set_round(self.leader, blind=True)
        self.assertEqual([(v["author"], v["round"]) for v in self.votes(ana)], [("Ben", 1)])
        self.vote(ben, "csv")   # Ben changes his vote in the blind round
        self.assertEqual(self.votes(ana), [])

    def test_the_votes_hold_only_options_of_the_latest_round(self):
        self.publish_questions()
        ana = self.invite("Ana")
        self.vote(ana, "xlsx")
        self.publish_questions(self.question(options=[self.option("csv", "CSV"), self.option("json", "JSON")]))
        self.assertEqual(self.votes(self.leader), [])

    def test_claude_reads_the_votes_with_its_command(self):
        self.publish_questions()
        self.vote(self.invite("Ana"), "xlsx")
        [vote] = json.loads(run("votes", "--review", self.review, env=self.env))["votes"]
        self.assertEqual((vote["author"], vote["option"]), ("Ana", "xlsx"))

    def test_an_invited_person_marks_done_for_the_round_and_can_undo_it(self):
        self.publish_stories()
        ana = self.invite("Ana")
        self.assertFalse(self.state(ana)["done"])
        status, body = self.mark_done(ana)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"round": 1, "done": True})
        self.assertTrue(self.state(ana)["done"])
        self.assertEqual(self.state(ana)["by"], "i1")   # the page tells its own votes apart by this id
        self.assertEqual(self.mark_done(ana)[0], 200)   # twice changes nothing
        self.assertEqual(self.mark_done(ana, done=False)[0], 200)
        self.assertFalse(self.state(ana)["done"])

    def test_done_is_per_round_and_the_next_round_starts_not_done(self):
        self.publish_stories()
        ana = self.invite("Ana")
        self.mark_done(ana)
        self.publish_stories()
        self.assertFalse(self.state(ana)["done"])
        [ana_row] = [p for p in self.activity()["people"] if p["name"] == "Ana"]
        self.assertFalse(ana_row["done"])

    def test_the_leader_sees_who_is_done_reviewing(self):
        self.publish_stories()
        ana, ben = self.invite("Ana"), self.invite("Ben")
        self.mark_done(ana)
        people = {p["name"]: p for p in self.activity()["people"]}
        self.assertTrue(people["Ana"]["done"])
        self.assertFalse(people["Ben"]["done"])
        self.assertEqual(people["Leader"]["role"], "leader")
        self.assertNotIn("Claude", people)

    def test_a_done_mark_names_the_round_the_person_read(self):
        self.publish_stories()
        ana = self.invite("Ana")
        self.publish_stories()
        status, body = self.mark_done(ana, round_=1)
        self.assertEqual(status, 409)
        self.assertIn("round 2", body)
        for payload in [{"done": True}, {"round": "2", "done": True}, {"round": 2}, {"round": 2, "done": "yes"}]:
            self.assertEqual(self.post(f"/api/done?t={ana}", payload)[0], 400, payload)
        self.assertFalse(self.state(ana)["done"])

    def test_only_invited_people_mark_done_and_only_while_the_round_is_open(self):
        self.publish_stories()
        ana = self.invite("Ana")
        for token in [self.leader, self.claude, "not-a-token", ""]:
            self.assertEqual(self.mark_done(token)[0], 403)
        self.set_round(self.leader, comments="closed")
        self.assertEqual(self.mark_done(ana)[0], 403)
        self.set_round(self.leader, comments="open")
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual(self.mark_done(ana)[0], 403)
        self.assertFalse(self.state(ana)["done"])

    def test_the_activity_lists_comments_replies_and_votes_newest_first_with_name_and_time(self):
        self.publish_questions(self.question(), {"id": "us-1", "type": "item", "text": "A story."})
        ana = self.invite("Ana")
        _, body = self.post(f"/api/comments?t={ana}", {"block": "us-1", "text": "Phones too?"})
        self.post(f"/api/comments/{json.loads(body)['id']}/replies?t={self.claude}", {"text": "Yes."})
        self.vote(ana, "xlsx")
        self.vote(ana, "csv")
        entries = self.activity()["activity"]
        self.assertEqual([(e["type"], e["author"], e["block"]) for e in entries],
                         [("vote", "Ana", "q-format"), ("vote", "Ana", "q-format"),
                          ("reply", "Claude", "us-1"), ("comment", "Ana", "us-1")])
        self.assertEqual([e.get("option") for e in entries[:2]], ["csv", "xlsx"])
        self.assertEqual(entries[3]["text"], "Phones too?")
        for entry in entries:
            self.assertEqual(entry["round"], 1)
            self.assertRegex(entry["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_presence_shows_who_has_the_page_open_now(self):
        self.publish_stories()
        ana = self.invite("Ana")
        self.invite("Ben")
        self.assertEqual(self.post(f"/api/presence?t={ana}", {})[0], 200)   # Ana's page is open; Ben's is not
        run("round", "--review", self.review, "--blind", "off", env=self.env)   # a command is not a page
        people = {p["name"]: p for p in self.activity()["people"]}
        self.assertEqual((people["Ana"]["present"], people["Ben"]["present"]), (True, False))
        self.assertFalse(people["Leader"]["present"])

    def test_a_revoked_person_leaves_the_list_of_people(self):
        self.publish_stories()
        ana = self.invite("Ana")
        self.post(f"/api/presence?t={ana}", {})
        self.post(f"/api/invites/i1/revoke?t={self.leader}", {})
        self.assertNotIn("Ana", [p["name"] for p in self.activity()["people"]])

    def test_claude_reads_the_activity_with_its_command(self):
        self.publish_stories()
        ana = self.invite("Ana")
        self.post(f"/api/comments?t={ana}", {"block": "us-1", "text": "Phones too?"})
        self.mark_done(ana)
        shown = json.loads(run("activity", "--review", self.review, env=self.env))
        self.assertEqual([e["text"] for e in shown["activity"]], ["Phones too?"])
        self.assertEqual([p["name"] for p in shown["people"] if p["done"]], ["Ana"])

    # The final input: Claude drafts a summary and a left-out list, the leader edits it, decides each
    # left-out point, reads the preview, and submits; then every comment shows its status.

    def final(self, token=None):
        status, body = self.get(f"/api/final?t={token or self.leader}")
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def draft(self, summary="Ana asks for phones.", covers=(), left_out=(), token=None, round_=None):
        return self.post(f"/api/final/draft?t={self.claude if token is None else token}",
                         {"round": round_ or self.state(self.leader)["round"], "summary": summary,
                          "covers": covers if isinstance(covers, str) else list(covers),
                          "left_out": list(left_out)})

    def edit_final(self, text, token=None, round_=None):
        return self.post(f"/api/final?t={self.leader if token is None else token}",
                         {"round": round_ or self.state(self.leader)["round"], "text": text})

    def decide(self, point, state, token=None, round_=None):
        return self.post(f"/api/final/left-out/{point}?t={self.leader if token is None else token}",
                         {"round": round_ or self.state(self.leader)["round"], "state": state})

    def commented_round(self):
        """Round 1 with a comment from Ana (c1) and one from Ben (c2)."""
        self.publish_stories()
        ana, ben = self.invite("Ana"), self.invite("Ben")
        self.post(f"/api/comments?t={ana}", {"block": "us-1", "text": "Phones too?"})
        self.post(f"/api/comments?t={ben}", {"block": "stories-intro", "text": "Keep the order of the columns."})
        return ana, ben

    def test_a_round_starts_without_a_final_input(self):
        self.publish_stories()
        final = self.final()
        self.assertEqual((final["round"], final["started"], final["text"], final["left_out"], final["preview"]),
                         (1, False, "", [], ""))

    def test_claudes_draft_fills_the_leaders_box_with_the_summary_and_the_left_out_list(self):
        self.commented_round()
        status, _ = self.draft("Ana asks for phones.", covers=["c1"],
                               left_out=[{"text": "Ben: keep the column order.", "comments": ["c2"]}])
        self.assertEqual(status, 200)
        final = self.final()
        self.assertTrue(final["started"])
        self.assertEqual((final["summary"], final["text"], final["covers"]),
                         ("Ana asks for phones.", "Ana asks for phones.", ["c1"]))
        self.assertEqual([(p["id"], p["text"], p["comments"], p["state"]) for p in final["left_out"]],
                         [("l1", "Ben: keep the column order.", ["c2"], "open")])
        self.assertEqual(self.final(self.claude), final)

    def test_claudes_draft_command_reads_a_file_and_the_final_command_prints_the_final_input(self):
        self.commented_round()
        draft_file = os.path.join(self.home, "draft.json")
        with open(draft_file, "w") as f:
            json.dump({"summary": "Phones, and the column order.", "covers": ["c1", "c2"]}, f)
        run("draft", "--review", self.review, "--file", draft_file, env=self.env)
        shown = json.loads(run("final", "--review", self.review, env=self.env))
        self.assertEqual((shown["text"], shown["left_out"]), ("Phones, and the column order.", []))

    def test_the_left_out_check_at_draft_lists_each_comment_that_the_draft_does_not_cover(self):
        self.commented_round()
        self.draft("Ana asks for phones.", covers=["c1"])
        [point] = self.final()["left_out"]
        self.assertEqual((point["comments"], point["state"], point["from"]), (["c2"], "open", "check"))
        self.assertIn("Ben", point["text"])
        self.assertIn("Keep the order of the columns.", point["text"])

    def test_a_draft_with_a_bad_shape_or_an_unknown_comment_is_rejected_and_changes_nothing(self):
        self.commented_round()
        for summary, covers, left_out in [("", [], []), (7, [], []), ("S", ["c9"], []), ("S", "c1", []),
                                          ("S", [], [{"text": ""}]), ("S", [], [{"text": "x", "comments": ["c9"]}]),
                                          ("S", [], ["not a point"])]:
            status, _ = self.draft(summary, covers, left_out)
            self.assertEqual(status, 400, (summary, covers, left_out))
        self.assertFalse(self.final()["started"])

    def test_a_draft_covers_only_comments_of_the_round_it_drafts(self):
        self.commented_round()
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.publish_stories()
        status, body = self.draft("Round two.", covers=["c1"])
        self.assertEqual(status, 400)
        self.assertIn("c1", body)

    def test_only_the_leader_edits_the_final_input(self):
        ana, _ = self.commented_round()
        self.draft("Ana asks for phones.", covers=["c1", "c2"])
        self.assertEqual(self.edit_final("Phones first. Then the column order.")[0], 200)
        self.assertEqual(self.final()["text"], "Phones first. Then the column order.")
        for token in [self.claude, ana, "not-a-token", ""]:
            self.assertEqual(self.edit_final("Changed.", token=token)[0], 403)
        self.assertEqual(self.final()["text"], "Phones first. Then the column order.")
        self.assertEqual(self.final()["summary"], "Ana asks for phones.")   # the draft stays as Claude wrote it

    def test_only_claude_drafts_and_only_the_leader_decides_a_left_out_point(self):
        ana, _ = self.commented_round()
        for token in [self.leader, ana, "not-a-token", ""]:
            self.assertEqual(self.draft("Not Claude.", token=token)[0], 403)
        self.draft("Ana asks for phones.", covers=["c1"])
        for token in [self.claude, ana, "not-a-token", ""]:
            self.assertEqual(self.decide("l1", "added", token=token)[0], 403)
        self.assertEqual(self.final()["left_out"][0]["state"], "open")

    def test_a_new_draft_does_not_erase_the_leaders_work_unless_it_says_replace(self):
        self.commented_round()
        self.draft("First draft.", covers=["c1", "c2"])
        self.assertEqual(self.draft("Second draft.", covers=["c1", "c2"])[0], 200)   # nothing changed yet
        self.edit_final("The leader's words.")
        status, body = self.draft("Third draft.", covers=["c1", "c2"])
        self.assertEqual(status, 409)
        self.assertIn("replace", body)
        self.assertEqual(self.final()["text"], "The leader's words.")
        draft_file = os.path.join(self.home, "draft.json")
        with open(draft_file, "w") as f:
            json.dump({"summary": "Replaced.", "covers": ["c1", "c2"]}, f)
        run("draft", "--review", self.review, "--file", draft_file, "--replace", env=self.env)
        self.assertEqual(self.final()["text"], "Replaced.")

    def test_the_leader_can_write_a_final_input_without_a_draft(self):
        self.commented_round()
        self.edit_final("My own words.")
        final = self.final()
        self.assertEqual((final["started"], final["summary"], final["text"]), (True, "", "My own words."))
        self.assertEqual(self.edit_final(7)[0], 400)

    def test_the_leader_adds_or_dismisses_each_left_out_point_and_can_undo_it(self):
        self.commented_round()
        self.draft("Nothing yet.", left_out=[{"text": "Phones.", "comments": ["c1"]},
                                             {"text": "Column order.", "comments": ["c2"]}])
        self.assertEqual(self.decide("l1", "added")[0], 200)
        self.assertEqual(self.decide("l2", "dismissed")[0], 200)
        self.assertEqual([p["state"] for p in self.final()["left_out"]], ["added", "dismissed"])
        self.assertEqual(self.final()["open"], 0)
        self.decide("l2", "open")
        self.assertEqual(self.final()["open"], 1)
        self.assertEqual(self.decide("l9", "added")[0], 404)
        self.assertEqual(self.decide("l1", "maybe")[0], 400)

    def test_the_preview_is_the_leaders_text_and_then_each_added_point(self):
        self.commented_round()
        self.draft("Ana asks for phones.", covers=["c1"],
                   left_out=[{"text": "Ben: keep the column order.", "comments": ["c2"]},
                             {"text": "A point nobody needs.", "comments": []}])
        self.edit_final("Phones first.")
        self.decide("l1", "added")
        self.decide("l2", "dismissed")
        self.assertEqual(self.final()["preview"],
                         "Phones first.\n\nPoints added from the left-out list:\n- Ben: keep the column order.")

    def test_submit_is_refused_until_every_left_out_point_is_added_or_dismissed(self):
        self.commented_round()
        self.draft("Ana asks for phones.", covers=["c1"])
        status, body = self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual(status, 409)
        self.assertIn("left-out", body)
        self.assertFalse(self.state(self.leader)["submitted"])
        self.assertEqual(self.events(self.leader), [])
        self.decide("l1", "dismissed")
        self.assertEqual(self.post(f"/api/submit?t={self.leader}", {"round": 1})[0], 201)

    def test_the_left_out_check_runs_again_at_submit_for_comments_written_after_the_draft(self):
        self.commented_round()
        self.draft("Both points.", covers=["c1", "c2"])
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "And tablets?"})
        status, body = self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual(status, 409)
        self.assertIn("1 new", body)
        [point] = self.final()["left_out"]
        self.assertEqual((point["comments"], point["state"]), (["c3"], "open"))
        self.decide(point["id"], "added")
        self.assertEqual(self.post(f"/api/submit?t={self.leader}", {"round": 1})[0], 201)

    def test_claude_receives_exactly_the_preview_in_the_submit_event_and_the_final_command(self):
        self.commented_round()
        self.draft("Ana asks for phones.", covers=["c1"],
                   left_out=[{"text": "Ben: keep the column order.", "comments": ["c2"]}])
        self.decide("l1", "added")
        preview = self.final()["preview"]
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        [event] = self.events(self.claude)
        self.assertEqual(event["input"], preview)
        shown = json.loads(run("final", "--review", self.review, env=self.env))
        self.assertEqual((shown["submitted"], shown["preview"]), (True, preview))

    def test_after_submit_every_comment_shows_whether_it_is_in_the_final_input_to_everyone(self):
        ana, ben = self.commented_round()
        self.draft("Ana asks for phones.", covers=["c1"])
        self.assertEqual({c.get("status") for c in self.comments(self.leader)}, {None})   # not before submit
        self.decide("l1", "dismissed")
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        for token in [self.leader, self.claude, ana, ben]:
            statuses = {c["id"]: c["status"] for c in self.comments(token)}
            self.assertEqual(statuses, {"c1": "included", "c2": "not_included"}, token)

    def test_an_added_left_out_point_puts_its_comments_in_the_final_input(self):
        self.commented_round()
        self.draft("Ana asks for phones.", covers=["c1"])
        self.decide("l1", "added")
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual([c["status"] for c in self.comments(self.leader)], ["included", "included"])

    def test_a_submit_without_a_final_input_sends_no_input_and_sets_no_status(self):
        self.commented_round()
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        [event] = self.events(self.claude)
        self.assertNotIn("input", event)
        self.assertEqual({c.get("status") for c in self.comments(self.leader)}, {None})

    def test_the_final_input_cannot_change_after_submit_or_for_an_older_round(self):
        self.commented_round()
        self.draft("Both.", covers=["c1", "c2"])
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual(self.edit_final("Late.")[0], 409)
        self.assertEqual(self.draft("Late.")[0], 409)
        self.assertEqual(self.decide("l1", "added")[0], 409)
        self.publish_stories()
        self.assertEqual(self.edit_final("Old.", round_=1)[0], 409)
        self.assertEqual(self.draft("Old.", round_=1)[0], 409)
        self.assertFalse(self.final()["started"])   # round 2 starts a new final input

    def test_nothing_can_be_drafted_before_the_first_round(self):
        self.assertEqual(self.draft("Too early.", round_=1)[0], 409)
        self.assertEqual(self.edit_final("Too early.", round_=1)[0], 409)

    def test_invited_people_and_wrong_links_cannot_read_the_final_input(self):
        ana, _ = self.commented_round()
        for token in [ana, "not-a-token", ""]:
            self.assertEqual(self.get(f"/api/final?t={token}")[0], 403)

    # The chat: the leader asks, Claude answers, and Claude may propose a change to the presentation,
    # which the leader applies. Answers and decisions change only in a round.

    def chat(self, token):
        status, body = self.get(f"/api/chat?t={token}")
        self.assertEqual(status, 200, body)
        return json.loads(body)["messages"]

    def say(self, token, text, proposal=None):
        payload = {"text": text}
        if proposal is not None:
            payload["proposal"] = proposal
        return self.post(f"/api/chat?t={token}", payload)

    def propose(self, *blocks, text="I can say it more clearly."):
        """Claude proposes new wording for some blocks; return the id of its message."""
        status, body = self.say(self.claude, text, {"blocks": list(blocks)})
        self.assertEqual(status, 201, body)
        return json.loads(body)["id"]

    def apply(self, message, token=None):
        return self.post(f"/api/chat/{message}/apply?t={self.leader if token is None else token}", {})

    def block(self, block_id, token=None):
        state = self.state(token or self.leader)
        return next(b for s in state["blocks"] for b in [s, *s.get("blocks", [])] if b["id"] == block_id)

    def test_the_leader_chats_and_the_message_is_kept_with_name_and_round(self):
        self.publish_stories()
        status, body = self.say(self.leader, "What does story 1 mean?")
        self.assertEqual(status, 201)
        [message] = self.chat(self.leader)
        self.assertEqual(message["id"], json.loads(body)["id"])
        self.assertEqual((message["author"], message["role"], message["round"], message["text"]),
                         ("Leader", "leader", 1, "What does story 1 mean?"))
        self.assertEqual(self.chat(self.claude), [message])

    def test_a_chat_message_from_the_leader_appends_one_line_that_wakes_claude(self):
        self.publish_stories()
        _, body = self.say(self.leader, "What does story 1 mean?")
        [event] = self.events(self.claude)
        self.assertEqual((event["type"], event["round"], event["message"], event["text"]),
                         ("chat", 1, json.loads(body)["id"], "What does story 1 mean?"))
        self.assertEqual(json.loads(self.wait("--after", "0").stdout)["type"], "chat")

    def test_claude_answers_in_the_chat_with_its_commands_and_its_answer_wakes_nobody(self):
        self.publish_stories()
        self.say(self.leader, "What does story 1 mean?")
        said = json.loads(run("say", "--review", self.review, "--text", "It means a web page.", env=self.env))
        self.assertEqual((said["author"], said["role"]), ("Claude", "claude"))
        printed = json.loads(run("chat", "--review", self.review, env=self.env))["messages"]
        self.assertEqual([(m["author"], m["text"]) for m in printed],
                         [("Leader", "What does story 1 mean?"), ("Claude", "It means a web page.")])
        self.assertEqual([e["type"] for e in self.events(self.claude)], ["chat"])   # only the leader's line

    def test_an_empty_chat_message_is_rejected(self):
        for text in ["", "   ", None, 7]:
            self.assertEqual(self.post(f"/api/chat?t={self.leader}", {"text": text})[0], 400, text)
        self.assertEqual(self.chat(self.leader), [])
        self.assertEqual(self.events(self.leader), [])

    def test_the_chat_stays_open_when_comments_are_closed_and_after_a_submit(self):
        self.publish_stories()
        self.set_round(self.leader, comments="closed")
        self.assertEqual(self.say(self.leader, "Still there?")[0], 201)
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual(self.say(self.leader, "One more thing.")[0], 201)
        self.assertEqual(self.say(self.claude, "Yes.")[0], 201)

    def test_only_the_leader_and_claude_read_and_write_the_chat(self):
        self.publish_stories()
        ana = self.invite("Ana")
        self.say(self.leader, "A question.")
        for token in [ana, "not-a-token", ""]:
            self.assertEqual(self.get(f"/api/chat?t={token}")[0], 403)
            self.assertEqual(self.say(token, "Me too.")[0], 403)
        self.assertIn("leader", self.say(ana, "Me too.")[1].lower())
        self.assertEqual(len(self.chat(self.leader)), 1)
        self.assertNotIn("chat", self.state(ana)["can"])

    def test_claude_proposes_new_wording_and_the_page_changes_only_after_apply(self):
        self.publish_stories()
        message = self.propose({"id": "us-1", "text": "As the leader, I want a web page."})
        [proposed] = self.chat(self.leader)
        self.assertEqual(proposed["proposal"]["blocks"], [{"id": "us-1", "text": "As the leader, I want a web page."}])
        self.assertEqual((proposed["proposal"]["round"], proposed["proposal"]["applied"]), (1, False))
        self.assertEqual(self.block("us-1")["text"], self.STORIES["blocks"][0]["blocks"][1]["text"])
        status, body = self.apply(message)
        self.assertEqual(status, 200, body)
        self.assertTrue(json.loads(body)["proposal"]["applied"])
        state = self.state(self.leader)
        self.assertEqual((state["round"], state["updated"]), (1, ["us-1"]))
        self.assertEqual(self.block("us-1")["text"], "As the leader, I want a web page.")
        self.assertTrue(self.chat(self.leader)[0]["proposal"]["applied"])

    def test_apply_changes_only_presentation_and_keeps_comments_picks_and_round_state(self):
        self.publish_questions(self.question(), {"id": "us-1", "type": "item", "text": "A story."})
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Unclear."})
        self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": "xlsx"})
        message = self.propose({"id": "q-format", "title": "Which format?", "why": "Imports depend on it."},
                               {"id": "export", "title": "The export"})
        self.assertEqual(self.apply(message)[0], 200)
        card = self.block("q-format")
        self.assertEqual((card["title"], card["why"]), ("Which format?", "Imports depend on it."))
        self.assertEqual((card["options"], card["recommended"], card["problem"]),
                         (self.question()["options"], "csv", self.question()["problem"]))
        self.assertEqual(self.block("export")["title"], "The export")
        self.assertEqual(sorted(self.state(self.leader)["updated"]), ["export", "q-format"])
        self.assertEqual([c["text"] for c in self.comments(self.leader)], ["Unclear."])
        self.assertEqual([a["option"] for a in self.answers(self.leader)], ["xlsx"])
        self.assertEqual(self.state(self.leader)["round"], 1)

    def test_a_proposal_changes_the_context_of_a_context_first_card_but_never_mixes_the_shapes(self):
        self.publish_questions(self.question(), self.context_question("q-name"))
        message = self.propose({"id": "q-name", "context": "Clearer context.", "changes": "Clearer changes."})
        self.assertEqual(self.apply(message)[0], 200)
        self.assertEqual((self.block("q-name")["context"], self.block("q-name")["changes"]),
                         ("Clearer context.", "Clearer changes."))
        for change in [{"id": "q-name", "problem": "An old field."}, {"id": "q-format", "context": "A new field."}]:
            status, body = self.say(self.claude, "A change.", {"blocks": [change]})
            self.assertEqual(status, 400, change)
            self.assertIn("mixes", body, change)

    def test_a_proposal_cannot_change_an_answer_or_a_decision(self):
        self.publish_questions(self.question(), {"id": "us-1", "type": "item", "text": "A story."})
        for blocks in [[{"id": "q-format", "recommended": "xlsx"}],
                       [{"id": "q-format", "importance": "Skim"}],
                       [{"id": "q-format", "options": []}],
                       [{"id": "us-1", "type": "section"}],
                       [{"id": "us-1", "title": "A title that an item does not have."}],
                       [{"id": "us-1", "text": ""}],
                       [{"id": "us-1", "text": 7}],
                       [{"id": "us-1"}],
                       [{"id": "nowhere", "text": "x"}],
                       [{"id": "us-1", "text": "a"}, {"id": "us-1", "text": "b"}],
                       [{"id": ["us-1"], "text": "x"}],
                       [], "us-1", ["us-1"]]:
            status, body = self.say(self.claude, "A change.", {"blocks": blocks})
            self.assertEqual(status, 400, blocks)
        for proposal in ["text", [], {}]:
            self.assertEqual(self.say(self.claude, "A change.", proposal)[0], 400, proposal)
        self.assertEqual(self.chat(self.leader), [])

    def test_only_claude_proposes_and_only_the_leader_applies(self):
        self.publish_stories()
        status, _ = self.say(self.leader, "My change.", {"blocks": [{"id": "us-1", "text": "Mine."}]})
        self.assertEqual(status, 403)
        ana = self.invite("Ana")
        message = self.propose({"id": "us-1", "text": "Clearer."})
        for token in [self.claude, ana, "not-a-token"]:
            self.assertEqual(self.apply(message, token)[0], 403)
        self.assertEqual(self.state(self.leader)["updated"], [])
        self.assertEqual(self.apply(message)[0], 200)

    def test_applied_text_has_no_white_space_at_its_ends(self):
        self.publish_stories()
        self.apply(self.propose({"id": "us-1", "text": "  Clearer.\n"}))
        self.assertEqual(self.block("us-1")["text"], "Clearer.")

    def test_a_proposal_is_applied_once(self):
        self.publish_stories()
        message = self.propose({"id": "us-1", "text": "Clearer."})
        self.assertEqual(self.apply(message)[0], 200)
        status, body = self.apply(message)
        self.assertEqual(status, 409)
        self.assertIn("already", body)
        self.assertEqual(self.apply("m9")[0], 404)
        self.say(self.leader, "Thanks.")
        self.assertEqual(self.apply("m2")[0], 400)   # a message without a proposal

    def test_a_proposal_for_an_older_round_or_a_submitted_round_is_not_applied(self):
        self.publish_stories()
        old = self.propose({"id": "us-1", "text": "Clearer."})
        self.publish_stories()
        status, body = self.apply(old)
        self.assertEqual(status, 409)
        self.assertIn("round 2", body)
        submitted = self.propose({"id": "us-1", "text": "Clearer."})
        self.post(f"/api/submit?t={self.leader}", {"round": 2})
        self.assertEqual(self.apply(submitted)[0], 409)
        self.assertEqual(self.block("us-1")["text"], self.STORIES["blocks"][0]["blocks"][1]["text"])

    def test_apply_appends_one_line_that_tells_claude_what_changed(self):
        self.publish_stories()
        message = self.propose({"id": "us-1", "text": "Clearer."})
        self.apply(message)
        [event] = self.events(self.claude)
        self.assertEqual((event["type"], event["round"], event["message"], event["blocks"]),
                         ("apply", 1, message, ["us-1"]))

    def test_an_applied_block_is_marked_updated_not_new_and_the_next_round_keeps_it(self):
        self.publish_stories()
        self.publish_stories()
        self.apply(self.propose({"id": "us-1", "text": "Clearer."}))
        state = self.state(self.leader)
        self.assertEqual((state["new"], state["updated"]), ([], ["us-1"]))
        kept = json.loads(json.dumps(self.STORIES))
        kept["blocks"][0]["blocks"][1]["text"] = "Clearer."
        self.post(f"/api/rounds?t={self.leader}", kept)
        state = self.state(self.leader)
        self.assertEqual((state["new"], state["updated"]), ([], []))

    # Diagrams: hand-drawn SVG first, Mermaid for large graphs, and "Improve this diagram".

    SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 120">'
           '<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" orient="auto">'
           '<path class="arrowhead" d="M0 0L10 5L0 10z"/></marker></defs>'
           '<rect id="leader" class="actor" x="10" y="40" width="100" height="40" rx="6"/>'
           '<text x="60" y="60" text-anchor="middle">Leader &lt;b&gt;</text>'
           '<line class="line" x1="110" y1="60" x2="200" y2="60" marker-end="url(#arrow)"/>'
           '<rect class="store" x="200" y="40" width="100" height="40"/></svg>')
    MERMAID = "flowchart LR\n  page[Page] -->|submit| server(Server):::service\n  server --> log[(events.log)]:::store"

    def diagram(self, diagram_id="d-flow", **fields):
        drawing = {} if {"svg", "mermaid"} & set(fields) else {"svg": self.SVG}
        return {"id": diagram_id, "type": "diagram", "title": "How a submit wakes Claude", **drawing, **fields}

    def publish_diagrams(self, *diagrams):
        round_ = {"blocks": [{"id": "design", "type": "section", "title": "Design", "blocks": list(diagrams)}]}
        return self.post(f"/api/rounds?t={self.leader}", round_)

    def drawn(self, block_id, token=None):
        return self.block(block_id, token)["drawing"]

    @staticmethod
    def flat(tree):
        """Every element of a drawing, depth first, and every text in it."""
        tags, texts = [], []

        def visit(node):
            if isinstance(node, str):
                texts.append(node)
                return
            tags.append(node)
            for child in node["children"]:
                visit(child)
        visit(tree)
        return tags, texts

    def test_a_hand_drawn_svg_diagram_is_published_as_a_drawing_of_plain_data(self):
        self.assertEqual(self.publish_diagrams(self.diagram(caption="The server writes one line."))[0], 201)
        block = self.block("d-flow")
        self.assertEqual((block["title"], block["caption"]), ("How a submit wakes Claude", "The server writes one line."))
        tags, texts = self.flat(block["drawing"])
        self.assertEqual(tags[0]["tag"], "svg")
        self.assertEqual(tags[0]["attrs"]["viewBox"], "0 0 320 120")
        self.assertIn({"tag": "rect", "attrs": {"id": "d-d-flow-leader", "class": "actor", "x": "10", "y": "40",
                                                "width": "100", "height": "40", "rx": "6"}, "children": []}, tags)
        self.assertIn("Leader <b>", texts)   # markup in a label stays text
        line = next(t for t in tags if t["tag"] == "line")
        self.assertEqual(line["attrs"]["marker-end"], "url(#d-d-flow-arrow)")   # ids carry the diagram's prefix

    MALICIOUS = {
        "script": '<svg viewBox="0 0 9 9"><script>window.pwned = 1</script></svg>',
        "onload": '<svg viewBox="0 0 9 9" onload="window.pwned = 1"><rect/></svg>',
        "onclick": '<svg viewBox="0 0 9 9"><rect class="actor" onclick="window.pwned = 1"/></svg>',
        "foreignObject": '<svg viewBox="0 0 9 9"><foreignObject><div>x</div></foreignObject></svg>',
        "a": '<svg viewBox="0 0 9 9"><a href="javascript:alert(1)"><rect/></a></svg>',
        "image": '<svg viewBox="0 0 9 9"><image href="http://evil.example/x.png"/></svg>',
        "use": '<svg viewBox="0 0 9 9"><use href="http://evil.example/x.svg#a"/></svg>',
        "xlink:href": ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                       'viewBox="0 0 9 9"><rect xlink:href="javascript:alert(1)"/></svg>'),
        "style element": '<svg viewBox="0 0 9 9"><style>rect{fill:url(http://evil.example)}</style></svg>',
        "style attribute": '<svg viewBox="0 0 9 9"><rect style="fill:red"/></svg>',
        "fill": '<svg viewBox="0 0 9 9"><rect fill="red"/></svg>',
        "external marker": '<svg viewBox="0 0 9 9"><line marker-end="url(http://evil.example/m.svg#a)"/></svg>',
        "url in a value": '<svg viewBox="0 0 9 9"><rect transform="url(http://evil.example)"/></svg>',
        "entity": '<!DOCTYPE svg [<!ENTITY x "boom">]><svg viewBox="0 0 9 9"><text>&x;</text></svg>',
        "xhtml": '<svg viewBox="0 0 9 9"><h:p xmlns:h="http://www.w3.org/1999/xhtml">x</h:p></svg>',
        "unknown class": '<svg viewBox="0 0 9 9"><rect class="bar"/></svg>',
        "not xml": '<svg viewBox="0 0 9 9"><rect></svg>',
        "no viewBox": '<svg><rect class="actor"/></svg>',
        "not svg": '<html><body>x</body></html>',
        "css escape": '<svg viewBox="0 0 9 9"><line class="line" stroke-dasharray="\\75 rl(x)"/></svg>',
        "quote in a value": '<svg viewBox="0 0 9 9"><rect x="1&quot;;x:url(a)"/></svg>',
        "too deep": '<svg viewBox="0 0 9 9">' + '<g>' * 1200 + '</g>' * 1200 + '</svg>',
    }

    def test_an_svg_with_script_events_links_or_styles_is_refused_and_nothing_is_published(self):
        for name, svg in self.MALICIOUS.items():
            with self.subTest(name):
                status, body = self.publish_diagrams(self.diagram(svg=svg))
                self.assertEqual(status, 400, body)
                self.assertIn("d-flow", body)
        self.assertEqual(self.state(self.leader)["round"], 0)

    def test_a_diagram_needs_a_title_and_exactly_one_drawing(self):
        for block in [self.diagram(title=""), {"id": "d", "type": "diagram", "svg": self.SVG},
                      self.diagram(svg=self.SVG, mermaid=self.MERMAID), {"id": "d", "type": "diagram", "title": "T"},
                      self.diagram(svg="  "), self.diagram(mermaid=7), self.diagram(svg=self.SVG, caption="")]:
            with self.subTest(block):
                self.assertEqual(self.publish_diagrams(block)[0], 400)

    def test_a_mermaid_diagram_is_drawn_by_the_server_with_a_box_per_node_and_its_role(self):
        self.assertEqual(self.publish_diagrams(self.diagram(mermaid=self.MERMAID))[0], 201)
        block = self.block("d-flow")
        self.assertEqual(block["mermaid"], self.MERMAID)
        tags, texts = self.flat(block["drawing"])
        for label in ["Page", "Server", "events.log", "submit"]:
            self.assertIn(label, texts)
        roles = [t["attrs"]["class"] for t in tags if t["tag"] in ("rect", "polygon", "ellipse")
                 and t["attrs"].get("class") != "paper"]
        self.assertEqual(roles, ["box", "service", "store"])
        self.assertEqual(sum(t["tag"] == "line" for t in tags), 2)

    def test_mermaid_labels_stay_text_and_every_shape_and_arrow_kind_is_drawn(self):
        source = ("graph TD\n%% a comment\nA{\"<img src=x onerror=alert(1)>\"} -- yes --> B((Done))\n"
                  "A -.-> C([Later]); A ==> D\nD --- A\nclass D accent")
        self.assertEqual(self.publish_diagrams(self.diagram(mermaid=source))[0], 201)
        tags, texts = self.flat(self.drawn("d-flow"))
        self.assertIn("<img src=x onerror=alert(1)>", texts)
        self.assertEqual({t["tag"] for t in tags} - {"svg", "defs", "marker", "path", "g", "rect", "text", "line",
                                                     "polygon", "ellipse"}, set())
        self.assertIn("accent", [t["attrs"].get("class") for t in tags])
        self.assertIn("line dashed", [t["attrs"].get("class") for t in tags])

    def test_a_risk_role_is_accepted_in_a_hand_drawn_svg_and_in_mermaid(self):
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 120">'
               '<rect class="risk" x="10" y="40" width="100" height="40" rx="6"/>'
               '<text x="60" y="60" text-anchor="middle">Time-out</text></svg>')
        mermaid = "flowchart LR\n  job[Export job] --> late[Time-out]:::risk\n  class job risk"
        status, body = self.publish_diagrams(self.diagram(svg=svg), self.diagram("d-mm", mermaid=mermaid))
        self.assertEqual(status, 201, body)
        svg_tags, _ = self.flat(self.drawn("d-flow"))
        self.assertIn("risk", [t["attrs"].get("class") for t in svg_tags])
        mm_tags, _ = self.flat(self.drawn("d-mm"))
        self.assertEqual([t["attrs"]["class"] for t in mm_tags if t["tag"] == "rect" and t["attrs"].get("class") != "paper"],
                         ["risk", "risk"])

    def test_mermaid_that_the_page_cannot_draw_is_refused_with_the_line_that_fails(self):
        for source, said in [("sequenceDiagram\nA->>B: hi", "flowchart"),
                             ("flowchart TD\nsubgraph One\nA --> B\nend", "subgraph"),
                             ("flowchart TD\nA --> B\nclassDef red fill:#f00", "roles"),
                             ("flowchart TD\nA --> B\nclick A call evil()", "click"),
                             ("flowchart TD\nA:::purple --> B", "purple"),
                             ("flowchart TD\nA --> B\nthis is not mermaid", "Line 3"),
                             ("flowchart TD\nA[Open --> B", "closing")]:
            with self.subTest(source):
                status, body = self.publish_diagrams(self.diagram(mermaid=source))
                self.assertEqual(status, 400, body)
                self.assertIn(said, body)

    def test_people_comment_on_a_diagram_and_quote_its_caption(self):
        self.publish_diagrams(self.diagram(caption="The server writes one line."))
        ana = self.invite("Ana")
        status, _ = self.post(f"/api/comments?t={ana}", {"block": "d-flow", "quote": "writes one line", "text": "Which?"})
        self.assertEqual(status, 201)
        self.assertEqual(self.comments(self.leader)[0]["block"], "d-flow")

    def improve(self, token, diagram_id="d-flow", text="Please redraw this diagram as a hand-drawn SVG."):
        return self.post(f"/api/chat?t={token}", {"text": text, "improve": diagram_id})

    def test_improve_this_diagram_sends_a_chat_request_that_names_the_diagram_and_wakes_claude(self):
        self.publish_diagrams(self.diagram(mermaid=self.MERMAID))
        status, body = self.improve(self.leader)
        self.assertEqual(status, 201, body)
        [message] = self.chat(self.leader)
        self.assertEqual((message["role"], message["improve"]), ("leader", "d-flow"))
        [event] = self.events(self.claude)
        self.assertEqual((event["type"], event["message"], event["improve"]), ("chat", message["id"], "d-flow"))
        woke = json.loads(self.wait("--after", "0").stdout)
        self.assertEqual((woke["type"], woke["improve"]), ("chat", "d-flow"))

    def test_improve_names_a_mermaid_diagram_of_the_latest_round(self):
        self.publish_diagrams(self.diagram(), self.diagram("d-big", mermaid=self.MERMAID),
                              {"id": "us-1", "type": "item", "text": "A story."})
        for diagram_id in ["d-flow", "us-1", "nowhere", 7, None]:
            with self.subTest(diagram_id):
                self.assertEqual(self.improve(self.leader, diagram_id)[0], 400)
        self.assertEqual(self.events(self.claude), [])
        self.assertEqual(self.improve(self.leader, "d-big")[0], 201)

    def test_only_the_leader_asks_claude_to_improve_a_diagram(self):
        self.publish_diagrams(self.diagram(mermaid=self.MERMAID))
        ana = self.invite("Ana")
        for token in [self.claude, ana, "not-a-token", ""]:
            self.assertEqual(self.improve(token)[0], 403)
        self.assertEqual(self.chat(self.leader), [])
        self.assertIn("improve_diagram", self.state(self.leader)["can"])
        self.assertNotIn("improve_diagram", self.state(self.claude)["can"])
        self.assertNotIn("improve_diagram", self.state(ana)["can"])

    def test_claude_proposes_an_svg_for_a_mermaid_diagram_and_apply_replaces_it(self):
        self.publish_diagrams(self.diagram(mermaid=self.MERMAID))
        proposal = os.path.join(self.home, "svg.json")
        with open(proposal, "w") as f:
            json.dump({"blocks": [{"id": "d-flow", "svg": self.SVG}]}, f)
        said = json.loads(run("say", "--review", self.review, "--text", "Here is a clearer drawing.",
                              "--propose", proposal, env=self.env))
        [message] = self.chat(self.leader)
        tags, _ = self.flat(message["proposal"]["blocks"][0]["drawing"])   # the leader sees it before Apply
        self.assertIn("actor", [t["attrs"].get("class") for t in tags])
        self.assertIn("mermaid", self.block("d-flow"))
        self.assertEqual(self.apply(said["id"])[0], 200)
        block = self.block("d-flow")
        self.assertNotIn("mermaid", block)
        self.assertEqual(block["svg"], self.SVG)
        self.assertEqual(self.state(self.leader)["updated"], ["d-flow"])
        self.assertEqual(self.flat(block["drawing"])[0][0]["attrs"]["viewBox"], "0 0 320 120")

    def test_a_proposed_drawing_passes_the_same_checks_as_a_published_one(self):
        self.publish_diagrams(self.diagram(mermaid=self.MERMAID))
        for change in [{"id": "d-flow", "svg": self.MALICIOUS["script"]},
                       {"id": "d-flow", "svg": self.MALICIOUS["onclick"]},
                       {"id": "d-flow", "mermaid": "flowchart TD\nsubgraph X"},
                       {"id": "d-flow", "svg": self.SVG, "mermaid": self.MERMAID}]:
            with self.subTest(change):
                self.assertEqual(self.say(self.claude, "A drawing.", {"blocks": [change]})[0], 400)
        self.assertEqual(self.say(self.claude, "New words.", {"blocks": [{"id": "d-flow", "title": "Submit",
                                                                          "caption": "One line."}]})[0], 201)

    # The workflow: the step of the mattpocock-skills flow, its checklist, and "Prepare the next step".

    def workflow(self, token=None):
        status, body = self.get(f"/api/workflow?t={self.leader if token is None else token}")
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def set_workflow(self, step, checklist=(), token=None):
        return self.post(f"/api/workflow?t={self.claude if token is None else token}", {"step": step, "checklist": list(checklist)})

    def prepare(self, step=None, token=None):
        return self.post(f"/api/workflow/prepare?t={self.leader if token is None else token}",
                         {"step": step or self.workflow()["step"]})

    def ready(self, command="/to-spec", token=None, **fields):
        return self.post(f"/api/workflow/ready?t={self.claude if token is None else token}", {"command": command, **fields})

    def workflow_command(self, *args):
        return json.loads(run("workflow", "--review", self.review, *args, env=self.env))

    def test_a_new_review_starts_at_the_first_step_of_the_flow_with_nothing_prepared(self):
        flow = self.workflow()
        self.assertEqual([s["id"] for s in flow["steps"]], ["grill", "spec", "tickets", "build", "review"])
        self.assertEqual([s["name"] for s in flow["steps"]],
                         ["Grill with docs", "Spec issue", "Tickets", "Build", "Review & merge"])
        self.assertEqual((flow["step"], flow["next"], flow["checklist"], flow["preparing"], flow["ready"]),
                         ("grill", "spec", [], False, None))

    def test_each_step_shows_the_user_only_command_that_starts_it(self):
        commands = {s["id"]: s["command"] for s in self.workflow()["steps"]}
        self.assertEqual(commands["grill"], "/grill-with-docs")
        self.assertEqual(commands["spec"], "/to-spec")
        self.assertTrue(commands["tickets"].startswith("/to-tickets"))
        self.assertTrue(all(c.startswith("/") for c in commands.values()))
        self.assertTrue(all(s["does"] for s in self.workflow()["steps"]))

    def test_claudes_workflow_command_sets_the_step_and_the_checklist_and_every_reader_sees_them(self):
        file = os.path.join(self.home, "workflow.json")
        checklist = [{"text": "Every question has an answer.", "done": True},
                     {"text": "The document names each decision.", "done": False}]
        with open(file, "w") as f:
            json.dump({"step": "spec", "checklist": checklist}, f)
        shown = self.workflow_command("--file", file)
        self.assertEqual((shown["step"], shown["next"], shown["checklist"]), ("spec", "tickets", checklist))
        ana = self.invite("Ana")
        for token in [self.leader, self.claude, ana]:
            self.assertEqual((self.workflow(token)["step"], self.workflow(token)["checklist"]), ("spec", checklist))
        self.assertEqual(self.workflow_command()["step"], "spec")   # without options it prints the workflow

    def test_a_bad_step_or_checklist_is_refused_and_changes_nothing(self):
        for payload in [{"step": "deploy"}, {"step": None}, {"step": "spec", "checklist": "x"},
                        {"step": "spec", "checklist": [{"text": "", "done": False}]},
                        {"step": "spec", "checklist": [{"text": "Two\nlines", "done": False}]},
                        {"step": "spec", "checklist": [{"text": "Ok", "done": "yes"}]},
                        {"step": "spec", "checklist": [{"text": "x", "done": False}] * 21}]:
            with self.subTest(payload):
                status, body = self.post(f"/api/workflow?t={self.claude}", payload)
                self.assertEqual(status, 400, body)
        status, body = self.set_workflow("deploy")
        self.assertIn("grill, spec, tickets, build, review", body)
        self.assertEqual(self.workflow()["step"], "grill")

    def test_prepare_the_next_step_wakes_claude_and_shows_that_claude_is_working(self):
        status, body = self.prepare("grill")
        self.assertEqual(status, 201, body)
        [event] = self.events(self.claude)
        self.assertEqual((event["type"], event["step"], event["next"]), ("prepare", "grill", "spec"))
        self.assertTrue(self.workflow()["preparing"])
        woke = self.wait("--after", "0")
        self.assertEqual(json.loads(woke.stdout)["type"], "prepare")

    def test_claude_says_the_next_step_is_ready_with_the_command_and_the_working_state_ends(self):
        self.prepare()
        shown = self.workflow_command("--ready", "/to-spec", "--note", "Every decision is in the document.")
        self.assertFalse(shown["preparing"])
        self.assertEqual(shown["ready"], {"step": "spec", "command": "/to-spec",
                                          "note": "Every decision is in the document."})
        self.assertEqual(self.workflow(self.invite("Ana"))["ready"]["command"], "/to-spec")

    def test_the_ready_command_is_one_line_that_the_leader_types(self):
        for command in ["", "to-spec", "/to-spec\nrm -rf x", None, "/" + "x" * 400]:
            with self.subTest(command):
                self.assertEqual(self.ready(command)[0], 400)
        self.assertEqual(self.ready("/to-spec", note="Two\nlines")[0], 400)
        self.assertEqual(self.ready("  /to-tickets 9  ")[0], 200)
        self.assertEqual(self.workflow()["ready"]["command"], "/to-tickets 9")

    def test_prepare_names_the_step_the_leader_read_and_runs_once_at_a_time(self):
        self.set_workflow("spec")
        status, body = self.prepare("grill")
        self.assertEqual(status, 409)
        self.assertIn("Spec issue", body)
        self.assertEqual(self.prepare("spec")[0], 201)
        status, body = self.prepare("spec")
        self.assertEqual(status, 409)
        self.assertIn("already preparing", body)
        self.assertEqual(len(self.events(self.claude)), 1)
        self.assertEqual(self.post(f"/api/workflow/prepare?t={self.leader}", {})[0], 400)

    def test_the_last_step_has_no_next_step_to_prepare(self):
        self.set_workflow("review")
        flow = self.workflow()
        self.assertIsNone(flow["next"])
        self.assertEqual(self.prepare("review")[0], 409)
        self.assertEqual(self.ready("/push")[0], 409)
        self.assertEqual(self.events(self.claude), [])

    def test_a_new_step_ends_the_working_state_and_drops_the_ready_command(self):
        self.prepare()
        self.ready("/to-spec")
        self.set_workflow("spec", [{"text": "The spec issue exists.", "done": True}])
        flow = self.workflow()
        self.assertEqual((flow["step"], flow["preparing"], flow["ready"]), ("spec", False, None))
        self.prepare("spec")
        self.set_workflow("spec", [{"text": "The spec issue exists.", "done": False}])   # same step: still working
        self.assertTrue(self.workflow()["preparing"])

    def test_the_flow_diagram_marks_the_current_step_and_the_closed_stages_before_it_as_done(self):
        self.close_stage("grill")
        self.close_stage("spec")
        self.set_workflow("tickets")
        tags, _ = self.flat(self.workflow()["drawing"])
        marked = {}
        for group in tags:
            if group["tag"] == "g" and group["children"] and not isinstance(group["children"][0], str) \
                    and group["children"][0]["tag"] == "rect":
                words = "".join(c for t in group["children"][1:] for c in t["children"])
                marked[words] = group["children"][0]["attrs"]["class"]
        self.assertEqual(marked, {"Grill with docs": "service", "Spec issue": "service", "Tickets": "accent",
                                  "Build": "box", "Review & merge": "box"})
        self.assertIn("current step", self.workflow()["legend"])
        self.assertEqual(sum(t["tag"] == "line" for t in tags), 4)

    def test_the_flow_diagram_is_a_hand_drawn_svg_with_a_title_and_a_you_are_here_mark(self):
        self.set_workflow("build")
        drawing = self.workflow()["drawing"]
        tags, texts = self.flat(drawing)
        self.assertEqual(drawing["tag"], "svg")
        self.assertTrue(drawing["attrs"]["viewBox"].startswith("0 0 "))   # drawn by hand, not laid out by Mermaid
        self.assertLessEqual(int(drawing["attrs"]["viewBox"].split()[2]), 800)
        [title] = [t for t in tags if t["tag"] == "title"]
        self.assertEqual(title["children"], ["The workflow. The current step is Build."])
        self.assertIn("You are here", texts)

    def test_only_claude_sets_the_step_and_only_the_leader_asks_to_prepare(self):
        ana = self.invite("Ana")
        for token in [self.leader, ana]:
            status, body = self.set_workflow("spec", token=token)
            self.assertEqual(status, 403)
            self.assertIn("Only Claude", body)
            self.assertEqual(self.ready(token=token)[0], 403)
        for token in [self.claude, ana]:
            status, body = self.prepare("grill", token=token)
            self.assertEqual(status, 403)
            self.assertIn("Only the leader", body)
        self.assertEqual((self.workflow()["step"], self.workflow()["preparing"]), ("grill", False))

    def test_the_leader_stops_waiting_when_claude_does_not_answer_and_can_prepare_again(self):
        self.prepare("grill")
        status, body = self.post(f"/api/workflow/stop?t={self.leader}", {"step": "grill"})
        self.assertEqual(status, 200, body)
        self.assertFalse(json.loads(body)["preparing"])
        self.assertEqual(self.prepare("grill")[0], 201)
        [_, event] = self.events(self.claude)
        self.assertEqual(event["type"], "prepare")

    def test_stop_waiting_needs_a_working_state_and_the_step_the_leader_read(self):
        self.assertEqual(self.post(f"/api/workflow/stop?t={self.leader}", {"step": "grill"})[0], 409)
        self.prepare("grill")
        self.assertEqual(self.post(f"/api/workflow/stop?t={self.leader}", {"step": "spec"})[0], 409)
        self.assertEqual(self.post(f"/api/workflow/stop?t={self.leader}", {})[0], 400)
        self.assertTrue(self.workflow()["preparing"])

    def test_the_page_data_says_who_may_prepare_the_next_step(self):
        self.assertIn("prepare_step", self.state(self.leader)["can"])
        self.assertNotIn("set_workflow", self.state(self.leader)["can"])
        self.assertIn("set_workflow", self.state(self.claude)["can"])
        self.assertNotIn("prepare_step", self.state(self.invite("Ana"))["can"])

    # The ticket tracker: the spec issue's tickets on the Workflow tab, read from a fake gh on a timer.

    @staticmethod
    def sub_issue(number, title, state="OPEN", labels=(), prs=(), repo="lcguid/agent-skills"):
        return {"number": number, "title": title, "state": state, "repository": {"nameWithOwner": repo},
                "labels": {"nodes": [{"name": n} for n in labels]},
                "closedByPullRequestsReferences": {"nodes": [{"state": s} for s in prs]}}

    def gh_answers(self, *nodes, raw=None):
        """What the fake gh prints from now on: the sub-issues of the spec issue, or a raw text."""
        folder = os.path.join(self.home, "fake-gh")
        os.makedirs(folder, exist_ok=True)
        text = raw if raw is not None else json.dumps(
            {"data": {"repository": {"issue": {"subIssues": {"nodes": list(nodes)}}}}})
        with open(os.path.join(folder, "answer"), "w") as f:
            f.write(text)

    def gh_fails(self):
        os.remove(os.path.join(self.home, "fake-gh", "answer"))

    def gh_calls(self):
        try:
            with open(os.path.join(self.home, "fake-gh", "calls")) as f:
                return [json.loads(line) for line in f]
        except FileNotFoundError:
            return []

    def link_spec(self, spec=9, repo="lcguid/agent-skills", token=None):
        return self.post(f"/api/tickets?t={self.claude if token is None else token}", {"repo": repo, "spec": spec})

    def tickets(self, token=None):
        return self.workflow(token)["tickets"]

    def tickets_when(self, check, token=None, timeout=10):
        """The tickets as the page reads them, once check(tickets) holds; fail if it never does."""
        end = time.monotonic() + timeout
        while True:
            shown = self.tickets(token)
            if check(shown):
                return shown
            if time.monotonic() > end:
                self.fail(f"the tickets never reached the expected state: {shown}")
            time.sleep(0.05)

    def test_a_review_with_no_spec_issue_lists_no_tickets_and_calls_no_gh(self):
        self.assertEqual(self.tickets(), {"linked": False})
        self.assertEqual(json.loads(self.get(f"/api/tickets?t={self.leader}")[1]), {"linked": False})
        time.sleep(0.5)   # a few timer ticks
        self.assertEqual(self.gh_calls(), [])

    def test_claudes_tickets_command_links_the_spec_and_every_reader_sees_each_ticket_with_its_state(self):
        self.gh_answers(self.sub_issue(10, "Tracer bullet"),
                        self.sub_issue(11, "Comments", labels=["enhancement", "in-progress"]),
                        self.sub_issue(12, "Submit", labels=["in-progress"], prs=["CLOSED", "OPEN"]),
                        self.sub_issue(13, "Questions", state="CLOSED", prs=["MERGED"]),
                        self.sub_issue(14, "Not needed", state="CLOSED", labels=["wontfix"]),
                        self.sub_issue(3, "Elsewhere", repo="other/place"))
        linked = json.loads(run("tickets", "--review", self.review, "--repo", "lcguid/agent-skills", "--spec", "9",
                                env=self.env))
        self.assertEqual((linked["linked"], linked["repo"], linked["spec"]), (True, "lcguid/agent-skills", 9))
        self.assertEqual(linked["spec_url"], "https://github.com/lcguid/agent-skills/issues/9")
        shown = self.tickets_when(lambda t: t["list"] is not None)
        self.assertEqual([(t["number"], t["title"], t["state"], t["state_name"]) for t in shown["list"]],
                         [(10, "Tracer bullet", "open", "Open"), (11, "Comments", "in_progress", "In progress"),
                          (12, "Submit", "pr_open", "PR open"), (13, "Questions", "merged", "Merged"),
                          (14, "Not needed", "closed", "Closed"), (3, "Elsewhere", "open", "Open")])
        self.assertEqual(shown["list"][0]["url"], "https://github.com/lcguid/agent-skills/issues/10")
        self.assertEqual(shown["list"][5]["url"], "https://github.com/other/place/issues/3")
        self.assertIsNotNone(shown["updated"])
        self.assertIsNone(shown["error"])
        ana = self.invite("Ana")
        for token in [self.claude, ana]:
            self.assertEqual(self.tickets(token)["list"], shown["list"])
        self.assertEqual(json.loads(run("tickets", "--review", self.review, env=self.env))["list"], shown["list"])

    def test_gh_is_called_with_an_argument_list_that_names_the_repo_and_the_spec_issue(self):
        self.gh_answers()
        self.link_spec(42, "some-owner/some.repo")
        self.tickets_when(lambda t: t["list"] == [])
        call = self.gh_calls()[0]
        self.assertEqual(call[:2], ["api", "graphql"])
        self.assertEqual(call[call.index("-F") + 1], "number=42")
        pairs = [call[i + 1] for i, flag in enumerate(call) if flag == "-f"]
        self.assertIn("owner=some-owner", pairs)
        self.assertIn("name=some.repo", pairs)
        self.assertIn("subIssues", next(p for p in pairs if p.startswith("query=")))

    def test_the_server_refreshes_the_list_on_a_timer_with_no_claude_turn(self):
        self.gh_answers(self.sub_issue(10, "Tracer bullet"))
        self.link_spec()
        self.tickets_when(lambda t: t["list"] and t["list"][0]["state"] == "open")
        self.gh_answers(self.sub_issue(10, "Tracer bullet", labels=["in-progress"], prs=["OPEN"]))
        shown = self.tickets_when(lambda t: t["list"][0]["state"] == "pr_open")
        self.assertEqual(shown["list"][0]["state_name"], "PR open")

    def test_a_failed_refresh_keeps_the_last_list_and_says_when_the_list_was_updated(self):
        self.gh_answers(self.sub_issue(10, "Tracer bullet"))
        self.link_spec()
        good = self.tickets_when(lambda t: t["list"] is not None)
        self.gh_fails()
        shown = self.tickets_when(lambda t: t["error"] is not None)
        self.assertEqual((shown["list"], shown["updated"]), (good["list"], good["updated"]))
        self.assertIn("Could not resolve to an Issue", shown["error"])
        self.assertIsNotNone(shown["failed"])
        self.gh_answers(self.sub_issue(10, "Tracer bullet"))   # the next good refresh clears the error
        shown = self.tickets_when(lambda t: t["error"] is None)
        self.assertIsNone(shown["failed"])

    def test_a_failed_first_refresh_shows_the_error_and_no_list(self):
        self.link_spec()
        shown = self.tickets_when(lambda t: t["error"] is not None)
        self.assertEqual((shown["list"], shown["updated"]), (None, None))

    def test_an_answer_that_github_did_not_send_is_a_failed_refresh(self):
        self.gh_answers(self.sub_issue(10, "Tracer bullet"))
        self.link_spec()
        good = self.tickets_when(lambda t: t["list"] is not None)["list"]
        for raw, why in [("not json", "not JSON"), ("[1]", "not a JSON object"),
                         (json.dumps({"errors": [{"message": "Bad\ncredentials"}]}), "Bad credentials"),
                         (json.dumps({"data": {"repository": {"issue": None}}}), "does not know the spec issue")]:
            with self.subTest(raw):
                self.gh_answers(raw=raw)
                shown = self.tickets_when(lambda t: t["error"] and why in t["error"])
                self.assertEqual(shown["list"], good)

    def test_untrusted_fields_from_gh_are_checked_and_each_link_is_built_by_the_server(self):
        self.gh_answers(self.sub_issue(10, "<img src=x onerror=alert(1)>\nTwo lines" + "x" * 400),
                        {**self.sub_issue(11, "A bad repo"), "repository": {"nameWithOwner": "evil/../../x"}},
                        {**self.sub_issue(12, "A bad number"), "number": "12"},
                        {**self.sub_issue(13, "A link from GitHub"), "url": "javascript:alert(1)"},
                        "not an issue")
        self.link_spec()
        shown = self.tickets_when(lambda t: t["list"] is not None)["list"]
        self.assertEqual([t["number"] for t in shown], [10, 13])
        self.assertTrue(shown[0]["title"].startswith("<img src=x onerror=alert(1)> Two lines"))
        self.assertEqual(len(shown[0]["title"]), 300)
        self.assertEqual(shown[1]["url"], "https://github.com/lcguid/agent-skills/issues/13")

    def test_a_slow_gh_never_blocks_the_page_and_times_out(self):
        self.gh_answers(self.sub_issue(10, "Tracer bullet"))
        with open(os.path.join(self.home, "fake-gh", "sleep"), "w") as f:
            f.write("3")
        self.link_spec()
        time.sleep(0.3)   # the refresh is now waiting for gh
        started = time.monotonic()
        self.assertEqual(self.tickets()["list"], None)
        self.assertLess(time.monotonic() - started, 0.5)
        shown = self.tickets_when(lambda t: t["error"] is not None)
        self.assertIn("did not answer", shown["error"])

    def test_a_bad_repo_or_spec_number_is_refused_and_gh_is_never_called(self):
        for repo, spec in [("-x/y", 9), ("@file/y", 9), ("a/b;rm -rf x", 9), ("a", 9), ("a/..", 9), ("a/b/c", 9),
                           ("../x", 9), (None, 9), ("lcguid/agent-skills", "9"), ("lcguid/agent-skills", 0),
                           ("lcguid/agent-skills", True), ("lcguid/agent-skills", -1),
                           ("lcguid/agent-skills", 10**12), ("lcguid/agent-skills", None)]:
            with self.subTest(repo=repo, spec=spec):
                self.assertEqual(self.link_spec(spec, repo)[0], 400)
        self.assertEqual(self.tickets(), {"linked": False})
        time.sleep(0.5)
        self.assertEqual(self.gh_calls(), [])

    def test_a_new_spec_issue_starts_a_new_list_and_the_same_one_keeps_its_list(self):
        self.gh_answers(self.sub_issue(10, "Tracer bullet"))
        self.link_spec(9)
        first = self.tickets_when(lambda t: t["list"] is not None)
        self.gh_fails()
        self.assertEqual(self.link_spec(9)[0], 200)
        self.assertEqual(self.tickets()["list"], first["list"])   # the same spec issue: the list stays
        self.assertEqual(self.link_spec(20)[0], 200)
        shown = self.tickets()
        self.assertEqual((shown["spec"], shown["list"], shown["updated"]), (20, None, None))

    def test_only_claude_links_the_spec_issue(self):
        ana = self.invite("Ana")
        for token in [self.leader, ana]:
            status, body = self.link_spec(token=token)
            self.assertEqual(status, 403)
            self.assertIn("Only Claude", body)
        self.assertEqual(self.tickets(), {"linked": False})
        self.assertIn("link_tickets", self.state(self.claude)["can"])
        self.assertNotIn("link_tickets", self.state(self.leader)["can"])

    # Ticket times: when each ticket started and was done (from GitHub), and Claude's estimate.

    @staticmethod
    def timed_issue(number, state="OPEN", labeled=(), closed_at=None, prs=(), labels=()):
        """A sub-issue with the times GitHub sends: labeled is a list of (label, time) events."""
        return {"number": number, "title": f"Ticket {number}", "state": state, "closedAt": closed_at,
                "repository": {"nameWithOwner": "lcguid/agent-skills"},
                "labels": {"nodes": [{"name": n} for n in labels]},
                "timelineItems": {"nodes": [{"createdAt": at, "label": {"name": name}} for name, at in labeled]},
                "closedByPullRequestsReferences": {"nodes": list(prs)}}

    @staticmethod
    def pull(number, state="OPEN", draft=False, decision=None, merged_at=None, repo="lcguid/agent-skills"):
        return {"number": number, "state": state, "isDraft": draft, "reviewDecision": decision,
                "mergedAt": merged_at, "repository": {"nameWithOwner": repo}}

    def estimate(self, *args):
        """Claude's estimate command; return the finished process, so a test reads its refusal too."""
        return subprocess.run([sys.executable, "-I", CLI, "estimate", "--review", self.review, *args],
                              env=self.env, capture_output=True, text=True, timeout=30)

    def set_estimate(self, payload, token=None):
        return self.post(f"/api/tickets/estimate?t={self.claude if token is None else token}", payload)

    def test_each_ticket_shows_when_it_started_and_when_it_was_done_as_github_says(self):
        self.gh_answers(
            self.timed_issue(10),
            self.timed_issue(11, labels=["in-progress"], labeled=[("enhancement", "2026-12-27T03:00:00Z"),
                                                                  ("in-progress", "2026-12-27T04:01:31Z")]),
            self.timed_issue(12, state="CLOSED", closed_at="2026-12-27T05:04:28Z",
                             labeled=[("in-progress", "2026-12-27T04:02:05Z")],
                             prs=[self.pull(60, "CLOSED"), self.pull(62, "MERGED", merged_at="2026-12-27T05:04:26Z")]),
            self.timed_issue(13, state="CLOSED", closed_at="2026-12-27T06:00:00Z"))
        self.link_spec()
        shown = self.tickets_when(lambda t: t["list"] is not None)["list"]
        self.assertEqual([(t["number"], t["started"], t["done"]) for t in shown],
                         [(10, None, None), (11, "2026-12-27T04:01:31Z", None),
                          (12, "2026-12-27T04:02:05Z", "2026-12-27T05:04:26Z"),   # the merge, not the close
                          (13, None, "2026-12-27T06:00:00Z")])
        self.assertEqual([t["estimate"] for t in shown], [None] * 4)   # Claude has set none

    def test_the_last_time_a_ticket_got_the_in_progress_label_is_when_it_started(self):
        self.gh_answers(self.timed_issue(10, labeled=[("in-progress", "2026-12-20T10:00:00Z"),
                                                      ("in-progress", "2026-12-27T09:30:00Z")]))
        self.link_spec()
        shown = self.tickets_when(lambda t: t["list"] is not None)["list"]
        self.assertEqual(shown[0]["started"], "2026-12-27T09:30:00Z")

    def test_a_time_from_github_that_is_not_a_plain_utc_time_is_dropped(self):
        self.gh_answers(self.timed_issue(10, state="CLOSED", closed_at="<script>",
                                         labeled=[("in-progress", "yesterday"), ("in-progress", 5)]),
                        {**self.timed_issue(11), "timelineItems": "not a list"})
        self.link_spec()
        shown = self.tickets_when(lambda t: t["list"] is not None)["list"]
        self.assertEqual([(t["number"], t["started"], t["done"]) for t in shown], [(10, None, None), (11, None, None)])

    def test_claudes_estimate_command_sets_changes_and_clears_the_estimate_of_one_ticket(self):
        self.gh_answers(self.timed_issue(10), self.timed_issue(11))
        run("tickets", "--review", self.review, "--repo", "lcguid/agent-skills", "--spec", "9", env=self.env)
        self.tickets_when(lambda t: t["list"] is not None)
        out = self.estimate("--ticket", "10", "--at", "2030-01-01T10:00:00+01:00")
        self.assertEqual(out.returncode, 0, out.stderr)
        shown = {t["number"]: t for t in json.loads(out.stdout)["list"]}   # it prints the tickets
        self.assertEqual((shown[10]["estimate"], shown[11]["estimate"]), ("2030-01-01T09:00:00Z", None))
        ana = self.invite("Ana")
        self.assertEqual(self.tickets(ana)["list"][0]["estimate"], "2030-01-01T09:00:00Z")   # every reader sees it
        before = time.time()
        self.assertEqual(self.estimate("--ticket", "10", "--in", "1h30m").returncode, 0)
        at = self.tickets()["list"][0]["estimate"]
        seconds = calendar.timegm(time.strptime(at, "%Y-%m-%dT%H:%M:%SZ")) - before
        self.assertLess(abs(seconds - 5400), 60)
        self.assertEqual(self.estimate("--ticket", "10", "--clear").returncode, 0)
        self.assertIsNone(self.tickets()["list"][0]["estimate"])

    def test_an_estimate_stays_through_each_refresh_and_a_failed_one(self):
        self.gh_answers(self.timed_issue(10))
        self.link_spec()
        self.tickets_when(lambda t: t["list"] is not None)
        self.assertEqual(self.set_estimate({"repo": "lcguid/agent-skills", "ticket": 10,
                                            "at": "2030-01-01T09:00:00Z"})[0], 200)
        self.gh_fails()
        shown = self.tickets_when(lambda t: t["error"] is not None)
        self.assertEqual(shown["list"][0]["estimate"], "2030-01-01T09:00:00Z")

    def test_a_ticket_past_its_estimate_and_not_done_is_late(self):
        self.gh_answers(self.timed_issue(10), self.timed_issue(11), self.timed_issue(12),
                        self.timed_issue(13, state="CLOSED", closed_at="2026-12-27T06:00:00Z"))
        self.link_spec()
        self.tickets_when(lambda t: t["list"] is not None)
        for ticket, at in [(10, "2020-01-01T09:00:00Z"), (11, "2099-01-01T09:00:00Z"), (13, "2020-01-01T09:00:00Z")]:
            self.assertEqual(self.set_estimate({"repo": "lcguid/agent-skills", "ticket": ticket, "at": at})[0], 200)
        shown = self.tickets()["list"]
        self.assertEqual([(t["number"], t["late"]) for t in shown], [(10, True), (11, False), (12, False), (13, False)])

    def test_a_bad_estimate_is_refused_and_changes_nothing(self):
        self.gh_answers(self.timed_issue(10))
        self.link_spec()
        self.tickets_when(lambda t: t["list"] is not None)
        good = {"repo": "lcguid/agent-skills", "ticket": 10, "at": "2030-01-01T09:00:00Z"}
        for change in [{"at": "tomorrow"}, {"at": "2030-01-01T09:00:00"}, {"at": 5}, {"at": ""},
                       {"at": "0001-01-01T00:00:00+01:00"},
                       {"ticket": "10"}, {"ticket": 0}, {"ticket": True}, {"repo": "-x/y"}, {"repo": None}]:
            with self.subTest(change):
                status, body = self.set_estimate({**good, **change})
                self.assertEqual(status, 400)
                self.assertTrue(body)
        self.assertIsNone(self.tickets()["list"][0]["estimate"])
        self.assertIn("time", self.set_estimate({**good, "at": "tomorrow"})[1])

    def test_the_estimate_command_needs_a_linked_spec_issue_and_one_time(self):
        out = self.estimate("--ticket", "10", "--in", "2h")
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("Link the spec issue", out.stderr)
        self.link_spec()
        for args in [("--ticket", "10"), ("--ticket", "10", "--in", "soon"),
                     ("--ticket", "10", "--in", "2h", "--clear")]:
            with self.subTest(args):
                self.assertNotEqual(self.estimate(*args).returncode, 0)

    def test_only_claude_sets_an_estimate(self):
        self.gh_answers(self.timed_issue(10))
        self.link_spec()
        self.tickets_when(lambda t: t["list"] is not None)
        ana = self.invite("Ana")
        for token in [self.leader, ana]:
            status, body = self.set_estimate({"repo": "lcguid/agent-skills", "ticket": 10,
                                              "at": "2030-01-01T09:00:00Z"}, token=token)
            self.assertEqual(status, 403)
            self.assertIn("Only Claude", body)
        self.assertIsNone(self.tickets()["list"][0]["estimate"])
        self.assertIn("estimate_tickets", self.state(self.claude)["can"])
        self.assertNotIn("estimate_tickets", self.state(self.leader)["can"])

    def test_a_ticket_whose_pull_request_waits_for_the_leaders_approval_is_marked(self):
        self.gh_answers(self.timed_issue(10, prs=[self.pull(61)]),
                        self.timed_issue(11, prs=[self.pull(62, draft=True)]),
                        self.timed_issue(12, prs=[self.pull(63, decision="APPROVED")]),
                        self.timed_issue(13, prs=[self.pull(64, decision="REVIEW_REQUIRED")]),
                        self.timed_issue(14, state="CLOSED", prs=[self.pull(65, "MERGED", merged_at="2026-12-27T06:00:00Z")]),
                        self.timed_issue(15, prs=[self.pull(66, "CLOSED")]),
                        self.timed_issue(16, prs=[self.pull(67, repo="evil/../x")]),
                        self.timed_issue(17, prs=[{**self.pull(68), "number": "68"}]),
                        self.timed_issue(18, prs=[self.pull(69, decision="CHANGES_REQUESTED")]))
        self.link_spec()
        shown = self.tickets_when(lambda t: t["list"] is not None)["list"]
        pr_of = lambda t: t["needs_approval"] and {k: t["needs_approval"][k] for k in ("number", "url")}
        self.assertEqual([(t["number"], pr_of(t)) for t in shown], [
            (10, {"number": 61, "url": "https://github.com/lcguid/agent-skills/pull/61"}),
            (11, None), (12, None),
            (13, {"number": 64, "url": "https://github.com/lcguid/agent-skills/pull/64"}),
            (14, None), (15, None), (16, None), (17, None),
            (18, None)])   # changes requested: the pull request waits for its author, not for the leader

    # Claude's status in the top bar: Waiting for you (a reason, an optional link), Working, or none.

    def status_of(self, token=None):
        return self.workflow(token)["status"]

    def set_status(self, payload, token=None):
        return self.post(f"/api/status?t={self.claude if token is None else token}", payload)

    def status_command(self, *args):
        return subprocess.run([sys.executable, "-I", CLI, "status", "--review", self.review, *args],
                              env=self.env, capture_output=True, text=True, timeout=30)

    def test_a_new_review_has_no_status(self):
        self.assertIsNone(self.status_of())

    def test_claudes_status_command_sets_waiting_for_you_working_or_nothing_and_every_reader_sees_it(self):
        out = self.status_command("--waiting", "Approve PR #61", "--link", "https://github.com/lcguid/agent-skills/pull/61")
        self.assertEqual(out.returncode, 0, out.stderr)
        printed = json.loads(out.stdout)
        self.assertEqual((printed["kind"], printed["text"], printed["link"]),
                         ("waiting", "Approve PR #61", "https://github.com/lcguid/agent-skills/pull/61"))
        self.assertTrue(printed["at"].endswith("Z"))
        ana = self.invite("Ana")
        for token in [self.leader, self.claude, ana]:
            self.assertEqual(self.status_of(token), printed)
        out = self.status_command("--working", "Building #54 and #55")
        self.assertEqual(out.returncode, 0, out.stderr)
        shown = self.status_of()
        self.assertEqual((shown["kind"], shown["text"], "link" in shown), ("working", "Building #54 and #55", False))
        self.assertEqual(self.status_command("--waiting", "  Type /to-tickets 51  ").returncode, 0)
        self.assertEqual(self.status_of()["text"], "Type /to-tickets 51")
        out = self.status_command("--clear")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIsNone(self.status_of())
        self.assertIsNone(json.loads(self.status_command().stdout))   # without options it prints the status

    def test_a_bad_status_is_refused_and_changes_nothing(self):
        self.set_status({"kind": "working", "text": "Building #54"})
        before = self.status_of()
        for payload in [{"kind": "busy", "text": "x"}, {"kind": "waiting"}, {"kind": "waiting", "text": " "},
                        {"kind": "waiting", "text": "Two\nlines"}, {"kind": "waiting", "text": "x" * 301},
                        {"kind": "waiting", "text": "x", "link": "javascript:alert(1)"},
                        {"kind": "waiting", "text": "x", "link": "http://example.com"},
                        {"kind": "waiting", "text": "x", "link": "https://exa mple.com"},
                        {"kind": "waiting", "text": "x", "link": 5},
                        {"kind": "working", "text": "x", "link": "https://github.com/"}, {}]:
            with self.subTest(payload):
                status, body = self.set_status(payload)
                self.assertEqual(status, 400)
                self.assertTrue(body)
        self.assertEqual(self.status_of(), before)

    def test_the_status_still_changes_after_the_review_is_finished(self):
        self.publish_questions(self.question())
        self.assertEqual(self.finish_request()[0], 200)
        self.assertEqual(self.set_status({"kind": "waiting", "text": "Type /to-tickets 42"})[0], 200)
        self.assertEqual(self.status_of()["text"], "Type /to-tickets 42")

    def test_only_claude_sets_the_status(self):
        ana = self.invite("Ana")
        for token in [self.leader, ana]:
            status, body = self.set_status({"kind": "working", "text": "x"}, token=token)
            self.assertEqual(status, 403)
            self.assertIn("Only Claude", body)
        self.assertIsNone(self.status_of())
        self.assertIn("set_status", self.state(self.claude)["can"])
        self.assertNotIn("set_status", self.state(self.leader)["can"])

    # The end of a review: Claude's finish command writes the spec issue with gh, and the page shows the next step.

    SPEC = "## Problem Statement\n\nReports are hard to share.\n\n## User Stories\n\n1. As the leader, I want CSV.\n"

    def finish(self, *args, title="CSV export", repo="lcguid/agent-skills", body=None):
        """Claude's finish command; return the finished process, so a test reads its refusal too."""
        file = os.path.join(self.home, "spec.md")
        with open(file, "w") as f:
            f.write(self.SPEC if body is None else body)
        return subprocess.run([sys.executable, "-I", CLI, "finish", "--review", self.review, "--repo", repo,
                               "--title", title, "--body-file", file, *args],
                              env=self.env, capture_output=True, text=True, timeout=30)

    def gh_creates_issue(self, text="https://github.com/lcguid/agent-skills/issues/42\n"):
        """What the fake gh prints for `gh issue create`: the link of the new issue."""
        folder = os.path.join(self.home, "fake-gh")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "answer-issue"), "w") as f:
            f.write(text)

    def issue_calls(self):
        return [call for call in self.gh_calls() if call[:1] == ["issue"]]

    def issue_body(self):
        with open(os.path.join(self.home, "fake-gh", "body")) as f:
            return f.read()

    def finish_request(self, token=None, **fields):
        return self.post(f"/api/finish?t={self.claude if token is None else token}",
                         {"repo": "lcguid/agent-skills", "spec": 42, "title": "CSV export", **fields})

    def test_claudes_finish_command_writes_the_spec_issue_with_gh_and_the_issue_links_the_page(self):
        self.publish_stories()
        self.gh_creates_issue()
        done = self.finish()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.issue_calls(), [["issue", "create", "--repo=lcguid/agent-skills",
                                               "--title=CSV export", "--body-file", "-"]])
        body = self.issue_body()
        self.assertTrue(body.startswith(self.SPEC.rstrip()))
        self.assertIn(f"{self.base}/", body)          # the page, without a secret link
        self.assertIn("CSV export", body)
        for secret in [self.leader, self.claude]:
            self.assertNotIn(secret, body)
        shown = json.loads(done.stdout)
        self.assertEqual(shown["finished"]["spec"], 42)
        self.assertEqual(shown["finished"]["url"], "https://github.com/lcguid/agent-skills/issues/42")

    def test_after_finish_every_reader_sees_the_spec_issue_and_the_leader_sees_the_next_command(self):
        self.publish_stories()
        ana = self.invite("Ana")
        self.gh_creates_issue()
        self.assertEqual(self.finish().returncode, 0)
        for token in [self.leader, self.claude, ana]:
            flow = self.workflow(token)
            self.assertEqual((flow["finished"]["repo"], flow["finished"]["spec"], flow["finished"]["title"]),
                             ("lcguid/agent-skills", 42, "CSV export"))
            self.assertEqual((flow["step"], flow["next"], flow["preparing"]), ("spec", "tickets", False))
            self.assertEqual(flow["ready"]["command"], "/to-tickets 42")
            self.assertEqual((flow["tickets"]["linked"], flow["tickets"]["spec"]), (True, 42))

    def test_a_review_that_is_not_finished_says_so(self):
        self.assertIsNone(self.workflow()["finished"])
        self.assertFalse(self.state(self.leader)["finished"])

    def test_a_finished_review_takes_no_new_writes_and_no_new_round(self):
        cid = self.publish_round_with_a_comment()
        ana = self.invite("Ana")
        self.gh_creates_issue()
        self.assertEqual(self.finish().returncode, 0)
        for token in [self.leader, ana]:
            with self.subTest(token=token):
                status, body = self.post(f"/api/comments?t={token}", {"block": "us-1", "text": "Late."})
                self.assertEqual(status, 403)
                self.assertIn("finished", body)
                self.assertEqual(self.post(f"/api/comments/{cid}/replies?t={token}", {"text": "Late."})[0], 403)
        self.assertEqual(self.post(f"/api/comments/{cid}/replies?t={self.claude}", {"text": "Late."})[0], 403)
        self.assertEqual(self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": "csv"})[0], 403)
        self.assertEqual(self.vote(ana, "csv")[0], 403)
        self.assertEqual(self.mark_done(ana)[0], 403)
        status, body = self.post(f"/api/rounds?t={self.leader}", self.STORIES)
        self.assertEqual(status, 409)
        self.assertIn("finished", body)
        status, body = self.post(f"/api/submit?t={self.leader}", {"round": self.state(self.leader)["round"]})
        self.assertEqual(status, 409)
        self.assertEqual(self.state(self.leader)["round"], 1)
        self.assertEqual(self.set_round(self.leader, comments="closed")[0], 409)
        self.assertNotIn("comment", self.state(ana)["can"])
        self.assertTrue(self.state(ana)["finished"])

    def test_a_review_is_finished_once_and_a_second_finish_never_calls_gh(self):
        self.publish_stories()
        self.gh_creates_issue()
        self.assertEqual(self.finish().returncode, 0)
        again = self.finish()
        self.assertNotEqual(again.returncode, 0)
        self.assertIn("already finished", again.stderr)
        self.assertIn("https://github.com/lcguid/agent-skills/issues/42", again.stderr)
        self.assertEqual(len(self.issue_calls()), 1)
        self.assertEqual(self.finish_request(spec=43)[0], 409)
        self.assertEqual(self.workflow()["finished"]["spec"], 42)

    def test_finish_needs_a_published_round_and_then_never_calls_gh(self):
        self.gh_creates_issue()
        done = self.finish()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("round", done.stderr)
        self.assertEqual(self.issue_calls(), [])
        self.assertEqual(self.finish_request()[0], 409)
        self.assertIsNone(self.workflow()["finished"])

    def test_a_bad_repo_title_or_empty_body_is_refused_and_gh_is_never_called(self):
        self.publish_stories()
        self.gh_creates_issue()
        for fields in [{"repo": "-x/y"}, {"repo": "a/b;rm -rf x"}, {"title": ""}, {"title": "Two\nlines"},
                       {"title": "x" * 301}, {"body": "  \n"}]:
            with self.subTest(fields):
                done = self.finish(**fields)
                self.assertNotEqual(done.returncode, 0)
        self.assertEqual(self.issue_calls(), [])
        for fields in [{"repo": "a"}, {"spec": "42"}, {"spec": 0}, {"title": ""}, {"title": None}]:
            with self.subTest(fields):
                self.assertEqual(self.finish_request(**fields)[0], 400)
        self.assertIsNone(self.workflow()["finished"])

    def test_when_gh_fails_or_prints_no_issue_link_nothing_is_finished(self):
        self.publish_stories()
        done = self.finish()   # no answer: gh fails
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("gh", done.stderr)
        for text in ["Created, maybe.\n", "https://github.com/other/place/issues/42\n",
                     "https://github.com/lcguid/agent-skills/pull/42\n"]:
            with self.subTest(text):
                self.gh_creates_issue(text)
                self.assertNotEqual(self.finish().returncode, 0)
        self.assertIsNone(self.workflow()["finished"])

    def test_when_the_server_refuses_after_gh_made_the_issue_the_command_prints_its_link(self):
        self.publish_stories()
        self.gh_creates_issue()
        with open(os.path.join(self.home, "fake-gh", "sleep"), "w") as f:
            f.write("1")
        file = os.path.join(self.home, "spec.md")
        with open(file, "w") as f:
            f.write(self.SPEC)
        command = subprocess.Popen([sys.executable, "-I", CLI, "finish", "--review", self.review, "--repo",
                                    "lcguid/agent-skills", "--title", "CSV export", "--body-file", file],
                                   env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        end = time.monotonic() + 10
        while not self.issue_calls() and time.monotonic() < end:   # gh is now making the issue
            time.sleep(0.05)
        self.assertEqual(self.finish_request(spec=7)[0], 200)   # another finish wins the race
        _, err = command.communicate(timeout=30)
        self.assertNotEqual(command.returncode, 0)
        self.assertIn("The spec issue exists: https://github.com/lcguid/agent-skills/issues/42", err)
        self.assertEqual(self.workflow()["finished"]["spec"], 7)

    def test_only_claude_finishes_a_review(self):
        self.publish_stories()
        ana = self.invite("Ana")
        for token in [self.leader, ana]:
            status, body = self.finish_request(token=token)
            self.assertEqual(status, 403)
            self.assertIn("Only Claude", body)
        self.assertIsNone(self.workflow()["finished"])
        self.assertIn("finish", self.state(self.claude)["can"])
        self.assertNotIn("finish", self.state(self.leader)["can"])

    # Asks and clarifications: the leader asks Claude about one block, and Claude answers at once.

    def ask(self, text="Do refunds count in the month they happen?", block="us-1", token=None, **fields):
        return self.post(f"/api/asks?t={self.leader if token is None else token}", {"block": block, "text": text, **fields})

    def clarify(self, ask_id, text="Yes. A refund counts in the month it is paid back.", token=None):
        return self.post(f"/api/asks/{ask_id}/clarify?t={self.claude if token is None else token}", {"text": text})

    def clarify_command(self, *args):
        return json.loads(run("clarify", "--review", self.review, *args, env=self.env))

    def test_the_leader_asks_about_a_block_and_the_ask_is_a_thread_that_waits_for_claude(self):
        self.publish_stories()
        status, body = self.ask()
        self.assertEqual(status, 201, body)
        [ask] = self.comments(self.leader)
        self.assertEqual(ask["id"], json.loads(body)["id"])
        self.assertEqual((ask["kind"], ask["block"], ask["author"], ask["round"], ask["text"], ask["state"]),
                         ("ask", "us-1", "Leader", 1, "Do refunds count in the month they happen?", "waiting"))

    def test_an_ask_can_quote_a_part_of_its_block_and_a_quote_from_elsewhere_is_rejected(self):
        self.publish_stories()
        self.assertEqual(self.ask(quote="read in a browser")[0], 201)
        self.assertEqual(self.comments(self.leader)[0]["quote"], "read in a browser")
        status, body = self.ask(quote="not in the story")
        self.assertEqual(status, 400)
        self.assertIn("quote", body)
        self.assertEqual(self.ask(block="us-99")[0], 400)
        for text in ["", "  ", None]:
            self.assertEqual(self.ask(text=text)[0], 400)
        self.assertEqual(len(self.comments(self.leader)), 1)

    def test_an_ask_adds_one_ask_line_to_the_event_log_and_the_wait_command_returns_it(self):
        self.publish_stories()
        _, body = self.ask(quote="read in a browser")
        [event] = self.events(self.claude)
        self.assertEqual((event["type"], event["round"], event["ask"], event["block"], event["quote"], event["text"]),
                         ("ask", 1, json.loads(body)["id"], "us-1", "read in a browser",
                          "Do refunds count in the month they happen?"))
        woke = json.loads(self.wait("--after", "0").stdout)
        self.assertEqual((woke["type"], woke["ask"]), ("ask", json.loads(body)["id"]))

    def test_claudes_clarify_command_lists_the_waiting_asks_and_posts_a_clarification(self):
        self.publish_stories()
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "A plain comment."})
        first = json.loads(self.ask("Which browser?")[1])["id"]
        second = json.loads(self.ask("And phones?", block="stories")[1])["id"]
        listed = self.clarify_command()["asks"]
        self.assertEqual([(a["id"], a["block"], a["text"]) for a in listed],
                         [(first, "us-1", "Which browser?"), (second, "stories", "And phones?")])
        posted = self.clarify_command("--ask", first, "--text", "Any current browser.")
        self.assertEqual((posted["author"], posted["role"], posted["kind"], posted["text"]),
                         ("Claude", "claude", "clarification", "Any current browser."))
        self.assertEqual([a["id"] for a in self.clarify_command()["asks"]], [second])
        asked = next(c for c in self.comments(self.leader) if c["id"] == first)
        self.assertEqual(asked["state"], "answered")
        self.assertEqual([(r["kind"], r["text"]) for r in asked["replies"]], [("clarification", "Any current browser.")])

    def test_a_clarification_wakes_nobody(self):
        self.publish_stories()
        ask_id = json.loads(self.ask()[1])["id"]
        self.assertEqual(self.clarify(ask_id)[0], 201)
        self.assertEqual([e["type"] for e in self.events(self.claude)], ["ask"])

    def test_claude_answers_an_ask_only_with_a_clarification_and_clarifies_only_an_ask(self):
        self.publish_stories()
        ask_id = json.loads(self.ask()[1])["id"]
        _, body = self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "A plain comment."})
        status, said = self.post(f"/api/comments/{ask_id}/replies?t={self.claude}", {"text": "A plain reply."})
        self.assertEqual(status, 400)
        self.assertIn("clarify", said)
        self.assertEqual(self.clarify(json.loads(body)["id"])[0], 404)
        self.assertEqual(self.clarify("c999")[0], 404)
        self.assertEqual(self.clarify(ask_id, text=" ")[0], 400)
        self.assertEqual([c["replies"] for c in self.comments(self.leader)], [[], []])

    def test_the_leader_can_reply_in_the_thread_of_an_ask_and_it_waits_for_claude_again(self):
        self.publish_stories()
        ask_id = json.loads(self.ask()[1])["id"]
        self.clarify(ask_id)
        self.assertEqual(self.post(f"/api/comments/{ask_id}/replies?t={self.leader}", {"text": "And refunds of tax?"})[0], 201)
        self.assertEqual(self.comments(self.leader)[0]["state"], "waiting")
        self.assertEqual(self.clarify(ask_id, "Tax follows the refund.")[0], 201)
        self.assertEqual(self.comments(self.leader)[0]["state"], "answered")

    def test_only_the_leader_asks_and_only_claude_clarifies(self):
        self.publish_stories()
        ana = self.invite("Ana")
        for token in [self.claude, ana]:
            status, body = self.ask(token=token)
            self.assertEqual(status, 403)
            self.assertIn("Only the leader", body)
        ask_id = json.loads(self.ask()[1])["id"]
        for token in [self.leader, ana]:
            status, body = self.clarify(ask_id, token=token)
            self.assertEqual(status, 403)
            self.assertIn("Only Claude", body)
        self.assertEqual(self.comments(self.leader)[0]["replies"], [])
        self.assertIn("ask", self.state(self.leader)["can"])
        self.assertNotIn("ask", self.state(ana)["can"])
        self.assertIn("clarify", self.state(self.claude)["can"])
        self.assertNotIn("clarify", self.state(self.leader)["can"])

    def test_invited_people_see_the_asks_and_the_clarifications(self):
        self.publish_stories()
        ana = self.invite("Ana")
        ask_id = json.loads(self.ask()[1])["id"]
        self.clarify(ask_id)
        [seen] = self.comments(ana)
        self.assertEqual((seen["kind"], seen["state"], [r["kind"] for r in seen["replies"]]),
                         ("ask", "answered", ["clarification"]))

    def test_the_leader_asks_while_comments_are_closed_but_not_after_a_submit_or_a_finish(self):
        self.publish_stories()
        self.set_round(self.leader, comments="closed")
        self.assertEqual(self.ask()[0], 201)
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        status, body = self.ask()
        self.assertEqual(status, 403)
        self.assertIn("submitted", body)
        self.assertNotIn("ask", self.state(self.leader)["can"])
        self.publish_stories()
        self.assertEqual(self.finish_request()[0], 200)
        status, body = self.ask()
        self.assertEqual(status, 403)
        self.assertIn("finished", body)
        self.assertEqual([e["type"] for e in self.events(self.claude)], ["ask", "submit"])

    def test_claude_still_clarifies_an_ask_after_the_submit_but_not_after_the_finish(self):
        self.publish_stories()
        first = json.loads(self.ask("Which browser?")[1])["id"]
        second = json.loads(self.ask("And phones?")[1])["id"]
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual(self.clarify(first)[0], 201)
        self.assertEqual(self.finish_request()[0], 200)
        status, body = self.clarify(second)
        self.assertEqual(status, 409)
        self.assertIn("finished", body)

    def test_the_left_out_check_and_the_comment_statuses_skip_asks_and_clarifications(self):
        self.commented_round()
        ask_id = json.loads(self.ask()[1])["id"]
        self.clarify(ask_id)
        self.assertEqual(self.draft(covers=["c1"])[0], 200)
        self.assertEqual([p["comments"] for p in self.final()["left_out"]], [["c2"]])
        status, body = self.draft(covers=["c1", "c2", ask_id])
        self.assertEqual(status, 400)
        self.assertIn(ask_id, body)
        self.decide("l1", "dismissed")
        self.ask("A late ask, after the draft.")
        self.assertEqual(self.post(f"/api/submit?t={self.leader}", {"round": 1})[0], 201)
        statuses = {c["id"]: c.get("status") for c in self.comments(self.leader)}
        self.assertEqual((statuses["c1"], statuses["c2"]), ("included", "not_included"))
        self.assertEqual([statuses[c["id"]] for c in self.comments(self.leader) if c.get("kind") == "ask"], [None, None])

    # Show me: the leader asks Claude for a picture of a question card, and Claude adds a diagram under it.

    def show_me(self, choice="diagram", question="q-format", token=None):
        return self.post(f"/api/show-me?t={self.leader if token is None else token}",
                         {"question": question, "choice": choice})

    def attach(self, token=None, diagram=None, **fields):
        drawing = {"title": "The export, step by step", "caption": "Each box is one step.", "svg": self.SVG}
        return self.post(f"/api/pictures?t={self.claude if token is None else token}",
                         {"diagram": drawing if diagram is None else diagram, **fields})

    def pictures(self, token=None):
        status, body = self.get(f"/api/pictures?t={self.leader if token is None else token}")
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def show_me_command(self, *args):
        return json.loads(run("show-me", "--review", self.review, *args, env=self.env))

    def test_the_leader_asks_show_me_on_a_question_card_and_the_request_waits_for_claude(self):
        self.publish_questions()
        status, body = self.show_me()
        self.assertEqual(status, 201, body)
        [request] = self.pictures()["requests"]
        self.assertEqual(request["id"], json.loads(body)["id"])
        self.assertEqual((request["question"], request["choice"], request["author"], request["round"], request["state"]),
                         ("q-format", "diagram", "Leader", 1, "waiting"))
        self.assertEqual(self.pictures()["pictures"], [])

    def test_show_me_offers_a_diagram_one_mockup_or_three_mockup_options_and_nothing_else(self):
        self.publish_questions()
        for choice in ["diagram", "mockup", "options"]:
            self.assertEqual(self.show_me(choice)[0], 201, choice)
        for choice in ["video", "", None, ["diagram"]]:
            status, body = self.show_me(choice)
            self.assertEqual(status, 400, choice)
            self.assertIn("diagram, mockup or options", body)
        self.assertEqual([r["choice"] for r in self.pictures()["requests"]], ["diagram", "mockup", "options"])

    def test_show_me_names_a_question_card_of_the_latest_round(self):
        self.publish_questions(self.question(), {"id": "us-1", "type": "item", "text": "A story."})
        for question in ["us-1", "export", "q-none", None]:
            status, body = self.show_me(question=question)
            self.assertEqual(status, 400, question)
            self.assertIn("question card", body)
        self.assertEqual(self.pictures()["requests"], [])

    def test_show_me_adds_one_show_me_line_to_the_event_log_and_the_wait_command_returns_it(self):
        self.publish_questions()
        request = json.loads(self.show_me("options")[1])
        [event] = self.events(self.claude)
        self.assertEqual((event["type"], event["round"], event["request"], event["question"], event["choice"]),
                         ("show_me", 1, request["id"], "q-format", "options"))
        woke = json.loads(self.wait("--after", "0").stdout)
        self.assertEqual((woke["type"], woke["request"], woke["question"]), ("show_me", request["id"], "q-format"))

    def test_claudes_show_me_command_lists_the_waiting_requests_and_attaches_a_diagram_to_the_card(self):
        self.publish_questions(self.question(), self.question("q-zone", title="Which time zone ends the month?"))
        first = json.loads(self.show_me()[1])["id"]
        second = json.loads(self.show_me(question="q-zone")[1])["id"]
        listed = self.show_me_command()["requests"]
        self.assertEqual([(r["id"], r["question"], r["choice"]) for r in listed],
                         [(first, "q-format", "diagram"), (second, "q-zone", "diagram")])
        file = os.path.join(self.home, "diagram.json")
        with open(file, "w") as f:
            json.dump({"title": "The export, step by step", "mermaid": self.MERMAID}, f)
        attached = self.show_me_command("--request", first, "--file", file)
        self.assertEqual((attached["question"], attached["request"], attached["round"], attached["author"], attached["title"]),
                         ("q-format", first, 1, "Claude", "The export, step by step"))
        self.assertEqual([r["id"] for r in self.show_me_command()["requests"]], [second])
        seen = self.pictures()
        self.assertEqual([(r["id"], r["state"]) for r in seen["requests"]], [(first, "answered"), (second, "waiting")])
        [picture] = seen["pictures"]
        self.assertEqual((picture["id"], picture["question"]), (attached["id"], "q-format"))
        tags, texts = self.flat(picture["drawing"])
        self.assertEqual(tags[0]["tag"], "svg")
        self.assertIn("events.log", " ".join(texts))

    def test_claude_attaches_a_diagram_to_a_card_unasked(self):
        self.publish_questions()
        file = os.path.join(self.home, "diagram.json")
        with open(file, "w") as f:
            json.dump({"title": "Two parts", "svg": self.SVG}, f)
        attached = self.show_me_command("--question", "q-format", "--file", file)
        self.assertEqual((attached["question"], attached["request"]), ("q-format", None))
        [picture] = self.pictures()["pictures"]
        self.assertEqual(picture["title"], "Two parts")
        self.assertEqual(self.events(self.claude), [])   # a picture wakes nobody

    def test_an_attached_diagram_passes_the_same_svg_allowlist_as_a_diagram_block(self):
        self.publish_questions()
        bad = {"title": "Bad", "svg": '<svg viewBox="0 0 9 9" onload="window.pwned = 1"><script>x</script></svg>'}
        for diagram in [bad, {"title": "", "svg": self.SVG}, {"title": "Both", "svg": self.SVG, "mermaid": self.MERMAID},
                        {"title": "None"}, {"title": "Extra", "svg": self.SVG, "id": "d-x"}, "not a diagram"]:
            status, body = self.attach(diagram=diagram, question="q-format")
            self.assertEqual(status, 400, diagram)
        self.assertEqual(self.pictures()["pictures"], [])

    def test_a_diagram_answers_only_a_waiting_diagram_request_on_a_card_of_the_latest_round(self):
        self.publish_questions(self.question(), self.question("q-zone", title="Which time zone ends the month?"))
        diagram_request = json.loads(self.show_me()[1])["id"]
        mockup_request = json.loads(self.show_me("mockup")[1])["id"]
        status, body = self.attach(request=mockup_request)
        self.assertEqual(status, 409)
        self.assertIn("mockup", body)
        self.assertEqual(self.attach(request="s99")[0], 404)
        self.assertEqual(self.attach()[0], 400)   # neither a request nor a card
        self.assertEqual(self.attach(question="q-none")[0], 400)
        self.assertEqual(self.attach(request=diagram_request, question="q-zone")[0], 400)   # the request is on q-format
        self.assertEqual(self.attach(request=diagram_request)[0], 201)
        status, body = self.attach(request=diagram_request)
        self.assertEqual(status, 409)
        self.assertIn("already", body)
        self.assertEqual(len(self.pictures()["pictures"]), 1)
        self.assertEqual([r["state"] for r in self.pictures()["requests"]], ["answered", "waiting"])

    def test_only_the_leader_asks_show_me_and_only_claude_attaches_a_diagram(self):
        self.publish_questions()
        ana = self.invite("Ana")
        for token in [self.claude, ana]:
            status, body = self.show_me(token=token)
            self.assertEqual(status, 403)
            self.assertIn("Only the leader", body)
        for token in [self.leader, ana]:
            status, body = self.attach(token=token, question="q-format")
            self.assertEqual(status, 403)
            self.assertIn("Only Claude", body)
        self.assertEqual(self.pictures(), {"requests": [], "pictures": []})
        self.assertIn("show_me", self.state(self.leader)["can"])
        self.assertNotIn("show_me", self.state(ana)["can"])
        self.assertNotIn("show_me", self.state(self.claude)["can"])
        self.assertIn("attach_diagram", self.state(self.claude)["can"])
        self.assertNotIn("attach_diagram", self.state(self.leader)["can"])

    def test_invited_people_see_the_show_me_requests_and_the_diagrams(self):
        self.publish_questions()
        ana = self.invite("Ana")
        self.attach(request=json.loads(self.show_me()[1])["id"])
        seen = self.pictures(ana)
        self.assertEqual([r["state"] for r in seen["requests"]], ["answered"])
        self.assertEqual([p["title"] for p in seen["pictures"]], ["The export, step by step"])

    def test_the_leader_asks_show_me_while_comments_are_closed_but_not_after_a_submit_or_a_finish(self):
        self.publish_questions()
        self.set_round(self.leader, comments="closed")
        self.assertEqual(self.show_me()[0], 201)
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        status, body = self.show_me()
        self.assertEqual(status, 403)
        self.assertIn("submitted", body)
        self.assertNotIn("show_me", self.state(self.leader)["can"])
        self.publish_questions()
        self.assertEqual(self.finish_request()[0], 200)
        status, body = self.show_me()
        self.assertEqual(status, 403)
        self.assertIn("finished", body)
        self.assertEqual([e["type"] for e in self.events(self.claude)], ["show_me", "submit"])

    def test_claude_still_attaches_a_diagram_after_the_submit_but_not_after_the_finish(self):
        self.publish_questions()
        request = json.loads(self.show_me()[1])["id"]
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual(self.attach(request=request)[0], 201)
        [picture] = self.pictures()["pictures"]
        self.assertEqual((picture["round"], picture["after_submit"]), (1, True))   # the page shows it as new in round 2
        self.assertEqual(self.finish_request()[0], 200)
        status, body = self.attach(question="q-format")
        self.assertEqual(status, 409)
        self.assertIn("finished", body)

    def test_the_show_me_command_skips_a_request_whose_card_a_later_round_removed(self):
        self.publish_questions(self.question(), self.question("q-zone", title="Which time zone ends the month?"))
        self.show_me(question="q-zone")
        kept = json.loads(self.show_me()[1])["id"]
        self.publish_questions()   # round 2 has only q-format
        self.assertEqual([r["id"] for r in self.show_me_command()["requests"]], [kept])

    def test_a_diagram_stays_on_its_card_in_the_next_round_with_the_round_it_was_added_in(self):
        self.publish_questions()
        self.attach(question="q-format")
        self.publish_questions()
        [picture] = self.pictures()["pictures"]
        self.assertEqual((picture["question"], picture["round"]), ("q-format", 1))

    # Mockups: Claude answers Show me with one or three mockups. Each is one HTML file and an optional PNG
    # screenshot. The server serves a mockup only on its own route, in a locked frame (ADR-0008).

    MOCKUP_HTML = ("<!doctype html><title>Rail on the left</title><style>body{margin:0}</style>"
                   "<main><h1>Rail on the left</h1><button onclick=\"this.textContent='Clicked'\">Try it</button></main>")

    @staticmethod
    def png(width=4, height=3):
        """A real, tiny PNG image: grey pixels."""
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        rows = b"".join(b"\x00" + b"\x80" * width for _ in range(height))
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))

    def mockup(self, title="Rail on the left", html=None, screenshot=True, **fields):
        return {"title": title, "caption": "The threads sit in a rail on the left.",
                "html": self.MOCKUP_HTML if html is None else html,
                **({"screenshot": base64.b64encode(self.png() if screenshot is True else screenshot).decode()}
                   if screenshot else {}), **fields}

    def publish_mockups(self, *mockups, token=None, **target):
        return self.post(f"/api/pictures?t={self.claude if token is None else token}",
                         {**target, "mockups": list(mockups) or [self.mockup()]})

    def fetch(self, path, method="GET"):
        """Status, headers and raw body of one request, without a link unless the path holds one."""
        req = urllib.request.Request(self.base + path, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def mockup_files(self, folder, *mockups):
        """Write each mockup's HTML (and its screenshot) next to a mockups.json, as Claude does; return its path."""
        entries = []
        for n, (title, screenshot) in enumerate(mockups):
            html = os.path.join(folder, f"option-{n}.html")
            with open(html, "w", encoding="utf-8") as f:
                f.write(self.MOCKUP_HTML.replace("Rail on the left", title))
            entry = {"title": title, "html": f"option-{n}.html"}
            if screenshot:
                with open(os.path.join(folder, f"option-{n}.png"), "wb") as f:
                    f.write(self.png())
                entry["screenshot"] = f"option-{n}.png"
            entries.append(entry)
        file = os.path.join(folder, "mockups.json")
        with open(file, "w", encoding="utf-8") as f:
            json.dump({"mockups": entries}, f)
        return file

    def test_claude_publishes_a_mockup_with_a_screenshot_and_it_answers_the_request(self):
        self.publish_questions()
        request = json.loads(self.show_me("mockup")[1])["id"]
        status, body = self.publish_mockups(request=request)
        self.assertEqual(status, 201, body)
        seen = self.pictures()
        self.assertEqual([r["state"] for r in seen["requests"]], ["answered"])
        [picture] = seen["pictures"]
        self.assertEqual((picture["kind"], picture["question"], picture["request"], picture["round"], picture["author"]),
                         ("mockups", "q-format", request, 1, "Claude"))
        [shown] = picture["mockups"]
        self.assertEqual((shown["title"], shown["caption"]), ("Rail on the left", "The threads sit in a rail on the left."))
        self.assertRegex(shown["live"], r"^/mockups/[0-9a-f]{32}$")
        self.assertEqual(shown["screenshot"], shown["live"] + ".png")
        self.assertEqual(self.events(self.claude)[1:], [])   # the show_me line only: a mockup wakes nobody

    def test_the_mockup_route_serves_the_html_exactly_under_a_sandbox_policy_and_nothing_else(self):
        self.publish_questions()
        self.publish_mockups(question="q-format")
        [shown] = self.pictures()["pictures"][0]["mockups"]
        status, headers, body = self.fetch(shown["live"])
        self.assertEqual(status, 200)
        self.assertEqual(body.decode("utf-8"), self.MOCKUP_HTML)   # the stored file, and no review data
        self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
        policy = [part.strip() for part in headers["Content-Security-Policy"].split(";")]
        self.assertEqual(policy[0], "sandbox allow-scripts")   # scripts run, in an opaque origin
        for never in ["allow-same-origin", "allow-forms", "allow-top-navigation", "allow-popups", "allow-modals"]:
            self.assertNotIn(never, headers["Content-Security-Policy"])
        for rule in ["default-src 'none'", "connect-src 'none'", "form-action 'none'", "base-uri 'none'"]:
            self.assertIn(rule, policy)
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIsNone(headers["Set-Cookie"])
        self.assertIsNone(headers["Access-Control-Allow-Origin"])
        status, headers, body = self.fetch(shown["screenshot"])
        self.assertEqual((status, headers["Content-Type"], body), (200, "image/png", self.png()))
        self.assertTrue(headers["Content-Security-Policy"].startswith("sandbox"))

    def test_the_mockup_route_refuses_a_link_and_any_path_that_is_not_a_stored_mockup(self):
        self.publish_questions()
        self.publish_mockups(self.mockup(screenshot=False), question="q-format")
        [shown] = self.pictures()["pictures"][0]["mockups"]
        self.assertIsNone(shown["screenshot"])
        for path in [f"{shown['live']}?t={self.leader}", f"{shown['live']}?t={self.claude}", f"{shown['live']}?x=1",
                     shown["live"] + ".png", shown["live"] + ".json", shown["live"] + "/", "/mockups/" + "0" * 32,
                     "/mockups/../state.json", "/mockups/%2e%2e/state.json", "/mockups/", "/mockups/state.json",
                     f"/mockups/{shown['live'][9:].upper()}"]:
            status, headers, body = self.fetch(path)
            self.assertIn(status, (400, 404), path)
            self.assertNotIn(self.leader.encode(), body, path)
            self.assertNotIn(b"CSV export", body, path)
            self.assertIsNone(headers["Set-Cookie"], path)
        self.assertEqual(self.fetch(shown["live"], method="POST")[0], 403)   # a write needs a link, and this is none

    def test_claude_publishes_three_mockup_options_for_an_options_request_and_one_for_a_mockup_request(self):
        self.publish_questions()
        options = json.loads(self.show_me("options")[1])["id"]
        one = json.loads(self.show_me("mockup")[1])["id"]
        for count in [1, 2, 4]:
            status, body = self.publish_mockups(*[self.mockup(f"Option {n}") for n in range(count)], request=options)
            self.assertEqual(status, 400, count)
            self.assertIn("three", body)
        status, body = self.publish_mockups(self.mockup("A"), self.mockup("B"), request=one)
        self.assertEqual(status, 400)
        self.assertIn("one", body)
        status, body = self.publish_mockups(*[self.mockup(f"Option {n}") for n in "ABC"], request=options)
        self.assertEqual(status, 201, body)
        self.assertEqual([m["title"] for m in self.pictures()["pictures"][0]["mockups"]], ["Option A", "Option B", "Option C"])
        status, body = self.publish_mockups(*[self.mockup(f"Option {n}") for n in "ABC"], request=options)
        self.assertEqual(status, 409)
        self.assertIn("already", body)
        self.assertEqual([r["state"] for r in self.pictures()["requests"]], ["answered", "waiting"])

    def test_mockups_answer_only_a_mockup_request_and_a_card_takes_one_to_three_unasked(self):
        self.publish_questions()
        diagram = json.loads(self.show_me("diagram")[1])["id"]
        status, body = self.publish_mockups(request=diagram)
        self.assertEqual(status, 409)
        self.assertIn("diagram", body)
        self.assertEqual(self.publish_mockups(question="q-none")[0], 400)
        self.assertEqual(self.post(f"/api/pictures?t={self.claude}", {"question": "q-format", "mockups": []})[0], 400)
        self.assertEqual(self.publish_mockups(*[self.mockup(f"M{n}") for n in range(4)], question="q-format")[0], 400)
        self.assertEqual(self.post(f"/api/pictures?t={self.claude}", {"question": "q-format", "mockups": [self.mockup()],
                                                                       "diagram": {"title": "Both", "svg": self.SVG}})[0], 400)
        self.assertEqual(self.pictures()["pictures"], [])
        self.assertEqual(self.publish_mockups(self.mockup("A"), self.mockup("B"), question="q-format")[0], 201)

    def test_a_mockup_must_be_html_text_and_a_screenshot_must_be_a_png_within_their_size_limits(self):
        self.publish_questions()
        not_png = [b"GIF89a" + b"\x00" * 20, b"<svg onload=alert(1)>", b"\x89PNG\r\n\x1a\n", self.png()[:-12],
                   b"\x89PNG\r\n\x1a\n" + b"\x00" * 4 + b"tEXt" + self.png()[16:]]
        for screenshot in not_png:
            status, body = self.publish_mockups(self.mockup(screenshot=screenshot), question="q-format")
            self.assertEqual(status, 400, screenshot[:12])
            self.assertIn("PNG", body)
        for bad in [self.mockup(screenshot=False, html=""), self.mockup(screenshot=False, html=["<p>"]),
                    self.mockup(title=""), self.mockup(screenshot=False, extra="x"), "not a mockup",
                    {**self.mockup(screenshot=False), "screenshot": "not base64!"}]:
            status, body = self.publish_mockups(bad, question="q-format")
            self.assertEqual(status, 400, bad)
        status, body = self.publish_mockups(self.mockup(html="<p>" + "x" * 500_000), question="q-format")
        self.assertEqual(status, 400)
        self.assertIn("500000 bytes", body)
        big = self.png()[:-12] + b"\x00\x1e\x84\x80tEXt" + b"x" * 2_000_000 + b"\x00\x00\x00\x00" + self.png()[-12:]
        status, body = self.publish_mockups(self.mockup(screenshot=big), question="q-format")
        self.assertEqual(status, 400)
        self.assertIn("2000000 bytes", body)
        self.assertEqual(self.pictures()["pictures"], [])

    def test_a_request_body_larger_than_the_mockup_limit_is_refused_and_only_claude_may_send_a_large_one(self):
        self.publish_questions()
        payload = json.dumps({"question": "q-format", "mockups": [self.mockup(html="x" * 1_500_000)]}).encode()
        self.assertEqual(self.post_raw(f"/api/pictures?t={self.leader}", payload), 413)   # the usual 1 MB limit
        self.assertEqual(self.post_raw(f"/api/pictures?t={self.claude}", payload), 400)   # read, then refused as too big
        self.assertEqual(self.post_raw(f"/api/pictures?t={self.claude}", b"{}", length=20_000_000), 413)

    def test_only_claude_publishes_a_mockup(self):
        self.publish_questions()
        ana = self.invite("Ana")
        for token in [self.leader, ana]:
            status, body = self.publish_mockups(question="q-format", token=token)
            self.assertEqual(status, 403)
            self.assertIn("Only Claude", body)
        self.assertEqual(self.pictures()["pictures"], [])
        self.assertIn("publish_mockup", self.state(self.claude)["can"])
        self.assertNotIn("publish_mockup", self.state(self.leader)["can"])
        self.assertNotIn("publish_mockup", self.state(ana)["can"])

    def test_claude_still_publishes_a_mockup_after_the_submit_but_not_after_the_finish(self):
        self.publish_questions()
        request = json.loads(self.show_me("mockup")[1])["id"]
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual(self.publish_mockups(request=request)[0], 201)
        self.assertTrue(self.pictures()["pictures"][0]["after_submit"])
        self.assertEqual(self.finish_request()[0], 200)
        status, body = self.publish_mockups(question="q-format")
        self.assertEqual(status, 409)
        self.assertIn("finished", body)

    def test_claudes_show_me_command_publishes_mockups_with_and_without_a_screenshot(self):
        self.publish_questions()
        options = json.loads(self.show_me("options")[1])["id"]
        folder = tempfile.mkdtemp(dir=self.home)
        file = self.mockup_files(folder, ("Rail on the left", True), ("Rail on the right", False), ("No rail", True))
        published = self.show_me_command("--request", options, "--file", file)
        self.assertEqual((published["kind"], published["request"]), ("mockups", options))
        self.assertEqual([m["title"] for m in published["mockups"]], ["Rail on the left", "Rail on the right", "No rail"])
        self.assertEqual([m["screenshot"] is None for m in published["mockups"]], [False, True, False])
        status, _, body = self.fetch(published["mockups"][1]["live"])
        self.assertEqual((status, body.decode()), (200, self.MOCKUP_HTML.replace("Rail on the left", "Rail on the right")))
        self.assertEqual(self.show_me_command()["requests"], [])
        unasked = self.show_me_command("--question", "q-format", "--file", self.mockup_files(folder, ("Only one", False)))
        self.assertEqual((unasked["request"], len(unasked["mockups"])), (None, 1))

    # The leader dismisses a Show me request that still waits, for example a mockup that is no longer needed.

    def dismiss(self, request, token=None):
        return self.post(f"/api/show-me/{request}/dismiss?t={self.leader if token is None else token}", {})

    def test_the_leader_dismisses_a_waiting_request_and_claude_no_longer_sees_it(self):
        self.publish_questions()
        request = json.loads(self.show_me("options")[1])["id"]
        kept = json.loads(self.show_me("diagram")[1])["id"]
        status, body = self.dismiss(request)
        self.assertEqual(status, 200, body)
        self.assertEqual([(r["id"], r["state"]) for r in self.pictures()["requests"]],
                         [(request, "dismissed"), (kept, "waiting")])
        self.assertEqual([r["id"] for r in self.show_me_command()["requests"]], [kept])
        status, body = self.publish_mockups(*[self.mockup(n) for n in "ABC"], request=request)
        self.assertEqual(status, 409)
        self.assertIn("dismissed", body)
        self.assertEqual(self.dismiss(request)[0], 409)   # already dismissed
        self.assertEqual(self.dismiss("s99")[0], 404)

    def test_an_answered_request_cannot_be_dismissed_and_only_the_leader_dismisses(self):
        self.publish_questions()
        answered = json.loads(self.show_me()[1])["id"]
        self.attach(request=answered)
        status, body = self.dismiss(answered)
        self.assertEqual(status, 409)
        self.assertIn("answered", body)
        waiting = json.loads(self.show_me("mockup")[1])["id"]
        for token in [self.claude, self.invite("Ana")]:
            status, body = self.dismiss(waiting, token=token)
            self.assertEqual(status, 403)
            self.assertIn("Only the leader", body)
        self.assertEqual([r["state"] for r in self.pictures()["requests"]], ["answered", "waiting"])
        self.assertIn("dismiss_show_me", self.state(self.leader)["can"])
        self.assertNotIn("dismiss_show_me", self.state(self.claude)["can"])

    def test_the_leader_still_dismisses_a_waiting_request_after_the_submit_but_not_after_the_finish(self):
        self.publish_questions()
        first = json.loads(self.show_me("mockup")[1])["id"]
        second = json.loads(self.show_me("options")[1])["id"]
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.assertEqual(self.dismiss(first)[0], 200)   # Claude may still answer after the submit, so it may be stopped
        self.assertEqual(self.finish_request()[0], 200)
        status, body = self.dismiss(second)
        self.assertEqual(status, 409)
        self.assertIn("finished", body)

    def test_a_write_to_a_mockup_route_with_the_leaders_link_finds_nothing(self):
        self.publish_questions()
        self.publish_mockups(question="q-format")
        [shown] = self.pictures()["pictures"][0]["mockups"]
        before = self.pictures()
        status, _, body = self.fetch(f"{shown['live']}?t={self.leader}", method="POST")
        self.assertEqual(status, 404)
        self.assertNotIn(b"CSV export", body)
        self.assertEqual(self.pictures(), before)

    # Stages: the five stages of the work, each open, current or closed. Claude closes a stage with a result
    # and a focus line; Claude or the leader reopens it. A closed review takes no writes but stays readable.

    def stages(self, token=None):
        return self.workflow(token)["stages"]

    def close_stage(self, stage, result="lcguid/agent-skills#86", focus="The design of the stages.", token=None):
        return self.post(f"/api/stages/close?t={self.claude if token is None else token}",
                         {"stage": stage, "result": result, "focus": focus})

    def reopen_stage(self, stage, token=None):
        return self.post(f"/api/stages/reopen?t={self.leader if token is None else token}", {"stage": stage})

    def close_review(self, result="https://github.com/lcguid/agent-skills/pull/95", focus="Stages close.", token=None):
        return self.post(f"/api/review/close?t={self.claude if token is None else token}",
                         {"result": result, "focus": focus})

    def reopen_review(self, token=None):
        return self.post(f"/api/review/reopen?t={self.leader if token is None else token}", {})

    def stage_command(self, *args):
        return json.loads(run("stage", "--review", self.review, *args, env=self.env))

    def states_of(self, stages):
        return [(s["id"], s["state"]) for s in stages]

    def test_a_new_review_has_five_stages_and_the_first_one_is_current(self):
        self.assertEqual(self.states_of(self.stages()), [("grill", "current"), ("spec", "open"), ("tickets", "open"),
                                                         ("build", "open"), ("merge", "open")])
        self.assertEqual([s["name"] for s in self.stages()],
                         ["Grill with docs", "Spec issue", "Tickets", "Build", "Review & merge"])
        self.assertIsNone(self.workflow()["closed"])
        self.assertIsNone(self.state(self.leader)["closed"])

    def test_the_workflow_step_is_the_current_stage(self):
        self.set_workflow("review")
        self.assertEqual(self.states_of(self.stages())[-1], ("merge", "current"))
        self.set_workflow("tickets")
        self.assertEqual([s["state"] for s in self.stages()], ["open", "open", "current", "open", "open"])

    def test_claude_closes_a_stage_with_a_result_and_a_focus_and_every_reader_sees_it(self):
        status, body = self.close_stage("grill", "lcguid/agent-skills#86", "The design of stages and to-dos.")
        self.assertEqual(status, 200, body)
        ana = self.invite("Ana")
        for token in [self.leader, self.claude, ana]:
            grill = self.stages(token)[0]
            self.assertEqual((grill["state"], grill["result"], grill["url"], grill["focus"]),
                             ("closed", "lcguid/agent-skills#86", "https://github.com/lcguid/agent-skills/issues/86",
                              "The design of stages and to-dos."))
            self.assertRegex(grill["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_closing_the_current_stage_makes_the_next_open_stage_current(self):
        self.close_stage("spec")
        self.close_stage("grill")
        self.assertEqual([s["state"] for s in self.stages()], ["closed", "closed", "current", "open", "open"])
        self.assertEqual(self.workflow()["step"], "tickets")

    def test_a_result_is_an_https_link_or_an_issue_reference(self):
        self.assertEqual(self.close_stage("grill", "https://github.com/lcguid/agent-skills/pull/95")[0], 200)
        self.assertEqual(self.stages()[0]["url"], "https://github.com/lcguid/agent-skills/pull/95")
        for result in ["", "#86", "http://example.com", "javascript:alert(1)", "lcguid/agent-skills#x",
                       "https://a.b/" + "x" * 600, None, 86]:
            with self.subTest(result=result):
                status, body = self.close_stage("spec", result)
                self.assertEqual(status, 400, body)
        self.assertEqual(self.stages()[1]["state"], "current")   # not closed: the grill's close made it current

    def test_a_close_needs_a_known_stage_and_a_one_line_focus(self):
        for stage, focus in [("deploy", "A focus."), ("review", "A focus."), ("grill", ""), ("grill", "Two\nlines"),
                             ("grill", "x" * 301), ("grill", None)]:
            with self.subTest(stage=stage, focus=focus):
                self.assertEqual(self.close_stage(stage, focus=focus)[0], 400)
        self.assertEqual(self.stages()[0]["state"], "current")

    def test_claude_closes_a_closed_stage_again_to_correct_its_result(self):
        self.close_stage("grill", "lcguid/agent-skills#85")
        self.close_stage("grill", "lcguid/agent-skills#86")
        self.assertEqual(self.stages()[0]["result"], "lcguid/agent-skills#86")

    def test_the_leaders_reopen_wakes_claude_through_the_event_log(self):
        self.close_stage("grill")
        status, body = self.reopen_stage("grill")
        self.assertEqual(status, 200, body)
        self.assertEqual(self.stages()[0]["state"], "open")
        [event] = self.events(self.claude)
        self.assertEqual((event["type"], event["stage"]), ("reopen", "grill"))
        woke = self.wait("--after", "0")
        self.assertEqual(json.loads(woke.stdout)["stage"], "grill")

    def test_claudes_reopen_wakes_nobody(self):
        self.close_stage("grill")
        self.assertEqual(self.reopen_stage("grill", token=self.claude)[0], 200)
        self.assertEqual(self.stages()[0]["state"], "open")
        self.assertEqual(self.events(self.claude), [])

    def test_only_a_closed_stage_can_be_reopened(self):
        status, body = self.reopen_stage("spec")
        self.assertEqual(status, 409)
        self.assertIn("not closed", body)
        self.assertEqual(self.reopen_stage("deploy")[0], 400)
        self.assertEqual(self.events(self.claude), [])

    def test_the_workflow_cannot_move_to_a_closed_stage(self):
        self.close_stage("spec")
        status, body = self.set_workflow("spec")
        self.assertEqual(status, 409)
        self.assertIn("Reopen", body)
        self.reopen_stage("spec", token=self.claude)
        self.assertEqual(self.set_workflow("spec")[0], 200)

    def close_every_stage(self):
        for stage in ["grill", "spec", "tickets", "build"]:
            self.close_stage(stage)
        return self.close_stage("merge", "https://github.com/lcguid/agent-skills/pull/95", "The last ticket merged.")

    def test_closing_the_last_open_stage_closes_the_review_with_that_result(self):
        self.publish_stories()
        status, body = self.close_every_stage()
        self.assertEqual(status, 200, body)
        ana = self.invite("Ana")
        for token in [self.leader, self.claude, ana]:
            closed = self.state(token)["closed"]
            self.assertEqual((closed["result"], closed["url"], closed["focus"], closed["stage"]),
                             ("https://github.com/lcguid/agent-skills/pull/95",
                              "https://github.com/lcguid/agent-skills/pull/95", "The last ticket merged.", "merge"))
        self.assertEqual(self.workflow()["closed"]["stage"], "merge")
        self.assertNotIn("current", [s["state"] for s in self.stages()])

    def test_a_closed_review_refuses_comments_replies_picks_and_votes_but_allows_reads(self):
        cid = self.publish_round_with_a_comment()
        ana = self.invite("Ana")
        status, body = self.close_review()
        self.assertEqual(status, 200, body)
        self.assertEqual(self.try_to_write(self.leader, cid), (403, 403, 403))
        self.assertEqual(self.try_to_write(ana, cid)[:2], (403, 403))
        status, body = self.vote(ana, "csv")
        self.assertEqual(status, 403)
        self.assertIn("closed", body)
        self.assertEqual(self.post(f"/api/comments/{cid}/replies?t={self.claude}", {"text": "Late."})[0], 403)
        for token in [self.leader, self.claude, ana]:
            self.assertFalse({"comment", "reply", "pick", "vote"} & set(self.state(token)["can"]))
            self.assertEqual(len(self.comments(token)), 1)   # reading still works
            self.assertEqual(self.get(f"/?t={token}")[0], 200)
        self.assertEqual(self.answers(self.leader), [])

    def test_a_closed_review_takes_no_new_round_and_no_submit(self):
        self.publish_stories()
        self.close_review()
        status, body = self.post(f"/api/rounds?t={self.leader}", {"blocks": self.state(self.leader)["blocks"]})
        self.assertEqual(status, 409)
        self.assertIn("closed", body)
        self.assertEqual(self.post(f"/api/submit?t={self.leader}", {"round": 1})[0], 409)
        self.assertEqual(self.state(self.leader)["round"], 1)

    def test_claude_closes_the_review_with_a_result_and_a_focus(self):
        self.publish_stories()
        self.close_review("lcguid/agent-skills#86", "Spec #86 holds the design.")
        closed = self.state(self.invite("Ana"))["closed"]
        self.assertEqual((closed["result"], closed["url"], closed["focus"], closed["stage"]),
                         ("lcguid/agent-skills#86", "https://github.com/lcguid/agent-skills/issues/86",
                          "Spec #86 holds the design.", None))
        self.assertEqual(self.close_review("", "A focus.")[0], 400)
        self.assertEqual(self.close_review("lcguid/agent-skills#86", "")[0], 400)

    def test_the_leader_reopens_a_closed_review_and_people_write_again_and_claude_wakes(self):
        cid = self.publish_round_with_a_comment()
        self.close_review()
        status, body = self.reopen_review()
        self.assertEqual(status, 200, body)
        self.assertIsNone(self.state(self.leader)["closed"])
        self.assertEqual(self.try_to_write(self.leader, cid), (201, 201, 201))
        [event] = self.events(self.claude)
        self.assertEqual((event["type"], event["stage"]), ("reopen", None))
        self.assertEqual(self.reopen_review()[0], 409)   # it is open now

    def test_reopening_a_stage_reopens_the_review_that_its_close_closed(self):
        self.publish_stories()
        self.close_every_stage()
        self.reopen_stage("merge")
        self.assertIsNone(self.state(self.leader)["closed"])
        self.assertEqual(self.states_of(self.stages())[-1], ("merge", "current"))
        self.close_stage("merge")
        self.reopen_review()   # the banner's Reopen reopens the stage whose close closed the review
        self.assertIsNone(self.state(self.leader)["closed"])
        self.assertEqual(self.stages()[-1]["state"], "current")

    def test_a_second_close_of_the_last_stage_corrects_the_banner_too(self):
        self.publish_stories()
        self.close_every_stage()
        self.close_stage("merge", "lcguid/agent-skills#96", "The fix merged.")
        closed = self.state(self.leader)["closed"]
        self.assertEqual((closed["result"], closed["focus"], closed["stage"]),
                         ("lcguid/agent-skills#96", "The fix merged.", "merge"))

    def test_claude_closes_a_review_that_its_last_stage_closed_and_the_reopen_still_opens_that_stage(self):
        self.publish_stories()
        self.close_every_stage()
        self.close_review("lcguid/agent-skills#86", "Spec #86 holds it all.")
        self.assertEqual(self.state(self.leader)["closed"]["stage"], "merge")
        self.reopen_review()
        self.assertEqual(self.states_of(self.stages())[-1], ("merge", "current"))
        self.assertEqual(self.set_workflow("review")[0], 200)

    def test_a_close_that_moves_the_step_ends_the_command_ready_for_the_step_before(self):
        self.ready("/to-spec")
        self.close_stage("grill")
        flow = self.workflow()
        self.assertEqual((flow["step"], flow["ready"], flow["preparing"], flow["checklist"]), ("spec", None, False, []))

    def test_the_stage_permissions_are_in_the_can_list(self):
        ana = self.invite("Ana")
        self.assertTrue({"close_stage", "close_review", "reopen"} <= set(self.state(self.claude)["can"]))
        self.assertIn("reopen", self.state(self.leader)["can"])
        self.assertFalse({"close_stage", "close_review"} & set(self.state(self.leader)["can"]))
        self.assertFalse({"close_stage", "close_review", "reopen"} & set(self.state(ana)["can"]))

    def test_claudes_stage_command_closes_reopens_and_prints_the_stages(self):
        shown = self.stage_command("--close", "grill", "--result", "lcguid/agent-skills#86", "--focus", "The design.")
        self.assertEqual((shown["stages"][0]["state"], shown["stages"][0]["result"]), ("closed", "lcguid/agent-skills#86"))
        self.assertEqual(shown["stages"][1]["state"], "current")
        shown = self.stage_command("--reopen", "grill")
        self.assertEqual(shown["stages"][0]["state"], "open")
        self.assertEqual(self.events(self.claude), [])   # Claude's own reopen wakes nobody
        self.assertEqual(self.stage_command()["closed"], None)   # without options it prints the stages
        refused = subprocess.run([sys.executable, "-I", CLI, "stage", "--review", self.review, "--close", "grill"],
                                 env=self.env, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("--result", refused.stderr)

    def test_claudes_close_review_and_reopen_review_commands(self):
        self.publish_stories()
        shown = self.stage_command("--close-review", "--result", "lcguid/agent-skills#86", "--focus", "Done.")
        self.assertEqual(shown["closed"]["url"], "https://github.com/lcguid/agent-skills/issues/86")
        self.assertEqual(self.state(self.leader)["closed"]["focus"], "Done.")
        shown = self.stage_command("--reopen-review")
        self.assertIsNone(shown["closed"])

    # The GitHub check: on each ticket refresh, the server compares the current stage with what GitHub
    # shows. A mismatch is a warning on the page and one line in the event log, until it clears.

    def gh_spec(self, spec_state, *nodes):
        """What the fake gh prints from now on: the spec issue in this state, with these sub-issues."""
        self.gh_answers(raw=json.dumps({"data": {"repository": {"issue": {
            "state": spec_state, "subIssues": {"nodes": list(nodes)}}}}}))

    def warning(self, token=None):
        return self.workflow(token)["warning"]

    def warning_when(self, check, timeout=10):
        end = time.monotonic() + timeout
        while True:
            shown = self.warning()
            if check(shown):
                return shown
            if time.monotonic() > end:
                self.fail(f"the warning never reached the expected state: {shown}")
            time.sleep(0.05)

    def mismatches(self):
        return [e for e in self.events(self.claude) if e["type"] == "mismatch"]

    def every_ticket_done(self):
        self.gh_spec("OPEN", self.sub_issue(10, "Tracer bullet", state="CLOSED", prs=["MERGED"]),
                     self.sub_issue(11, "Not needed", state="CLOSED"))

    def test_a_new_review_has_no_warning_and_no_spec_issue_means_no_check(self):
        self.assertIsNone(self.warning())
        self.set_workflow("build")
        time.sleep(0.5)   # a few timer ticks
        self.assertIsNone(self.warning())
        self.assertEqual(self.mismatches(), [])

    def test_every_ticket_done_while_the_stage_says_build_shows_a_warning_and_writes_one_event(self):
        self.set_workflow("build")
        self.every_ticket_done()
        self.link_spec(86)
        shown = self.warning_when(lambda w: w is not None)
        self.assertEqual((shown["stage"], shown["name"], shown["fact"], shown["url"]),
                         ("build", "Build", "all_done", "https://github.com/lcguid/agent-skills/issues/86"))
        self.assertEqual(shown["text"], "All 2 tickets of lcguid/agent-skills#86 are done, but the stage is still Build.")
        self.assertRegex(shown["since"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        for token in [self.claude, self.invite("Ana")]:
            self.assertEqual(self.warning(token), shown)
        time.sleep(0.6)   # several more refreshes find the same mismatch
        [event] = self.mismatches()
        self.assertEqual((event["stage"], event["fact"], event["text"], event["url"]),
                         ("build", "all_done", shown["text"], shown["url"]))
        woke = self.wait("--after", "0")   # the line wakes Claude, with no Claude turn before it
        self.assertEqual(json.loads(woke.stdout)["type"], "mismatch")

    def test_the_warning_clears_at_once_when_the_stage_moves_and_writes_no_new_event(self):
        self.set_workflow("build")
        self.every_ticket_done()
        self.link_spec(86)
        self.warning_when(lambda w: w is not None)
        self.close_stage("build", "lcguid/agent-skills#86", "Every ticket is built.")
        self.assertIsNone(self.warning())   # merge is current now, and that matches GitHub
        time.sleep(0.6)
        self.assertIsNone(self.warning())
        self.assertEqual(len(self.mismatches()), 1)

    def test_a_mismatch_that_cleared_and_comes_back_writes_a_new_event(self):
        self.set_workflow("build")
        self.every_ticket_done()
        self.link_spec(86)
        self.warning_when(lambda w: w is not None)
        self.gh_spec("OPEN", self.sub_issue(10, "Tracer bullet", state="CLOSED", prs=["MERGED"]),
                     self.sub_issue(12, "One more", labels=["in-progress"]))   # GitHub changes: a ticket is not done
        self.warning_when(lambda w: w is None)
        time.sleep(0.3)   # the refresh records that the mismatch cleared
        self.every_ticket_done()
        self.warning_when(lambda w: w is not None)
        self.assertEqual(len(self.mismatches()), 2)

    def test_a_merged_pull_request_while_the_stage_says_tickets_is_a_mismatch(self):
        self.set_workflow("tickets")
        self.gh_spec("OPEN", self.sub_issue(10, "Tracer bullet", state="CLOSED", prs=["MERGED"]),
                     self.sub_issue(11, "Comments", prs=["OPEN"]))
        self.link_spec(86)
        shown = self.warning_when(lambda w: w is not None)
        self.assertEqual((shown["stage"], shown["fact"]), ("tickets", "pr_merged"))
        self.assertEqual(shown["text"], "Ticket #10 of lcguid/agent-skills#86 has a merged pull request, "
                                        "but the stage is still Tickets.")
        self.set_workflow("build")   # a step that matches GitHub clears it
        self.assertIsNone(self.warning())

    def test_a_closed_spec_issue_while_a_stage_is_still_open_is_a_mismatch(self):
        self.set_workflow("review")
        self.every_ticket_done()   # merge after every ticket is done: that matches
        self.link_spec(86)
        self.tickets_when(lambda t: t["list"] is not None)
        time.sleep(0.3)
        self.assertIsNone(self.warning())
        self.gh_spec("CLOSED", self.sub_issue(10, "Tracer bullet", state="CLOSED", prs=["MERGED"]))
        shown = self.warning_when(lambda w: w is not None)
        self.assertEqual((shown["stage"], shown["fact"]), ("merge", "spec_closed"))
        self.assertEqual(shown["text"], "The spec issue lcguid/agent-skills#86 is closed, "
                                        "but the stage is still Review & merge.")

    def test_a_stage_that_matches_github_or_is_ahead_of_it_shows_no_warning(self):
        self.set_workflow("build")
        self.gh_spec("OPEN", self.sub_issue(10, "Tracer bullet", state="CLOSED", prs=["MERGED"]),
                     self.sub_issue(11, "Comments", prs=["OPEN"]))
        self.link_spec(86)
        self.tickets_when(lambda t: t["list"] is not None)
        time.sleep(0.3)
        self.assertIsNone(self.warning())
        self.set_workflow("tickets")   # behind: a merged PR says the build started
        self.warning_when(lambda w: w is not None)
        self.set_workflow("review")    # ahead of GitHub: Claude may know more than GitHub, so no warning
        self.assertIsNone(self.warning())
        self.gh_spec("OPEN")           # a spec issue with no tickets yet proves nothing
        self.set_workflow("grill")
        time.sleep(0.5)
        self.assertIsNone(self.warning())
        self.assertEqual(len(self.mismatches()), 1)

    def test_a_closed_review_shows_no_warning(self):
        self.publish_stories()
        self.set_workflow("build")
        self.every_ticket_done()
        self.link_spec(86)
        self.warning_when(lambda w: w is not None)
        self.close_review("lcguid/agent-skills#86", "Stopped early.")
        self.assertIsNone(self.warning())

    def test_the_check_reads_the_spec_issue_state_in_the_same_gh_query_and_adds_no_gh_call(self):
        self.set_workflow("build")
        self.every_ticket_done()
        self.link_spec(86)
        self.warning_when(lambda w: w is not None)
        time.sleep(0.5)
        calls = self.gh_calls()
        self.assertEqual({json.dumps(c) for c in calls}, {json.dumps(calls[0])})   # every call is the one refresh
        query = next(a for a in calls[0] if a.startswith("query="))
        self.assertRegex(query, r"issue\(number: \$number\) \{\s*state\b")

    def test_a_failed_refresh_keeps_the_warning_and_writes_no_new_event(self):
        self.set_workflow("build")
        self.every_ticket_done()
        self.link_spec(86)
        shown = self.warning_when(lambda w: w is not None)
        self.gh_fails()
        self.tickets_when(lambda t: t["error"] is not None)
        self.assertEqual(self.warning(), shown)
        self.assertEqual(len(self.mismatches()), 1)

    def test_a_closed_spec_issue_wakes_claude_once_while_claude_closes_the_open_stages_one_by_one(self):
        self.publish_stories()
        self.set_workflow("build")
        self.gh_spec("CLOSED", self.sub_issue(10, "Tracer bullet", state="CLOSED", prs=["MERGED"]))
        self.link_spec(86)
        self.assertEqual(self.warning_when(lambda w: w is not None)["stage"], "build")
        self.close_stage("build")
        self.assertEqual(self.warning()["stage"], "merge")   # the same mismatch: the spec issue is still closed
        for stage in ["grill", "spec", "tickets"]:
            self.close_stage(stage)
        time.sleep(0.6)
        self.assertEqual(len(self.mismatches()), 1)
        self.close_stage("merge")   # the last open stage
        self.assertIsNone(self.warning())

    def test_a_reopen_right_after_the_stage_moved_is_a_new_mismatch_with_a_new_event(self):
        self.set_workflow("build")
        self.every_ticket_done()
        self.link_spec(86)
        first = self.warning_when(lambda w: w is not None)
        self.close_stage("build")
        self.reopen_stage("build", token=self.claude)
        self.set_workflow("build")   # before the next refresh: the mismatch cleared, and now it is back
        self.warning_when(lambda w: w is not None and len(self.mismatches()) == 2)
        self.assertEqual(self.warning()["stage"], first["stage"])

    def test_a_ticket_in_another_repository_is_named_with_its_repository(self):
        self.set_workflow("tickets")
        self.gh_spec("OPEN", self.sub_issue(3, "Elsewhere", state="CLOSED", prs=["MERGED"], repo="other/place"),
                     self.sub_issue(11, "Comments"))
        self.link_spec(86)
        self.assertEqual(self.warning_when(lambda w: w is not None)["text"],
                         "Ticket other/place#3 of lcguid/agent-skills#86 has a merged pull request, "
                         "but the stage is still Tickets.")

    def test_claudes_stage_command_prints_the_warning(self):
        self.set_workflow("build")
        self.every_ticket_done()
        self.link_spec(86)
        shown = self.warning_when(lambda w: w is not None)
        self.assertEqual(self.stage_command()["warning"], shown)
        self.assertIsNone(self.stage_command("--close", "build", "--result", "lcguid/agent-skills#86",
                                             "--focus", "Every ticket is built.")["warning"])
    # To-dos: what waits for the leader on the Now tab. The server finds some from facts it already has
    # (open question cards, a ready command, a pull request that waits for approval); Claude adds the rest.

    def todos(self, token=None):
        status, body = self.get(f"/api/todos?t={self.leader if token is None else token}")
        self.assertEqual(status, 200, body)
        return json.loads(body)["todos"]

    def add_todo(self, text="Answer in the terminal: is the export daily?", token=None, **fields):
        return self.post(f"/api/todos?t={self.claude if token is None else token}", {"text": text, **fields})

    def clear_todo(self, todo_id, token=None):
        return self.post(f"/api/todos/{todo_id}/clear?t={self.claude if token is None else token}", {})

    def tick_todo(self, todo_id, token=None):
        return self.post(f"/api/todos/{todo_id}/tick?t={self.leader if token is None else token}", {})

    def todo_command(self, *args):
        return json.loads(run("todo", "--review", self.review, *args, env=self.env))

    def test_a_new_review_has_no_to_dos(self):
        self.assertEqual(self.todos(), [])

    def test_open_question_cards_are_one_found_to_do_that_leaves_when_every_card_has_a_pick(self):
        self.publish_questions(self.question("q-format"), self.question("q-size"))
        [todo] = self.todos()
        self.assertEqual((todo["kind"], todo["found"], todo["text"], todo["questions"]),
                         ("question", True, "Pick on 2 question cards in Review", ["q-format", "q-size"]))
        self.post(f"/api/answers?t={self.leader}", {"question": "q-format", "option": "csv"})
        [todo] = self.todos()
        self.assertEqual((todo["text"], todo["questions"]), ("Pick on 1 question card in Review", ["q-size"]))
        self.post(f"/api/answers?t={self.leader}", {"question": "q-size", "option": "xlsx"})
        self.assertEqual(self.todos(), [])

    def test_open_question_cards_are_no_to_do_when_the_leader_cannot_pick(self):
        self.publish_questions()
        self.assertEqual(self.post(f"/api/submit?t={self.leader}", {"round": 1})[0], 201)
        self.assertEqual(self.todos(), [])   # submitted: the leader picks again in the next round
        self.publish_questions()
        self.assertEqual(len(self.todos()), 1)
        self.close_review()
        self.assertEqual(self.todos(), [])   # a closed review takes no picks

    def test_a_ready_command_is_a_found_to_do_that_leaves_when_the_step_moves(self):
        self.ready("/to-spec", note="The design is clear.")
        [todo] = self.todos()
        self.assertEqual((todo["kind"], todo["found"], todo["text"], todo["command"]),
                         ("command", True, "Type /to-spec in the terminal", "/to-spec"))
        self.set_workflow("spec")
        self.assertEqual(self.todos(), [])

    def test_a_pull_request_that_waits_for_approval_is_a_found_to_do_until_github_says_otherwise(self):
        self.gh_answers(self.timed_issue(10, prs=[self.pull(61)]),
                        self.timed_issue(12, prs=[self.pull(63, decision="APPROVED")]))
        self.link_spec()
        self.tickets_when(lambda t: t["list"] is not None)
        [todo] = self.todos()
        self.assertEqual((todo["kind"], todo["found"], todo["text"], todo["link"]),
                         ("signoff", True, "Sign off PR #61: Ticket 10",
                          "https://github.com/lcguid/agent-skills/pull/61"))
        self.gh_answers(self.timed_issue(10, prs=[self.pull(61, decision="APPROVED")]))
        self.tickets_when(lambda t: len(t["list"]) == 1)
        self.assertEqual(self.todos(), [])

    def test_a_found_to_do_cannot_be_ticked_or_cleared(self):
        self.ready("/to-spec")
        [todo] = self.todos()
        self.assertEqual(self.tick_todo(todo["id"])[0], 404)
        self.assertEqual(self.clear_todo(todo["id"])[0], 404)
        self.assertEqual(len(self.todos()), 1)

    def test_claude_adds_a_to_do_with_a_kind_a_link_or_a_command(self):
        status, body = self.add_todo("Approve PR #77: the note box gets Save", kind="approve",
                                     link="https://github.com/lcguid/agent-skills/pull/77")
        self.assertEqual(status, 201, body)
        self.add_todo("Type /to-tickets 81 in the terminal", kind="command", command="/to-tickets 81")
        self.add_todo("Answer in the terminal: is the export daily?")
        shown = self.todos()
        self.assertEqual([(t["kind"], t["found"], t["text"], t.get("link"), t.get("command")) for t in shown], [
            ("approve", False, "Approve PR #77: the note box gets Save", "https://github.com/lcguid/agent-skills/pull/77", None),
            ("command", False, "Type /to-tickets 81 in the terminal", None, "/to-tickets 81"),
            ("answer", False, "Answer in the terminal: is the export daily?", None, None)])
        self.assertEqual(len({t["id"] for t in shown}), 3)
        self.assertEqual(self.todos(self.claude), shown)

    def test_an_added_to_do_that_is_not_usable_is_refused(self):
        for fields in [{"text": ""}, {"text": "two\nlines"}, {"text": "x" * 301}, {"kind": "dance"},
                       {"kind": "approve"}, {"kind": "approve", "link": "http://example.com"},
                       {"kind": "command"}, {"kind": "command", "command": ""},
                       {"link": "javascript:alert(1)"}, {"command": "/to-spec"},
                       {"kind": "command", "command": "/to-spec", "link": "https://example.com"}]:
            with self.subTest(fields):
                status, body = self.post(f"/api/todos?t={self.claude}",
                                         {"text": "A to-do.", **fields})
                self.assertEqual(status, 400, body)
        self.assertEqual(self.todos(), [])

    def test_the_leaders_tick_ends_an_added_to_do_and_wakes_claude(self):
        todo = json.loads(self.add_todo("Answer in the terminal: is the export daily?")[1])
        self.assertEqual(self.events(self.claude), [])
        self.assertEqual(self.tick_todo(todo["id"])[0], 200)
        self.assertEqual(self.todos(), [])
        [event] = self.events(self.claude)
        self.assertEqual((event["type"], event["todo"], event["text"]),
                         ("todo_done", todo["id"], "Answer in the terminal: is the export daily?"))
        self.assertEqual(self.tick_todo(todo["id"])[0], 404)   # a tick counts once
        self.assertEqual(len(self.events(self.claude)), 1)

    def test_claudes_clear_ends_an_added_to_do_and_wakes_nobody(self):
        todo = json.loads(self.add_todo()[1])
        self.assertEqual(self.clear_todo(todo["id"])[0], 200)
        self.assertEqual((self.todos(), self.events(self.claude)), ([], []))

    def test_a_new_to_do_never_takes_the_id_of_one_that_ended(self):
        first = json.loads(self.add_todo("First.")[1])["id"]
        self.clear_todo(first)
        self.assertNotEqual(json.loads(self.add_todo("Second.")[1])["id"], first)

    def test_to_dos_are_added_and_ticked_on_a_closed_review(self):
        self.close_review()
        todo = json.loads(self.add_todo("Approve PR #95", kind="approve",
                                        link="https://github.com/lcguid/agent-skills/pull/95")[1])
        self.assertEqual(self.tick_todo(todo["id"])[0], 200)

    def test_only_the_leader_and_claude_read_the_to_dos(self):
        ana = self.invite("Ana")
        status, _ = self.get(f"/api/todos?t={ana}")
        self.assertEqual(status, 403)
        self.assertIn("read_todos", self.state(self.leader)["can"])
        self.assertNotIn("read_todos", self.state(ana)["can"])

    def test_the_to_do_permissions_are_in_the_can_list(self):
        self.assertTrue({"add_todo", "clear_todo"} <= set(self.state(self.claude)["can"]))
        self.assertNotIn("tick_todo", self.state(self.claude)["can"])
        self.assertIn("tick_todo", self.state(self.leader)["can"])
        self.assertFalse({"add_todo", "clear_todo"} & set(self.state(self.leader)["can"]))

    def test_claudes_todo_command_adds_lists_and_clears_to_dos(self):
        shown = self.todo_command("--add", "Approve PR #77", "--kind", "approve",
                                  "--link", "https://github.com/lcguid/agent-skills/pull/77")
        [todo] = shown["todos"]
        self.assertEqual((todo["kind"], todo["text"]), ("approve", "Approve PR #77"))
        shown = self.todo_command("--add", "Type /to-tickets 81", "--kind", "command", "--command", "/to-tickets 81")
        self.assertEqual(shown["todos"][1]["command"], "/to-tickets 81")
        self.assertEqual(self.todo_command()["todos"], shown["todos"])   # without options it lists them
        shown = self.todo_command("--clear", todo["id"])
        self.assertEqual([t["text"] for t in shown["todos"]], ["Type /to-tickets 81"])
        refused = subprocess.run([sys.executable, "-I", CLI, "todo", "--review", self.review, "--command", "/x"],
                                 env=self.env, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("--add", refused.stderr)

    def test_the_wait_command_returns_the_leaders_tick(self):
        todo = json.loads(self.add_todo()[1])
        self.tick_todo(todo["id"])
        self.assertEqual(json.loads(self.wait("--after", "0").stdout)["type"], "todo_done")

    # The flow diagram colours a stage by its close, not by its place in the flow.

    def test_the_flow_diagram_marks_closed_stages_as_done_and_open_ones_before_the_step_as_still_to_come(self):
        self.close_stage("grill")
        self.close_stage("build")   # closed ahead of the step: still green
        self.set_workflow("tickets")   # the spec stage is passed but not closed
        tags, _ = self.flat(self.workflow()["drawing"])
        marked = {}
        for group in tags:
            if group["tag"] == "g" and group["children"] and not isinstance(group["children"][0], str) \
                    and group["children"][0]["tag"] == "rect":
                words = "".join(c for t in group["children"][1:] for c in t["children"])
                marked[words] = group["children"][0]["attrs"]["class"]
        self.assertEqual(marked, {"Grill with docs": "service", "Spec issue": "box", "Tickets": "accent",
                                  "Build": "service", "Review & merge": "box"})
        self.assertEqual(self.workflow()["legend"],
                         "Green: a closed stage. Blue, with a thick border: the current step. Grey: open.")

    def test_the_flow_diagram_of_a_review_whose_every_stage_closed_has_no_current_step(self):
        self.close_every_stage()
        tags, texts = self.flat(self.workflow()["drawing"])
        classes = [t["attrs"].get("class") for t in tags if t["tag"] == "rect"]
        self.assertEqual(classes, ["service"] * 5)
        self.assertNotIn("You are here", texts)

        # The permission matrix: every role and every action that exists, allow and deny.
    # A refused request gets 403 and changes nothing that the leader can see.

    ROLES = ["leader", "claude", "invited", "revoked", "wrong link", "no link"]
    ALLOWED = {   # action -> the roles that may do it; every other role is refused
        "open the page": {"leader", "claude", "invited"},
        "read the round": {"leader", "claude", "invited"},
        "read comments": {"leader", "claude", "invited"},
        "read answers": {"leader", "claude", "invited"},
        "read the notes on picks": {"leader", "claude", "invited"},
        "comment": {"leader", "invited"},
        "reply": {"leader", "claude", "invited"},
        "read the event log": {"leader", "claude"},
        "publish a round": {"leader"},
        "list invites": {"leader"},
        "invite": {"leader"},
        "revoke an invite": {"leader"},
        "make the round blind": {"leader"},
        "lift blind": {"leader"},
        "close comments": {"leader"},
        "reopen comments": {"leader"},
        "choose the state of the next round": {"leader"},
        "say the page is open": {"leader", "invited"},
        "read votes": {"leader", "claude", "invited"},
        "vote": {"invited"},
        "mark done": {"invited"},
        "read the activity": {"leader", "claude"},
        "read the final input": {"leader", "claude"},
        "draft the final input": {"claude"},
        "edit the final input": {"leader"},
        "decide a left-out point": {"leader"},
        "read the chat": {"leader", "claude"},
        "chat": {"leader", "claude"},
        "propose a change": {"claude"},
        "apply a change": {"leader"},
        "ask Claude to improve a diagram": {"leader"},
        "read the workflow": {"leader", "claude", "invited"},
        "set the workflow step": {"claude"},
        "mark the next step ready": {"claude"},
        "prepare the next step": {"leader"},
        "stop waiting for the next step": {"leader"},
        "read the tickets": {"leader", "claude", "invited"},
        "set a ticket estimate": {"claude"},
        "set Claude's status": {"claude"},
        "ask Claude about a block": {"leader"},
        "clarify an ask": {"claude"},
        "read the Show me requests and pictures": {"leader", "claude", "invited"},
        "ask Claude to show a card": {"leader"},
        "add a diagram to a card": {"claude"},
        "publish a mockup": {"claude"},
        "dismiss a Show me request": {"leader"},
        "close a stage": {"claude"},
        "reopen a stage": {"leader", "claude"},
        "close the review": {"claude"},
        "reopen the review": {"leader", "claude"},   # after it, the review is open again for the writes below
        "read the to-dos": {"leader", "claude"},
        "add a to-do": {"claude"},
        "clear a to-do": {"claude"},
        "tick a to-do": {"leader"},
        "read the sign-offs": {"leader", "claude"},
        "pick an option": {"leader"},   # with a note, in the round that the submit below sends
        "submit": {"leader"},   # a submit is accepted once per round
        "reply to a note": {"claude"},   # after the submit; Claude replies to a note once
        "finish the review": {"claude"},   # after the writes above: a finished review takes none of them
        # Last: once linked, the timer refreshes the tickets in the background, so the leader's view
        # could change during a later action's check.
        "link the spec issue": {"claude"},
    }

    def what_the_leader_sees(self):
        seen = [self.get(f"{path}?t={self.leader}{query}")[1] for path, query in [
            ("/api/state", ""), ("/api/comments", ""), ("/api/answers", ""), ("/api/notes", ""),
            ("/api/events", "&after=0"),
            ("/api/invites", ""), ("/api/votes", ""), ("/api/final", ""), ("/api/chat", ""),
            ("/api/workflow", ""), ("/api/tickets", ""), ("/api/pictures", ""), ("/api/todos", "")]]
        activity = json.loads(self.get(f"/api/activity?t={self.leader}")[1])
        for person in activity["people"]:   # presence follows the clock, not the request under test
            del person["present"]
        return seen + [activity]

    def test_the_permission_matrix_allows_and_refuses_each_role_for_each_action(self):
        self.publish_questions(self.question(), {"id": "us-1", "type": "item", "text": "A story."},
                               self.diagram("d-big", mermaid=self.MERMAID))
        _, body = self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "First."})
        cid = json.loads(body)["id"]
        aid = json.loads(self.ask()[1])["id"]
        invited = self.invite("Invited")
        revoked = self.invite("Revoked")
        self.post(f"/api/invites/i2/revoke?t={self.leader}", {})
        tokens = {"leader": self.leader, "claude": self.claude, "invited": invited, "revoked": revoked,
                  "wrong link": "not-a-token", "no link": ""}
        names = iter(f"Guest {n}" for n in range(100))

        def act(action, token):
            if action == "revoke an invite":   # a fresh link to revoke on each call
                target = json.loads(self.post(f"/api/invites?t={self.leader}", {"name": next(names)})[1])["id"]
            if action == "dismiss a Show me request":   # a fresh waiting request to dismiss on each call
                waiting = json.loads(self.show_me("mockup")[1])["id"]
            if action == "reopen a stage":   # a fresh closed stage to reopen on each call
                self.close_stage("build")
            if action == "reopen the review":   # a closed review to reopen on each call
                self.close_review()
            if action in ("clear a to-do", "tick a to-do"):   # a fresh added to-do to end on each call
                todo = json.loads(self.add_todo(next(names))[1])["id"]
            if action == "apply a change":   # a fresh proposal to apply on each call
                proposal = self.propose({"id": "us-1", "text": f"A story for {next(names)}."})
            calls = {
                "open the page": lambda: self.get(f"/?t={token}"),
                "read the round": lambda: self.get(f"/api/state?t={token}"),
                "read comments": lambda: self.get(f"/api/comments?t={token}"),
                "read answers": lambda: self.get(f"/api/answers?t={token}"),
                "read the notes on picks": lambda: self.get(f"/api/notes?t={token}"),
                "comment": lambda: self.post(f"/api/comments?t={token}", {"block": "us-1", "text": "x"}),
                "reply": lambda: self.post(f"/api/comments/{cid}/replies?t={token}", {"text": "x"}),
                "read the event log": lambda: self.get(f"/api/events?t={token}&after=0"),
                "pick an option": lambda: self.post(f"/api/answers?t={token}",
                                                    {"question": "q-format", "option": "csv", "note": "Why?"}),
                "publish a round": lambda: self.post(f"/api/rounds?t={token}", {"blocks": self.state(self.leader)["blocks"]}),
                "list invites": lambda: self.get(f"/api/invites?t={token}"),
                "invite": lambda: self.post(f"/api/invites?t={token}", {"name": next(names)}),
                "revoke an invite": lambda: self.post(f"/api/invites/{target}/revoke?t={token}", {}),
                "make the round blind": lambda: self.set_round(token, blind=True),
                "lift blind": lambda: self.set_round(token, blind=False),
                "close comments": lambda: self.set_round(token, comments="closed"),
                "reopen comments": lambda: self.set_round(token, comments="open"),
                "choose the state of the next round": lambda: self.set_next(token, comments="closed", blind=True),
                "say the page is open": lambda: self.post(f"/api/presence?t={token}", {}),
                "read votes": lambda: self.get(f"/api/votes?t={token}"),
                "vote": lambda: self.vote(token, "xlsx"),
                "mark done": lambda: self.mark_done(token),
                "read the activity": lambda: self.get(f"/api/activity?t={token}"),
                "read the final input": lambda: self.get(f"/api/final?t={token}"),
                "draft the final input": lambda: self.draft(
                    "A summary.", token=token, left_out=[{"text": "A point."}],
                    covers=[c["id"] for c in self.comments(self.leader)
                            if c["round"] == self.state(self.leader)["round"]]),
                "edit the final input": lambda: self.edit_final("Edited.", token=token),
                "decide a left-out point": lambda: self.decide("l1", "added", token=token),
                "read the chat": lambda: self.get(f"/api/chat?t={token}"),
                "chat": lambda: self.say(token, "A question."),
                "propose a change": lambda: self.say(token, "A change.", {"blocks": [{"id": "us-1", "text": "New."}]}),
                "apply a change": lambda: self.apply(proposal, token),
                "ask Claude to improve a diagram": lambda: self.improve(token, "d-big"),
                "read the workflow": lambda: self.get(f"/api/workflow?t={token}"),
                "set the workflow step": lambda: self.set_workflow("spec", token=token),
                "mark the next step ready": lambda: self.ready("/to-tickets 9", token=token),
                "prepare the next step": lambda: self.prepare("spec", token=token),
                "stop waiting for the next step": lambda: self.post(f"/api/workflow/stop?t={token}", {"step": "spec"}),
                "read the tickets": lambda: self.get(f"/api/tickets?t={token}"),
                "set a ticket estimate": lambda: self.set_estimate(
                    {"repo": "lcguid/agent-skills", "ticket": 10, "at": "2030-01-01T09:00:00Z"}, token=token),
                "set Claude's status": lambda: self.set_status({"kind": "working", "text": next(names)}, token=token),
                "link the spec issue": lambda: self.link_spec(token=token),
                "ask Claude about a block": lambda: self.ask(token=token),
                "clarify an ask": lambda: self.clarify(aid, token=token),
                "read the Show me requests and pictures": lambda: self.get(f"/api/pictures?t={token}"),
                "ask Claude to show a card": lambda: self.show_me(token=token),
                "add a diagram to a card": lambda: self.attach(token=token, question="q-format"),
                "publish a mockup": lambda: self.publish_mockups(token=token, question="q-format"),
                "dismiss a Show me request": lambda: self.dismiss(waiting, token=token),
                "submit": lambda: self.post(f"/api/submit?t={token}", {"round": self.state(self.leader)["round"]}),
                "reply to a note": lambda: self.reply_note(token=token),
                "finish the review": lambda: self.finish_request(token=token),
                "close a stage": lambda: self.close_stage("build", token=token),
                "reopen a stage": lambda: self.reopen_stage("build", token=token),
                "close the review": lambda: self.close_review(token=token),
                "reopen the review": lambda: self.reopen_review(token=token),
                "read the to-dos": lambda: self.get(f"/api/todos?t={token}"),
                "add a to-do": lambda: self.add_todo(next(names), token=token),
                "clear a to-do": lambda: self.clear_todo(todo, token=token),
                "tick a to-do": lambda: self.tick_todo(todo, token=token),
                "read the sign-offs": lambda: self.get(f"/api/signoffs?t={token}"),
            }
            before = self.what_the_leader_sees()
            status, _ = calls[action]()
            return status, before, self.what_the_leader_sees()

        for action, allowed in self.ALLOWED.items():
            for role in sorted(self.ROLES, key=lambda r: r in allowed):   # refused roles first
                with self.subTest(action=action, role=role):
                    status, before, after = act(action, tokens[role])
                    if role in allowed:
                        self.assertIn(status, (200, 201))
                    else:
                        self.assertEqual(status, 403)
                        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
