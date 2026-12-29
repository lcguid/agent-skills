"""review-room: tests at seam 1 and seam 3 for one server per project (issue #90).

One server serves every review of a project on one port: the Home at / with the
project's leader link, and each review under /r/<review folder>/ with its own
secret links and data folder. Claude's commands find the project's server.
Each test starts real servers on a temporary data folder; nothing here reads
the review data files, except the project link's file mode.
"""
import http.client
import http.server
import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from urllib.parse import urlparse

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CLI = os.path.join(REPO, "skills", "review-room", "scripts", "review_room.py")
FAKE_GH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_gh")
ROUND = {"blocks": [{"id": "s", "type": "section", "title": "Problem", "blocks": [
    {"id": "us-1", "type": "item", "text": "A story."}]}]}


def read_line(stream, timeout=10):
    ready, _, _ = select.select([stream], [], [], timeout)
    return stream.readline().decode() if ready else ""


class Project(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="review-room-test-")
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.env = dict(os.environ, REVIEW_ROOM_HOME=self.home, PATH=FAKE_GH + os.pathsep + os.environ["PATH"],
                        REVIEW_ROOM_TICKETS_S="0.2", REVIEW_ROOM_GH_TIMEOUT_S="1")
        self.csv = self.new("CSV export")
        self.pdf = self.new("PDF export")

    def run_cli(self, *args, check=True):
        out = subprocess.run([sys.executable, "-I", CLI, *args], env=self.env, capture_output=True, text=True,
                             timeout=30)
        if check and out.returncode != 0:
            raise AssertionError(f"review_room.py {' '.join(args)} failed: {out.stderr}")
        return out

    def new(self, topic, project="demo"):
        return json.loads(self.run_cli("new", "--topic", topic, "--project", project).stdout)

    def serve(self, *args):
        """Start `serve` with these arguments; return its printed lines as a dict: ready, leader, home."""
        server = subprocess.Popen([sys.executable, "-I", CLI, "serve", *args, "--port", "0"],
                                  env=self.env, stdout=subprocess.PIPE, bufsize=0)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait, timeout=10)
        self.addCleanup(server.terminate)
        lines = dict(read_line(server.stdout).split(maxsplit=1) for _ in range(3))
        self.assertEqual(sorted(lines), ["home", "leader", "ready"])
        lines = {key: value.strip() for key, value in lines.items()}
        self.server = server
        return lines

    def origin(self, link):
        url = urlparse(link)
        return f"{url.scheme}://{url.netloc}"

    def token(self, link):
        return link.split("?t=", 1)[1]

    def raw(self, url, method="GET", payload=None):
        """Status, headers and body of one request; a redirect is returned, not followed."""
        parts = urlparse(url)
        conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=10)
        body = None if payload is None else json.dumps(payload)
        conn.request(method, parts.path + (f"?{parts.query}" if parts.query else ""), body=body,
                     headers={"Content-Type": "application/json"} if body else {})
        r = conn.getresponse()
        result = r.status, dict(r.getheaders()), r.read().decode("utf-8", "replace")
        conn.close()
        return result

    def get(self, url):
        status, _, body = self.raw(url)
        return status, body

    def post(self, url, payload):
        status, _, body = self.raw(url, "POST", payload)
        return status, body

    def publish(self, review):
        file = os.path.join(self.home, "round.json")
        with open(file, "w") as f:
            json.dump(ROUND, f)
        return self.run_cli("publish", "--review", review["review"], "--file", file)

    def slug(self, review):
        return os.path.basename(review["review"])

    # One port for the Home and every review of the project.

    def test_one_server_serves_every_review_of_the_project_under_its_own_path(self):
        lines = self.serve("--project", "demo")
        origin = lines["ready"]
        for review in (self.csv, self.pdf):
            base = f"{origin}/r/{self.slug(review)}"
            status, body = self.get(f"{base}/?t={review['leader_token']}")
            self.assertEqual(status, 200)
            self.assertIn("<title>", body)
            status, body = self.get(f"{base}/api/state?t={review['leader_token']}")
            self.assertEqual(json.loads(body)["topic"], "CSV export" if review is self.csv else "PDF export")

    def test_serve_for_one_review_prints_that_reviews_links_and_the_home_link(self):
        lines = self.serve("--review", self.csv["review"])
        origin = self.origin(lines["ready"])
        self.assertEqual(lines["ready"], f"{origin}/r/{self.slug(self.csv)}")
        self.assertEqual(lines["leader"], f"{lines['ready']}/?t={self.csv['leader_token']}")
        self.assertTrue(lines["home"].startswith(f"{origin}/?t="))
        # The other review of the project is on the same port.
        status, body = self.get(f"{origin}/r/{self.slug(self.pdf)}/api/state?t={self.pdf['leader_token']}")
        self.assertEqual((status, json.loads(body)["topic"]), (200, "PDF export"))

    def test_the_home_link_opens_the_home_which_lists_every_review_with_its_leader_link(self):
        lines = self.serve("--project", "demo")
        status, body = self.get(lines["home"])
        self.assertEqual(status, 200)
        self.assertIn("home.js", body)
        status, body = self.get(f"{lines['ready']}/api/home?t={self.token(lines['home'])}")
        self.assertEqual(status, 200)
        home = json.loads(body)
        self.assertEqual(home["project"], "demo")
        self.assertEqual([r["topic"] for r in home["reviews"]], ["CSV export", "PDF export"])
        for shown, review in zip(home["reviews"], (self.csv, self.pdf)):
            self.assertEqual(shown["link"], f"/r/{self.slug(review)}/?t={review['leader_token']}")
            self.assertEqual(self.get(lines["ready"] + shown["link"])[0], 200)

    def test_the_home_shows_the_latest_round_of_each_review(self):
        lines = self.serve("--project", "demo")
        self.publish(self.pdf)
        home = json.loads(self.get(f"{lines['ready']}/api/home?t={self.token(lines['home'])}")[1])
        self.assertEqual([(r["topic"], r["round"]) for r in home["reviews"]], [("CSV export", 0), ("PDF export", 1)])

    def test_the_project_link_is_made_once_with_owner_only_access_and_survives_a_restart(self):
        first = self.serve("--project", "demo")
        self.server.terminate()
        self.server.wait(timeout=10)
        mode = os.stat(os.path.join(self.home, "demo", "project.json")).st_mode & 0o777
        self.assertEqual(mode, 0o600)
        self.assertEqual(os.stat(os.path.join(self.home, "demo")).st_mode & 0o777, 0o700)   # a new project folder
        again = self.serve("--project", "demo")
        self.assertEqual(self.token(again["home"]), self.token(first["home"]))
        self.assertEqual(self.get(f"{again['ready']}/api/home?t={self.token(first['home'])}")[0], 200)

    def test_the_page_files_and_both_tab_icons_load_from_the_root_and_under_a_review(self):
        lines = self.serve("--project", "demo")
        for path in ("/icon.svg", "/icon-new.svg", "/page.js", "/home.js", "/page.css"):
            for base in (lines["ready"], f"{lines['ready']}/r/{self.slug(self.csv)}"):
                with self.subTest(path=path, base=base):
                    self.assertEqual(self.get(base + path)[0], 200)

    # Isolation: each review keeps its own links; the Home refuses every link but the project's.

    def test_a_review_link_works_only_in_its_own_review(self):
        lines = self.serve("--project", "demo")
        ana = json.loads(self.run_cli("invite", "--review", self.csv["review"], "--name", "Ana").stdout)
        csv, pdf = (f"{lines['ready']}/r/{self.slug(r)}" for r in (self.csv, self.pdf))
        for token in (self.csv["leader_token"], self.csv["claude_token"], self.token(ana["link"])):
            self.assertEqual(self.get(f"{csv}/api/state?t={token}")[0], 200)
            self.assertEqual(self.get(f"{pdf}/api/state?t={token}")[0], 403)
            self.assertEqual(self.get(f"{pdf}/?t={token}")[0], 403)
            self.assertEqual(self.post(f"{pdf}/api/rounds?t={token}", ROUND)[0], 403)

    def test_the_project_link_is_not_a_link_into_any_review(self):
        lines = self.serve("--project", "demo")
        project = self.token(lines["home"])
        base = f"{lines['ready']}/r/{self.slug(self.csv)}"
        self.assertEqual(self.get(f"{base}/api/state?t={project}")[0], 403)
        self.assertEqual(self.post(f"{base}/api/rounds?t={project}", ROUND)[0], 403)

    HOME_ROLES = ["home", "leader", "claude", "invited", "revoked", "wrong link", "no link"]

    def test_the_home_matrix_opens_the_home_only_for_the_project_link(self):
        lines = self.serve("--project", "demo")
        ana = json.loads(self.run_cli("invite", "--review", self.csv["review"], "--name", "Ana").stdout)
        ben = json.loads(self.run_cli("invite", "--review", self.csv["review"], "--name", "Ben").stdout)
        self.run_cli("revoke", "--review", self.csv["review"], "--id", ben["id"])
        tokens = {"home": self.token(lines["home"]), "leader": self.csv["leader_token"],
                  "claude": self.csv["claude_token"], "invited": self.token(ana["link"]),
                  "revoked": self.token(ben["link"]), "wrong link": "not-a-token", "no link": ""}
        for role in self.HOME_ROLES:
            with self.subTest(role=role):
                status, body = self.get(f"{lines['ready']}/api/home?t={tokens[role]}")
                self.assertEqual(status, 200 if role == "home" else 403, body)
                self.assertNotIn("PDF export", body if role != "home" else "")
                status, _, body = self.raw(f"{lines['ready']}/?t={tokens[role]}")
                if role == "home":
                    self.assertEqual(status, 200)
                    self.assertIn("home.js", body)
                else:
                    self.assertNotIn("home.js", body)

    def test_a_review_link_at_the_root_goes_to_its_own_review_never_the_home(self):
        lines = self.serve("--project", "demo")
        ana = json.loads(self.run_cli("invite", "--review", self.pdf["review"], "--name", "Ana").stdout)
        for review, token in [(self.pdf, self.token(ana["link"])), (self.csv, self.csv["leader_token"])]:
            status, headers, _ = self.raw(f"{lines['ready']}/?t={token}")
            self.assertEqual(status, 303)
            self.assertEqual(headers["Location"], f"/r/{self.slug(review)}/?t={token}")
        for token in ("not-a-token", ""):
            self.assertEqual(self.get(f"{lines['ready']}/?t={token}")[0], 403)

    def test_a_revoked_link_at_the_root_is_refused(self):
        lines = self.serve("--project", "demo")
        ben = json.loads(self.run_cli("invite", "--review", self.csv["review"], "--name", "Ben").stdout)
        self.run_cli("revoke", "--review", self.csv["review"], "--id", ben["id"])
        self.assertEqual(self.get(f"{lines['ready']}/?t={self.token(ben['link'])}")[0], 403)

    def test_paths_outside_a_known_review_are_not_found(self):
        lines = self.serve("--project", "demo")
        token = self.csv["leader_token"]
        for path in ["/r/no-such-review/api/state", "/r/../demo/api/state", "/r/%2e%2e/api/state",
                     "/r//api/state", "/r/CSV-export/api/state", "/api/state", "/r/csv-export/state.json",
                     "/r/csv-export/../pdf-export/api/state"]:
            with self.subTest(path=path):
                self.assertIn(self.get(f"{lines['ready']}{path}?t={token}")[0], (403, 404))
                self.assertNotEqual(self.get(f"{lines['ready']}{path}?t={token}")[0], 200)

    def test_a_folder_without_a_review_is_not_a_review(self):
        os.makedirs(os.path.join(self.home, "demo", "mockup"))
        lines = self.serve("--project", "demo")
        home = json.loads(self.get(f"{lines['ready']}/api/home?t={self.token(lines['home'])}")[1])
        self.assertEqual([r["slug"] for r in home["reviews"]], ["csv-export", "pdf-export"])
        self.assertEqual(self.get(f"{lines['ready']}/r/mockup/?t=x")[0], 404)

    def test_a_mockup_of_one_review_is_not_served_under_another_review(self):
        lines = self.serve("--project", "demo")
        csv = f"{lines['ready']}/r/{self.slug(self.csv)}"
        self.publish(self.csv)
        file = os.path.join(self.home, "card.json")
        with open(file, "w") as f:
            json.dump({"blocks": [{"id": "s", "type": "section", "title": "S", "blocks": [{
                "id": "q", "type": "question", "title": "Which?", "context": "Today.", "changes": "The file.",
                "importance": "Skim", "recommended": "a", "options": [
                    {"id": o, "label": o, "example": "e", "weakness": "w",
                     "ratings": {"user_experience": 3, "correctness": 3, "risk": 3, "cost": 3}}
                    for o in ("a", "b")]}]}]}, f)
        self.run_cli("publish", "--review", self.csv["review"], "--file", file)
        status, body = self.post(f"{csv}/api/pictures?t={self.csv['claude_token']}",
                                 {"question": "q", "mockups": [{"title": "One", "html": "<p>hi</p>"}]})
        self.assertEqual(status, 201, body)
        live = json.loads(body)["mockups"][0]["live"]
        self.assertEqual(self.get(f"{csv}{live}")[0], 200)
        self.assertEqual(self.get(f"{lines['ready']}/r/{self.slug(self.pdf)}{live}")[0], 404)
        self.assertEqual(self.get(f"{lines['ready']}{live}")[0], 404)

    def test_presence_in_one_review_does_not_show_in_another(self):
        lines = self.serve("--project", "demo")
        ana_csv = json.loads(self.run_cli("invite", "--review", self.csv["review"], "--name", "Ana").stdout)
        self.run_cli("invite", "--review", self.pdf["review"], "--name", "Ana")   # also i1 there
        csv, pdf = (f"{lines['ready']}/r/{self.slug(r)}" for r in (self.csv, self.pdf))
        self.assertEqual(self.post(f"{csv}/api/presence?t={self.token(ana_csv['link'])}", {})[0], 200)
        present = {p["name"]: p["present"] for p in json.loads(self.run_cli(
            "activity", "--review", self.pdf["review"]).stdout)["people"]}
        self.assertFalse(present["Ana"])
        present = {p["name"]: p["present"] for p in json.loads(self.run_cli(
            "activity", "--review", self.csv["review"]).stdout)["people"]}
        self.assertTrue(present["Ana"])

    # Discovery: reviews are found in the project folder, also those made after the server started.

    def test_a_review_started_after_the_server_is_served_and_listed(self):
        lines = self.serve("--project", "demo")
        later = self.new("Late topic")
        self.publish(later)
        status, body = self.get(f"{lines['ready']}/r/late-topic/api/state?t={later['leader_token']}")
        self.assertEqual((status, json.loads(body)["round"]), (200, 1))
        home = json.loads(self.get(f"{lines['ready']}/api/home?t={self.token(lines['home'])}")[1])
        self.assertIn("Late topic", [r["topic"] for r in home["reviews"]])

    def test_a_review_of_another_project_is_not_served(self):
        other = self.new("Secret plan", project="other")
        lines = self.serve("--project", "demo")
        self.assertEqual(self.get(f"{lines['ready']}/r/secret-plan/api/state?t={other['leader_token']}")[0], 404)
        self.assertEqual(self.raw(f"{lines['ready']}/?t={other['leader_token']}")[0], 403)

    def test_the_ticket_tracker_runs_for_each_review(self):
        lines = self.serve("--project", "demo")
        for review in (self.csv, self.pdf):
            self.run_cli("tickets", "--review", review["review"], "--repo", "lcguid/agent-skills", "--spec", "9")
        deadline = time.monotonic() + 10   # a refresh that ran, with or without a list from the fake gh
        while time.monotonic() < deadline:
            shown = [json.loads(self.run_cli("tickets", "--review", r["review"]).stdout) for r in (self.csv, self.pdf)]
            if all(s.get("updated") or s.get("failed") for s in shown):
                break
            time.sleep(0.2)
        self.assertTrue(all(s.get("updated") or s.get("failed") for s in shown), shown)

    # Commands find the project's server; a second review starts no second server.

    def test_commands_find_the_project_server_and_wait_wakes_on_an_event_of_their_review(self):
        lines = self.serve("--project", "demo")
        self.publish(self.csv)
        self.publish(self.pdf)
        waiting = subprocess.Popen([sys.executable, "-I", CLI, "wait", "--review", self.pdf["review"], "--after", "0",
                                    "--timeout", "10"], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(waiting.wait, timeout=10)
        self.addCleanup(waiting.stdout.close)
        csv = f"{lines['ready']}/r/{self.slug(self.csv)}"
        pdf = f"{lines['ready']}/r/{self.slug(self.pdf)}"
        self.assertEqual(self.post(f"{csv}/api/submit?t={self.csv['leader_token']}", {"round": 1})[0], 201)
        time.sleep(1.5)
        self.assertIsNone(waiting.poll())   # a submit in another review does not wake this one
        self.assertEqual(self.post(f"{pdf}/api/submit?t={self.pdf['leader_token']}", {"round": 1})[0], 201)
        event = json.loads(waiting.stdout.readline())
        self.assertEqual((event["type"], event["round"]), ("submit", 1))

    def test_invite_links_from_the_commands_open_the_review_on_the_project_server(self):
        lines = self.serve("--project", "demo")
        ana = json.loads(self.run_cli("invite", "--review", self.pdf["review"], "--name", "Ana").stdout)
        self.assertTrue(ana["link"].startswith(f"{lines['ready']}/r/{self.slug(self.pdf)}/?t="))
        self.assertEqual(self.get(ana["link"])[0], 200)

    def test_serving_a_second_review_of_the_project_starts_no_second_server(self):
        first = self.serve("--project", "demo")
        again = subprocess.run([sys.executable, "-I", CLI, "serve", "--review", self.pdf["review"], "--port", "0"],
                               env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(again.returncode, 0, again.stderr)
        lines = dict(line.split(maxsplit=1) for line in again.stdout.splitlines() if line.strip())
        self.assertEqual(lines["ready"], f"{first['ready']}/r/{self.slug(self.pdf)}")
        self.assertEqual(lines["home"], first["home"])
        self.assertEqual(lines["leader"], f"{lines['ready']}/?t={self.pdf['leader_token']}")

    def test_a_stopped_project_server_is_started_again_by_serve(self):
        self.serve("--project", "demo")
        self.server.terminate()
        self.server.wait(timeout=10)
        lines = self.serve("--review", self.pdf["review"])
        self.assertEqual(self.get(lines["leader"])[0], 200)

    def test_a_command_without_a_running_server_says_how_to_start_it(self):
        out = self.run_cli("comments", "--review", self.csv["review"], check=False)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("serve", out.stderr)

    # An existing review that its own older server still serves stays there until that server stops.

    def old_server(self, review):
        """A stand-in for a review server of an older version: one review at the root of its own port."""
        state = {"topic": None}
        tokens = (review["leader_token"], review["claude_token"])

        class Old(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                ok = self.path.startswith("/api/") and self.path.rsplit("?t=", 1)[-1] in tokens
                body = json.dumps({"topic": state["topic"], "comments": [], "old": True}).encode()
                self.send_response(200 if ok else 403)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Old)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_address[1]}"
        with open(os.path.join(review["review"], "server.json"), "w") as f:   # as the older version wrote it
            json.dump({"url": url}, f)
        return server, url, state

    def test_a_review_that_its_own_older_server_still_serves_stays_there_until_it_stops(self):
        server, url, old = self.old_server(self.csv)
        old["topic"] = "CSV export"
        lines = self.serve("--project", "demo")
        home = json.loads(self.get(f"{lines['ready']}/api/home?t={self.token(lines['home'])}")[1])
        shown = {r["topic"]: r for r in home["reviews"]}
        self.assertEqual(shown["CSV export"]["link"], f"{url}/?t={self.csv['leader_token']}")
        self.assertTrue(shown["CSV export"]["elsewhere"])
        self.assertFalse(shown["PDF export"]["elsewhere"])
        csv = f"{lines['ready']}/r/{self.slug(self.csv)}"
        status, body = self.get(f"{csv}/api/state?t={self.csv['leader_token']}")
        self.assertEqual(status, 409)
        self.assertIn(url, body)
        # The commands still go to the older server while it runs, so two servers never write one review.
        self.assertTrue(json.loads(self.run_cli("comments", "--review", self.csv["review"]).stdout)["old"])
        server.shutdown()
        server.server_close()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and self.get(f"{csv}/api/state?t={self.csv['leader_token']}")[0] != 200:
            time.sleep(0.2)
        self.assertEqual(self.get(f"{csv}/api/state?t={self.csv['leader_token']}")[0], 200)
        self.assertNotIn("old", json.loads(self.run_cli("comments", "--review", self.csv["review"]).stdout))

    def test_an_older_server_that_is_slow_to_answer_still_counts_as_running(self):
        """A wrong "it stopped" would let two servers write one review, so a slow answer keeps the review there."""
        class Slow(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                time.sleep(4)   # longer than the check waits

            def log_message(self, *args):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_address[1]}"
        with open(os.path.join(self.csv["review"], "server.json"), "w") as f:
            json.dump({"url": url}, f)
        lines = self.serve("--project", "demo")
        status, body = self.get(f"{lines['ready']}/r/{self.slug(self.csv)}/api/state?t={self.csv['leader_token']}")
        self.assertEqual(status, 409)
        self.assertIn(url, body)

    def test_an_existing_review_keeps_its_data_and_links_on_the_project_server(self):
        server, url, old = self.old_server(self.csv)
        server.shutdown()
        server.server_close()   # the older server stopped; its server.json stays behind
        lines = self.serve("--project", "demo")
        self.publish(self.csv)
        csv = f"{lines['ready']}/r/{self.slug(self.csv)}"
        self.assertEqual(self.post(f"{csv}/api/comments?t={self.csv['leader_token']}",
                                   {"block": "us-1", "text": "Still here?"})[0], 201)
        comments = json.loads(self.run_cli("comments", "--review", self.csv["review"]).stdout)["comments"]
        self.assertEqual([c["text"] for c in comments], ["Still here?"])
        status, headers, _ = self.raw(f"{lines['ready']}/?t={self.csv['leader_token']}")   # an old-style link
        self.assertEqual((status, headers["Location"]), (303, f"/r/{self.slug(self.csv)}/?t={self.csv['leader_token']}"))


if __name__ == "__main__":
    unittest.main()
