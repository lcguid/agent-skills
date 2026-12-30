"""review-room sign-offs on the page (issue #102), at seam 2: the page in a headless browser.

A pull request that waits for the leader shows Sign off on the review's Now tab, on the Home's Now tab and on its
Progress row. The dialog shows the pull request, the head commit and each check, and Sign off works only while
every check is green. Invited people see no Sign off. Locally a missing browser is a skip; in CI it is a failure.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_page import BROWSER, CLI, FAKE_GH, run
from test_home_page import read_line
from test_signoffs import HEAD, PR_TITLE, check_run, ticket

TODO = "document.querySelector('#your-turn [data-kind=\"signoff\"]')"
DIALOG = "document.getElementById('signoff-dialog')"


@unittest.skipIf(BROWSER is None, "no browser found")
class SignOffPage(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="review-room-test-")
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.env = dict(os.environ, REVIEW_ROOM_HOME=self.home, PATH=FAKE_GH + os.pathsep + os.environ["PATH"],
                        REVIEW_ROOM_TICKETS_S="0.2", REVIEW_ROOM_GH_TIMEOUT_S="1")
        started = json.loads(run("new", "--topic", "CSV export", "--project", "demo", env=self.env))
        self.review, self.leader = started["review"], started["leader_token"]
        server = subprocess.Popen([sys.executable, "-I", CLI, "serve", "--review", self.review, "--port", "0"],
                                  env=self.env, stdout=subprocess.PIPE, bufsize=0)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait, timeout=10)
        self.addCleanup(server.terminate)
        self.lines = dict(read_line(server.stdout).split() for _ in range(3))
        self.browser = BROWSER.start()
        self.addCleanup(self.browser.close)

    def link(self, *nodes):
        folder = os.path.join(self.home, "fake-gh")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "answer"), "w") as f:
            json.dump({"data": {"repository": {"issue": {"state": "OPEN", "subIssues": {"nodes": list(nodes)}}}}}, f)
        run("tickets", "--review", self.review, "--repo", "lcguid/agent-skills", "--spec", "101", env=self.env)

    def dialog(self):
        return self.browser.js(
            f"(function () {{ var d = {DIALOG}; return {{open: d.open, title: d.querySelector('h2').textContent,"
            " pr: d.querySelector('.signoff-pr').textContent, summary: d.querySelector('.signoff-summary').textContent,"
            " checks: Array.from(d.querySelectorAll('.signoff-checks li')).map(function (li) {"
            "  return li.dataset.state + ':' + li.querySelector('.check-name').textContent; }),"
            " exact: d.querySelector('.signoff-exact') && d.querySelector('.signoff-exact').textContent,"
            " disabled: d.querySelector('button.signoff').disabled}; })()")

    def events(self):
        out = run("wait", "--review", self.review, "--after", "0", "--timeout", "5", env=self.env)
        return [json.loads(line) for line in out.splitlines()]

    def test_sign_off_on_now_opens_the_dialog_with_the_commit_and_each_check_and_signs_off(self):
        self.link(ticket(10, 61))
        self.browser.open(f"{self.lines['ready']}/?t={self.leader}")
        self.browser.wait_for(f"!!{TODO} && !!{TODO}.querySelector('.signoff-go')")
        row = self.browser.js(f"[{TODO}.querySelector('.todo-text').textContent,"
                              f" Array.from({TODO}.querySelectorAll('.todo-actions > *')).map(function (b) {{ return b.textContent; }}),"
                              f" {TODO}.querySelector('.todo-more').getAttribute('href')]")
        self.assertEqual(row, ["Sign off PR #61: Ticket 10", ["Open PR", "Sign off"],
                               "https://github.com/lcguid/agent-skills/pull/61"])
        self.browser.js(f"{TODO}.querySelector('.signoff-go').click()")
        self.browser.wait_for(f"{DIALOG}.open")
        self.assertEqual(self.dialog(), {
            "open": True, "title": "Sign off PR #61?", "pr": PR_TITLE, "summary": "All 3 checks passed on commit 2efab92.",
            "checks": ["green:Test Suite", "green:CI Checks", "green:Auto Label PR"],
            "exact": "Claude merges exactly commit 2efab92. A later push needs a new sign-off.", "disabled": False})
        self.assertEqual(self.browser.js(f"{DIALOG}.querySelector('code').title"), HEAD)
        self.browser.js(f"{DIALOG}.querySelector('button.signoff').click()")
        self.browser.wait_for(f"!{DIALOG}.open && !{TODO}")
        [event] = [e for e in self.events() if e["type"] == "signoff"]
        self.assertEqual((event["pr"], event["commit"]), (61, HEAD))

    def test_sign_off_is_disabled_while_a_check_runs_or_failed(self):
        self.link(ticket(10, 61, checks=[check_run("Test Suite"), check_run("Lint", None, "IN_PROGRESS")]),
                  ticket(11, 62, checks=[check_run("Test Suite", "FAILURE")]))
        self.browser.open(f"{self.lines['ready']}/?t={self.leader}")
        rows = "document.querySelectorAll('#your-turn [data-kind=\"signoff\"] .signoff-go')"
        self.browser.wait_for(f"{rows}.length === 2")
        self.browser.js(f"{rows}[0].click()")
        self.browser.wait_for(f"{DIALOG}.open")
        shown = self.dialog()
        self.assertEqual((shown["summary"], shown["checks"], shown["disabled"]),
                         ("1 of 2 checks still run on commit 2efab92. You can sign off when every check is green.",
                          ["green:Test Suite", "running:Lint"], True))
        self.browser.js(f"{DIALOG}.querySelector('button:not(.signoff)').click()")   # Cancel
        self.browser.wait_for(f"!{DIALOG}.open")
        self.browser.js(f"{rows}[1].click()")
        self.browser.wait_for(f"{DIALOG}.open")
        shown = self.dialog()
        self.assertEqual((shown["summary"], shown["disabled"]),
                         ("1 of 1 check failed on commit 2efab92. You can sign off when every check is green.", True))

    def test_the_progress_row_has_sign_off_and_then_says_who_signed_off_at_which_commit(self):
        self.link(ticket(10, 61))
        self.browser.open(f"{self.lines['ready']}/?t={self.leader}#progress")
        row = "document.querySelector('#tickets .ticket')"
        self.browser.wait_for(f"!!{row} && !!{row}.querySelector('.signoff-go')")
        self.assertEqual(self.browser.js(f"{row}.querySelector('.approval').textContent"), "Waits for your sign-off: PR #61")
        self.browser.js(f"{row}.querySelector('.signoff-go').click()")
        self.browser.wait_for(f"{DIALOG}.open")
        self.browser.js(f"{DIALOG}.querySelector('button.signoff').click()")
        signed = self.browser.wait_for(f"!{DIALOG}.open && !!{row}.querySelector('.approval.signed') &&"
                                       f" {row}.querySelector('.approval').textContent")
        self.assertEqual(signed, "You signed off PR #61 at commit 2efab92. Claude merges it.")
        self.assertIsNone(self.browser.js(f"{row}.querySelector('.signoff-go')"))

    def test_an_invited_person_sees_no_sign_off(self):
        self.link(ticket(10, 61))
        invited = json.loads(run("invite", "--review", self.review, "--name", "Ana", env=self.env))["link"]
        self.browser.open(invited + "#progress")
        row = "document.querySelector('#tickets .ticket')"
        self.browser.wait_for(f"!!{row} && !!{row}.querySelector('.approval')")
        self.assertEqual(self.browser.js(f"{row}.querySelector('.approval').textContent"),
                         "Waits for the leader's sign-off: PR #61")
        self.assertEqual(self.browser.js("document.querySelectorAll('.signoff-go').length"), 0)

    def test_sign_off_on_the_home_signs_off_in_the_review_with_its_leader_link(self):
        self.link(ticket(10, 61))
        self.browser.open(self.lines["home"])
        self.browser.wait_for(f"!!{TODO} && !!{TODO}.querySelector('.signoff-go')")
        self.assertEqual(self.browser.js(f"{TODO}.querySelector('.todo-text').textContent"),
                         "CSV export · Sign off PR #61: Ticket 10")
        self.browser.js(f"{TODO}.querySelector('.signoff-go').click()")
        self.browser.wait_for(f"{DIALOG}.open && !{DIALOG}.querySelector('button.signoff').disabled")
        self.browser.js(f"{DIALOG}.querySelector('button.signoff').click()")
        self.browser.wait_for(f"!{DIALOG}.open && !{TODO}")
        [event] = [e for e in self.events() if e["type"] == "signoff"]
        self.assertEqual((event["pr"], event["commit"]), (61, HEAD))


if __name__ == "__main__":
    unittest.main()
