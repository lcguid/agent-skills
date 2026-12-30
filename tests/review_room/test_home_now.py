"""review-room: the Home's Now tab covers every topic (issue #93), at seam 1 and seam 3.

The Home's data (/api/home) holds one lane per review and per tracked batch: its stages, its to-dos, Claude's
status, its tickets and its close. A tracked batch is a lane backed by one GitHub issue and its sub-issues,
which Claude adds with the batch command; it has stages and to-dos like a review, but no document.
Each test starts a real server on a temporary data folder with a fake gh first on the PATH.
"""
import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.parse import urlparse

from test_project import CLI, FAKE_GH, read_line


def pr_waiting(number):
    """An open pull request that waits for the leader's approval, as GitHub's answer holds it."""
    return {"number": number, "state": "OPEN", "isDraft": False, "reviewDecision": "REVIEW_REQUIRED",
            "repository": {"nameWithOwner": "lcguid/agent-skills"}}


def sub_issue(number, title, labels=(), prs=()):
    return {"number": number, "title": title, "state": "OPEN", "repository": {"nameWithOwner": "lcguid/agent-skills"},
            "labels": {"nodes": [{"name": n} for n in labels]},
            "closedByPullRequestsReferences": {"nodes": list(prs)}}


QUESTION = {"id": "q-format", "type": "question", "title": "Which file format does the export use?",
            "context": "People open the export in different tools.", "changes": "The file format.",
            "options": [{"id": "csv", "label": "CSV", "example": "For example, csv.", "weakness": "Plain.",
                         "ratings": {"user_experience": 4, "correctness": 5, "risk": 3, "cost": 2}},
                        {"id": "xlsx", "label": "Excel", "example": "For example, xlsx.", "weakness": "Heavy.",
                         "ratings": {"user_experience": 3, "correctness": 4, "risk": 3, "cost": 3}}],
            "recommended": "csv", "importance": "Decide carefully"}
ROUND = {"blocks": [{"id": "export", "type": "section", "title": "Export", "blocks": [QUESTION]}]}


class HomeNow(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="review-room-test-")
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.env = dict(os.environ, REVIEW_ROOM_HOME=self.home, PATH=FAKE_GH + os.pathsep + os.environ["PATH"],
                        REVIEW_ROOM_TICKETS_S="0.2", REVIEW_ROOM_GH_TIMEOUT_S="1")
        self.csv = self.json_of("new", "--topic", "CSV export", "--project", "demo")
        self.pdf = self.json_of("new", "--topic", "PDF export", "--project", "demo")
        server = subprocess.Popen([sys.executable, "-I", CLI, "serve", "--project", "demo", "--port", "0"],
                                  env=self.env, stdout=subprocess.PIPE, bufsize=0)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait, timeout=10)
        self.addCleanup(server.terminate)
        lines = dict(read_line(server.stdout).split(maxsplit=1) for _ in range(3))
        self.origin = lines["ready"].strip()
        self.home_token = lines["home"].strip().split("?t=", 1)[1]

    def cli(self, *args, check=True):
        out = subprocess.run([sys.executable, "-I", CLI, *args], env=self.env, capture_output=True, text=True,
                             timeout=30)
        if check and out.returncode != 0:
            raise AssertionError(f"review_room.py {' '.join(args)} failed: {out.stderr}")
        return out

    def json_of(self, *args):
        return json.loads(self.cli(*args).stdout)

    def request(self, path, payload=None):
        conn = http.client.HTTPConnection(urlparse(self.origin).hostname, urlparse(self.origin).port, timeout=10)
        body = None if payload is None else json.dumps(payload)
        conn.request("GET" if payload is None else "POST", path, body=body,
                     headers={"Content-Type": "application/json"} if body else {})
        r = conn.getresponse()
        result = r.status, r.read().decode("utf-8")
        conn.close()
        return result

    def home_data(self, token=None):
        status, body = self.request(f"/api/home?t={token or self.home_token}")
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def lanes(self):
        return {lane["slug"]: lane for lane in self.home_data()["reviews"]}

    def lanes_when(self, check, timeout=10):
        end = time.monotonic() + timeout
        while True:
            lanes = self.lanes()
            if check(lanes):
                return lanes
            if time.monotonic() > end:
                self.fail(f"the Home never reached the expected state: {lanes}")
            time.sleep(0.05)

    def publish(self, review, round_=ROUND):
        file = os.path.join(self.home, "round.json")
        with open(file, "w") as f:
            json.dump(round_, f)
        return self.cli("publish", "--review", review["review"], "--file", file, check=False)

    def gh_answers(self, *nodes):
        folder = os.path.join(self.home, "fake-gh")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "answer"), "w") as f:
            json.dump({"data": {"repository": {"issue": {"state": "OPEN", "subIssues": {"nodes": list(nodes)}}}}}, f)

    def batch(self, *extra):
        return self.cli("batch", "--project", "demo", "--topic", "Mockup fixes", "--repo", "lcguid/agent-skills",
                        "--issue", "81", *extra, check=False)

    # Lanes for reviews: stages, to-dos, status and close.

    def test_each_review_is_a_lane_with_its_five_stages_and_its_found_and_added_todos(self):
        self.assertEqual(self.publish(self.pdf).returncode, 0)
        self.cli("todo", "--review", self.csv["review"], "--add", "Answer in the terminal: is the export daily?")
        lanes = self.lanes()
        csv, pdf = lanes["csv-export"], lanes["pdf-export"]
        self.assertEqual((csv["kind"], csv["issue"], csv["closed"]), ("review", None, None))
        self.assertEqual(csv["path"], "/r/csv-export")
        self.assertEqual([s["id"] for s in csv["stages"]], ["grill", "spec", "tickets", "build", "merge"])
        self.assertEqual([s["state"] for s in csv["stages"]], ["current", "open", "open", "open", "open"])
        self.assertEqual([(t["id"], t["found"], t["text"]) for t in csv["todos"]],
                         [("t1", False, "Answer in the terminal: is the export daily?")])
        self.assertEqual([(t["id"], t["kind"], t["questions"]) for t in pdf["todos"]],
                         [("found-questions", "question", ["q-format"])])

    def test_a_closed_stage_and_a_closed_review_show_their_result_and_focus_on_the_lane(self):
        self.cli("stage", "--review", self.csv["review"], "--close", "grill", "--result", "lcguid/agent-skills#86",
                 "--focus", "The design of stages.")
        self.cli("stage", "--review", self.pdf["review"], "--close-review", "--result", "lcguid/agent-skills#40",
                 "--focus", "The design refresh.")
        lanes = self.lanes()
        grill = lanes["csv-export"]["stages"][0]
        self.assertEqual((grill["state"], grill["url"], grill["focus"]),
                         ("closed", "https://github.com/lcguid/agent-skills/issues/86", "The design of stages."))
        closed = lanes["pdf-export"]["closed"]
        self.assertEqual((closed["result"], closed["focus"]), ("lcguid/agent-skills#40", "The design refresh."))
        self.assertIsNone(lanes["csv-export"]["closed"])

    def test_claudes_status_of_each_review_shows_on_its_lane(self):
        self.cli("status", "--review", self.pdf["review"], "--working", "Building #80")
        lanes = self.lanes()
        self.assertEqual((lanes["pdf-export"]["status"]["kind"], lanes["pdf-export"]["status"]["text"]),
                         ("working", "Building #80"))
        self.assertIsNone(lanes["csv-export"]["status"])
        self.assertFalse(lanes["csv-export"]["preparing"])

    # Tracked batches.

    def test_the_batch_command_adds_a_lane_backed_by_an_issue_whose_sub_issues_are_its_tickets(self):
        self.gh_answers(sub_issue(82, "Picture box above the options", labels=["in-progress"], prs=[pr_waiting(95)]),
                        sub_issue(83, "Open live is a button"))
        out = self.batch()
        self.assertEqual(out.returncode, 0, out.stderr)
        made = json.loads(out.stdout)
        self.assertEqual(made["issue"], "https://github.com/lcguid/agent-skills/issues/81")
        lanes = self.lanes_when(lambda l: "mockup-fixes" in l and l["mockup-fixes"]["tickets"].get("list"))
        lane = lanes["mockup-fixes"]
        self.assertEqual((lane["kind"], lane["topic"]), ("batch", "Mockup fixes"))
        self.assertEqual(lane["issue"], {"repo": "lcguid/agent-skills", "number": 81,
                                         "url": "https://github.com/lcguid/agent-skills/issues/81"})
        self.assertEqual([t["number"] for t in lane["tickets"]["list"]], [82, 83])
        self.assertEqual([(t["kind"], t["link"]) for t in lane["todos"]],
                         [("signoff", "https://github.com/lcguid/agent-skills/pull/95")])
        self.assertEqual([s["id"] for s in lane["stages"]], ["grill", "spec", "tickets", "build", "merge"])

    def test_a_batch_takes_stages_todos_and_status_through_the_same_commands_as_a_review(self):
        made = json.loads(self.batch().stdout)
        self.cli("stage", "--review", made["review"], "--close", "grill", "--result", "lcguid/agent-skills#81",
                 "--focus", "Fixes from the review.")
        self.cli("todo", "--review", made["review"], "--add", "Approve the fix list", "--kind", "answer")
        self.cli("status", "--review", made["review"], "--working", "Building #82")
        lane = self.lanes()["mockup-fixes"]
        self.assertEqual(lane["stages"][0]["state"], "closed")
        self.assertEqual([t["text"] for t in lane["todos"]], ["Approve the fix list"])
        self.assertEqual(lane["status"]["text"], "Building #82")

    def test_a_batch_has_no_document_so_it_refuses_a_round(self):
        made = json.loads(self.batch().stdout)
        out = self.publish(made)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("tracked batch", out.stderr)
        self.assertEqual(self.lanes()["mockup-fixes"]["round"], 0)

    def test_the_batch_command_refuses_a_bad_issue_and_a_topic_that_exists(self):
        out = self.cli("batch", "--project", "demo", "--topic", "Fixes", "--repo", "not a repo", "--issue", "81",
                       check=False)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("owner/name", out.stderr)
        out = self.cli("batch", "--project", "demo", "--topic", "Fixes", "--repo", "lcguid/agent-skills",
                       "--issue", "0", check=False)
        self.assertNotEqual(out.returncode, 0)
        out = self.cli("batch", "--project", "demo", "--topic", "CSV export", "--repo", "lcguid/agent-skills",
                       "--issue", "81", check=False)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("already exists", out.stderr)
        self.assertEqual(sorted(self.lanes()), ["csv-export", "pdf-export"])

    # Who reads the Home, and what its data never holds.

    def test_the_home_data_holds_each_leader_link_but_never_a_claude_or_an_invited_link(self):
        invited = self.json_of("invite", "--review", self.csv["review"], "--name", "Ana")
        made = json.loads(self.batch().stdout)
        status, body = self.request(f"/api/home?t={self.home_token}")
        self.assertEqual(status, 200)
        for review in (self.csv, self.pdf, made):
            self.assertIn(review["leader_token"], body)
            self.assertNotIn(review["claude_token"], body)
        self.assertNotIn(invited["link"].split("?t=", 1)[1], body)

    def test_only_the_home_link_reads_the_home_data(self):
        invited = self.json_of("invite", "--review", self.csv["review"], "--name", "Ana")
        for token in (self.csv["leader_token"], self.csv["claude_token"], invited["link"].split("?t=", 1)[1],
                      "wrong", ""):
            status, _ = self.request(f"/api/home?t={token}")
            self.assertEqual(status, 403, token)

    def test_the_home_ticks_a_todo_with_the_reviews_own_leader_link_and_never_with_its_own_link(self):
        self.cli("todo", "--review", self.csv["review"], "--add", "Answer in the terminal: is the export daily?")
        lane = self.lanes()["csv-export"]
        status, _ = self.request(f"/r/csv-export/api/todos/t1/tick?t={self.home_token}", {})
        self.assertEqual(status, 403)
        self.assertEqual(len(self.lanes()["csv-export"]["todos"]), 1)
        status, body = self.request(lane["link"].replace("/?t=", "/api/todos/t1/tick?t="), {})
        self.assertEqual(status, 200, body)
        self.assertEqual(self.lanes()["csv-export"]["todos"], [])


if __name__ == "__main__":
    unittest.main()
