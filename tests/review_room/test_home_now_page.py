"""review-room: the Home's Now and Progress tabs in a headless browser (seam 2, issue #93).

The Home's Now tab merges every topic: Your turn lists every to-do with its topic in front and a button to its
place, Topics in flight shows one lane per review or tracked batch with its stages, Closed topics sit below, and
"All done" shows when nothing waits. The Progress tab shows the tickets of every lane on one timeline.
Locally a missing browser is a skip; in CI it is a failure (see browser.py).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from test_page import BROWSER, CLI, FAKE_GH, run
from test_home_now import ROUND, pr_waiting, sub_issue
from test_home_page import read_line

ROWS = ("Array.from(document.querySelectorAll('#your-turn li.todo')).map(function (li) {"
        " return li.dataset.review + ' | ' + li.textContent; })")


@unittest.skipIf(BROWSER is None, "no browser found")
class HomeNowPage(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="review-room-test-")
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.env = dict(os.environ, REVIEW_ROOM_HOME=self.home, PATH=FAKE_GH + os.pathsep + os.environ["PATH"],
                        REVIEW_ROOM_TICKETS_S="0.2", REVIEW_ROOM_GH_TIMEOUT_S="1")
        self.csv = json.loads(run("new", "--topic", "CSV export", "--project", "demo", env=self.env))
        self.pdf = json.loads(run("new", "--topic", "PDF export", "--project", "demo", env=self.env))
        server = subprocess.Popen([sys.executable, "-I", CLI, "serve", "--project", "demo", "--port", "0"],
                                  env=self.env, stdout=subprocess.PIPE, bufsize=0)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait, timeout=10)
        self.addCleanup(server.terminate)
        self.lines = dict(read_line(server.stdout).split() for _ in range(3))
        self.browser = BROWSER.start()
        self.addCleanup(self.browser.close)

    def cli(self, *args):
        return run(*args, env=self.env)

    def publish(self, review):
        file = os.path.join(self.home, "round.json")
        with open(file, "w") as f:
            json.dump(ROUND, f)
        self.cli("publish", "--review", review["review"], "--file", file)

    def gh_answers(self, *nodes):
        folder = os.path.join(self.home, "fake-gh")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "answer"), "w") as f:
            json.dump({"data": {"repository": {"issue": {"state": "OPEN", "subIssues": {"nodes": list(nodes)}}}}}, f)

    def open_home(self, tab=""):
        self.browser.open(self.lines["home"] + tab)
        self.browser.wait_for("document.getElementById('project').textContent === 'demo'")

    def test_the_now_tab_opens_first_with_every_todo_its_topic_in_front_and_a_button_to_its_place(self):
        self.publish(self.pdf)
        self.cli("todo", "--review", self.csv["review"], "--add", "Type the command", "--kind", "command",
                 "--command", "/to-tickets 81")
        self.cli("todo", "--review", self.csv["review"], "--add", "Approve PR #77", "--kind", "approve",
                 "--link", "https://github.com/lcguid/agent-skills/pull/77")
        self.open_home()
        rows = self.browser.wait_for(f"document.querySelectorAll('#your-turn li.todo').length === 3 && {ROWS}")
        self.assertEqual(self.browser.js("document.getElementById('now-tab').hidden"), False)
        self.assertEqual(self.browser.js("document.getElementById('your-turn-title').textContent"),
                         "Your turn · 3 (across 2 topics)")
        self.assertEqual(rows, ["csv-export | CSV export · Type the command /to-tickets 81CopyDone",
                                "csv-export | CSV export · Approve PR #77Open PRDone",
                                "pdf-export | PDF export · Pick on 1 question card in ReviewGo"])
        go = self.browser.js("document.querySelector('[data-review=\"pdf-export\"] .todo-go').getAttribute('href')")
        self.assertEqual(go, f"/r/pdf-export/?t={self.pdf['leader_token']}#review/q-format")
        pr = self.browser.js("document.querySelector('[data-todo=\"t2\"] .todo-go').getAttribute('href')")
        self.assertEqual(pr, "https://github.com/lcguid/agent-skills/pull/77")
        self.browser.open(self.lines["ready"] + go)   # what a click on Go opens: the review, at the open card
        self.browser.wait_for("document.querySelector('[data-block=\"q-format\"]') !== null && "
                              "!document.getElementById('review-tab').hidden && "
                              "document.activeElement === document.getElementById('b-q-format')")

    def test_lanes_show_each_topic_in_flight_with_its_stages_and_closed_topics_sit_below(self):
        self.cli("stage", "--review", self.csv["review"], "--close", "grill", "--result", "lcguid/agent-skills#86",
                 "--focus", "The design of stages.")
        self.cli("stage", "--review", self.pdf["review"], "--close-review", "--result", "lcguid/agent-skills#40",
                 "--focus", "The design refresh.")
        self.cli("status", "--review", self.csv["review"], "--working", "Building #80")
        self.open_home()
        pills = self.browser.wait_for(
            "document.querySelectorAll('#lanes .lane').length === 1 && "
            "Array.from(document.querySelectorAll('#lanes [data-review=\"csv-export\"] .stage-pills li')).map("
            "function (li) { return li.className + ':' + li.textContent; })")
        self.assertEqual(pills[:2], ["closed:✓ Grill with docs · lcguid/agent-skills#86", "current:Spec issue"])
        self.assertEqual(self.browser.js("document.getElementById('lanes-title').textContent"), "Topics in flight · 1")
        self.assertIn("The design of stages.",
                      self.browser.js("document.querySelector('#lanes .lane-focus').textContent"))
        closed = self.browser.js("document.querySelector('#closed-topics [data-review=\"pdf-export\"]').textContent")
        self.assertIn("PDF export · closed", closed)
        self.assertIn("lcguid/agent-skills#40", closed)
        self.assertIn("The design refresh.", closed)
        self.assertEqual(self.browser.js("document.querySelector('#now-doing .claude-status').textContent"),
                         "CSV export · Working: Building #80")

    def test_with_nothing_waiting_your_turn_says_all_done(self):
        self.open_home()
        done = self.browser.wait_for("document.querySelector('#your-turn .all-done') !== null && "
                                     "document.querySelector('#your-turn .all-done').textContent")
        self.assertEqual(done, "All done. Nothing is waiting for you.")

    def test_done_on_the_home_ticks_an_added_todo_and_it_leaves_the_list(self):
        self.cli("todo", "--review", self.csv["review"], "--add", "Answer in the terminal: is the export daily?")
        self.open_home()
        self.browser.wait_for("document.querySelector('[data-todo=\"t1\"]') !== null")
        self.browser.js("Array.from(document.querySelectorAll('[data-todo=\"t1\"] button')).find(function (b) {"
                        " return b.textContent === 'Done'; }).click()")
        self.browser.wait_for("document.querySelector('#your-turn .all-done') !== null")
        event = json.loads(self.cli("wait", "--review", self.csv["review"], "--after", "0", "--timeout", "5")
                           .splitlines()[0])
        self.assertEqual((event["type"], event["todo"]), ("todo_done", "t1"))

    def test_the_progress_tab_shows_the_tickets_of_every_lane_on_one_timeline(self):
        started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 3600))
        node = sub_issue(82, "Picture box above the options", labels=["in-progress"], prs=[pr_waiting(95)])
        node["timelineItems"] = {"nodes": [{"createdAt": started, "label": {"name": "in-progress"}}]}
        self.gh_answers(node, sub_issue(83, "Open live is a button"))
        self.cli("batch", "--project", "demo", "--topic", "Mockup fixes", "--repo", "lcguid/agent-skills",
                 "--issue", "81")
        self.open_home("#progress")
        rows = self.browser.wait_for(
            "!document.getElementById('progress-tab').hidden && "
            "document.querySelectorAll('#timeline .tl-row').length === 2 && "
            "Array.from(document.querySelectorAll('#timeline .tl-lane, #timeline .tl-row')).map(function (g) {"
            " return g.getAttribute('data-lane') || g.getAttribute('data-ticket') + ':' + g.getAttribute('data-bar'); })")
        self.assertEqual(rows, ["Mockup fixes", "82:building", "83:waiting"])
        self.browser.js("document.querySelector('#tab-now').click()")
        lane = self.browser.js("document.querySelector('#lanes [data-review=\"mockup-fixes\"] h3').textContent")
        self.assertEqual(lane, "Mockup fixes · Tracked batch lcguid/agent-skills#81")


if __name__ == "__main__":
    unittest.main()
