"""review-room sign-offs (issue #102), at seam 1 (the server's HTTP interface) and seam 3 (Claude's commands).

A ticket's pull request that waits for the leader is a sign-off request. The ticket refresh reads its head commit
and its checks in the same gh query. Only the leader link signs off, only at the head commit, and only while every
check is green. A sign-off wakes Claude, and the server records it on GitHub with `gh pr comment`. A new head
commit voids it, and the request comes back. Each test starts a real server on a temporary data folder with a fake
gh first on the PATH.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from test_project import CLI, FAKE_GH, read_line

REPO = "lcguid/agent-skills"
HEAD = "2efab92" + "0" * 33
NEW_HEAD = "9c41d07" + "1" * 33
PR_TITLE = "fix(review-room): the note box has Save"


def check_run(name, conclusion="SUCCESS", status="COMPLETED"):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion}


def status_context(context, state="SUCCESS"):
    return {"__typename": "StatusContext", "context": context, "state": state}


GREEN = (check_run("Test Suite"), check_run("CI Checks"), check_run("Auto Label PR", "SKIPPED"))


def ticket(number, pr=None, head=HEAD, checks=GREEN, pr_state="OPEN", decision="REVIEW_REQUIRED", title=PR_TITLE):
    """A sub-issue as GitHub's answer holds it, with one pull request: its state in the list of every pull request,
    and its head commit and checks in the list of open ones."""
    prs = [] if pr is None else [{"number": pr, "state": pr_state, "isDraft": False, "reviewDecision": decision,
                                  "mergedAt": "2026-12-30T12:00:00Z" if pr_state == "MERGED" else None,
                                  "repository": {"nameWithOwner": REPO}}]
    opened = [] if pr is None or pr_state != "OPEN" else [
        {"number": pr, "title": title, "headRefOid": head,
         "statusCheckRollup": {"contexts": {"nodes": list(checks)}} if checks is not None else None}]
    return {"number": number, "title": f"Ticket {number}", "state": "CLOSED" if pr_state == "MERGED" else "OPEN",
            "closedAt": None, "repository": {"nameWithOwner": REPO}, "labels": {"nodes": []},
            "timelineItems": {"nodes": []}, "closedByPullRequestsReferences": {"nodes": prs},
            "openPullRequests": {"nodes": opened}}


class SignOffs(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="review-room-test-")
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.env = dict(os.environ, REVIEW_ROOM_HOME=self.home, PATH=FAKE_GH + os.pathsep + os.environ["PATH"],
                        REVIEW_ROOM_TICKETS_S="0.2", REVIEW_ROOM_GH_TIMEOUT_S="1")
        started = self.json_of("new", "--topic", "CSV export", "--project", "demo")
        self.review, self.leader, self.claude = started["review"], started["leader_token"], started["claude_token"]
        server = subprocess.Popen([sys.executable, "-I", CLI, "serve", "--review", self.review, "--port", "0"],
                                  env=self.env, stdout=subprocess.PIPE, bufsize=0)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait, timeout=10)
        self.addCleanup(server.terminate)
        lines = dict(read_line(server.stdout).split(maxsplit=1) for _ in range(3))
        self.base = lines["ready"].strip()
        self.origin = self.base.split("/r/")[0]
        self.home_token = lines["home"].strip().split("?t=", 1)[1]

    # Helpers

    def cli(self, *args):
        return subprocess.run([sys.executable, "-I", CLI, *args], env=self.env, capture_output=True, text=True,
                              timeout=30)

    def json_of(self, *args):
        out = self.cli(*args)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def call(self, path, payload=None, base=None):
        data = None if payload is None else json.dumps(payload).encode()
        req = urllib.request.Request((base or self.base) + path, data=data, method="GET" if data is None else "POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def gh_answers(self, *nodes):
        folder = os.path.join(self.home, "fake-gh")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "answer"), "w") as f:
            json.dump({"data": {"repository": {"issue": {"state": "OPEN", "subIssues": {"nodes": list(nodes)}}}}}, f)

    def gh_calls(self, first=None):
        try:
            with open(os.path.join(self.home, "fake-gh", "calls")) as f:
                calls = [json.loads(line) for line in f]
        except FileNotFoundError:
            return []
        return [c for c in calls if first is None or c[:1] == [first]]

    def link(self, *nodes):
        """Link the spec issue, and wait until the refresh shows these tickets."""
        self.gh_answers(*nodes)
        self.json_of("tickets", "--review", self.review, "--repo", REPO, "--spec", "101")
        return self.signoffs_when(lambda s: self.tickets()["list"] is not None)

    def tickets(self):
        return json.loads(self.call(f"/api/tickets?t={self.leader}")[1])

    def signoffs(self, token=None):
        status, body = self.call(f"/api/signoffs?t={token or self.leader}")
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def signoffs_when(self, check, timeout=10):
        end = time.monotonic() + timeout
        while True:
            shown = self.signoffs()
            if check(shown):
                return shown
            if time.monotonic() > end:
                self.fail(f"the sign-offs never reached the expected state: {shown}")
            time.sleep(0.05)

    def todos(self):
        return json.loads(self.call(f"/api/todos?t={self.leader}")[1])["todos"]

    def events(self):
        return json.loads(self.call(f"/api/events?t={self.leader}&after=0")[1])["events"]

    def sign_off(self, token=None, pr=61, commit=HEAD, repo=REPO):
        return self.call(f"/api/signoffs?t={self.leader if token is None else token}",
                         {"repo": repo, "pr": pr, "commit": commit})

    # The ticket refresh reads the head commit and the checks.

    def test_the_refresh_reads_each_pull_requests_head_commit_and_checks_in_the_same_query(self):
        self.link(ticket(10, 61))
        [request] = self.signoffs()["requests"]
        self.assertEqual(request, {
            "repo": REPO, "pr": 61, "url": f"https://github.com/{REPO}/pull/61", "title": PR_TITLE, "commit": HEAD,
            "checks": [{"name": "Test Suite", "state": "green"}, {"name": "CI Checks", "state": "green"},
                       {"name": "Auto Label PR", "state": "green"}],
            "checks_state": "green", "ticket": 10, "ticket_title": "Ticket 10"})
        calls = self.gh_calls()
        self.assertTrue(calls)
        self.assertTrue(all(c[:2] == ["api", "graphql"] for c in calls))   # one query per refresh, no other call
        query = calls[0][calls[0].index("-f") + 1]
        for field in ("headRefOid", "statusCheckRollup", "openPullRequests"):
            self.assertIn(field, query)

    def test_the_checks_count_as_green_running_red_or_none(self):
        self.link(ticket(10, 61),
                  ticket(11, 62, checks=[check_run("Test Suite"), check_run("Lint", None, "IN_PROGRESS")]),
                  ticket(12, 63, checks=[check_run("Test Suite", "FAILURE"), check_run("Lint", None, "QUEUED")]),
                  ticket(13, 64, checks=[status_context("ci/build", "PENDING")]),
                  ticket(14, 65, checks=[status_context("ci/build", "ERROR")]),
                  ticket(15, 66, checks=[]), ticket(16, 67, checks=None),
                  ticket(17, 68, checks=[check_run("Deploy", "CANCELLED")]))
        shown = {r["pr"]: r["checks_state"] for r in self.signoffs()["requests"]}
        self.assertEqual(shown, {61: "green", 62: "running", 63: "red", 64: "running", 65: "red", 66: "none",
                                 67: "none", 68: "red"})

    def test_a_head_commit_that_is_not_in_githubs_form_is_none(self):
        self.link(ticket(10, 61, head="not-a-sha; rm -rf /"))
        [request] = self.signoffs()["requests"]
        self.assertIsNone(request["commit"])
        self.assertEqual(self.sign_off(commit=HEAD)[0], 409)

    # The request on Now, on the Home and on the Progress row.

    def test_a_pull_request_that_waits_for_the_leader_is_a_sign_off_to_do_on_now_and_on_the_home(self):
        self.link(ticket(10, 61), ticket(11))
        [todo] = self.todos()
        self.assertEqual((todo["id"], todo["kind"], todo["found"], todo["text"], todo["link"]),
                         (f"found-pr-{REPO}-61", "signoff", True, "Sign off PR #61: Ticket 10",
                          f"https://github.com/{REPO}/pull/61"))
        self.assertEqual(todo["request"], self.signoffs()["requests"][0])
        home = json.loads(self.call(f"/api/home?t={self.home_token}", base=self.origin)[1])
        [lane] = home["reviews"]
        self.assertEqual([t["kind"] for t in lane["todos"]], ["signoff"])
        row = self.tickets()["list"][0]["needs_approval"]
        self.assertEqual((row["number"], row["commit"], row["checks_state"], row["signed_off"]),
                         (61, HEAD, "green", None))

    # Sign off.

    def test_the_leader_signs_off_a_green_pull_request_which_wakes_claude_and_posts_the_github_comment(self):
        self.link(ticket(10, 61))
        status, body = self.sign_off()
        self.assertEqual(status, 201, body)
        made = json.loads(body)
        self.assertEqual({k: made[k] for k in ("id", "repo", "pr", "commit", "kind", "by", "state", "title")},
                         {"id": "so1", "repo": REPO, "pr": 61, "commit": HEAD, "kind": "now", "by": "Leader",
                          "state": "valid", "title": PR_TITLE})
        [event] = [e for e in self.events() if e["type"] == "signoff"]
        self.assertEqual((event["signoff"], event["repo"], event["pr"], event["commit"], event["kind"]),
                         ("so1", REPO, 61, HEAD, "now"))
        out = self.cli("wait", "--review", self.review, "--after", "0", "--timeout", "5")
        self.assertIn('"type": "signoff"', out.stdout)
        shown = self.signoffs_when(lambda s: s["signoffs"][0]["comment"] == "posted")
        self.assertEqual(shown["requests"], [])   # the request leaves: Claude merges
        self.assertEqual(self.todos(), [])
        self.assertEqual(self.gh_calls("pr"), [["pr", "comment", "61", "--repo", REPO, "--body",
                                                f"Signed off in the review room by Leader for commit {HEAD}"]])
        signed = self.tickets()["list"][0]["needs_approval"]["signed_off"]
        self.assertEqual((signed["by"], signed["commit"]), ("Leader", HEAD))

    def test_claudes_signoffs_command_lists_the_requests_and_the_sign_offs_with_commits_and_states(self):
        self.link(ticket(10, 61), ticket(11, 62, head=NEW_HEAD))
        self.assertEqual(self.sign_off()[0], 201)
        listed = self.json_of("signoffs", "--review", self.review)
        self.assertEqual([(r["pr"], r["commit"]) for r in listed["requests"]], [(62, NEW_HEAD)])
        self.assertEqual([(s["id"], s["pr"], s["commit"], s["state"]) for s in listed["signoffs"]],
                         [("so1", 61, HEAD, "valid")])

    def test_a_failed_github_comment_is_recorded_and_the_sign_off_still_counts(self):
        self.link(ticket(10, 61))
        with open(os.path.join(self.home, "fake-gh", "fail-pr"), "w") as f:
            f.write("HTTP 403: Resource not accessible\n")
        self.assertEqual(self.sign_off()[0], 201)
        shown = self.signoffs_when(lambda s: s["signoffs"][0]["comment"] != "pending")["signoffs"][0]
        self.assertEqual((shown["comment"], shown["comment_error"], shown["state"]),
                         ("failed", "gh failed: HTTP 403: Resource not accessible", "valid"))

    def test_a_sign_off_is_refused_unless_every_check_is_green_at_the_head_commit_of_a_waiting_pull_request(self):
        self.link(ticket(10, 61, head=NEW_HEAD), ticket(11, 62, checks=[check_run("Lint", None, "IN_PROGRESS")]),
                  ticket(12, 63, checks=[check_run("Test Suite", "FAILURE")]), ticket(13, 64, checks=[]),
                  ticket(14, 65, decision="APPROVED"))
        cases = {
            "an old commit": (409, {"pr": 61, "commit": HEAD}, "new head commit"),
            "running checks": (409, {"pr": 62}, "Some checks still run"),
            "a failed check": (409, {"pr": 63}, "A check failed"),
            "no check yet": (409, {"pr": 64}, "No check has reported"),
            "a pull request that does not wait": (409, {"pr": 65}, "does not wait"),
            "an unknown pull request": (409, {"pr": 99}, "does not wait"),
            "a bad commit": (400, {"pr": 61, "commit": "HEAD"}, "40 hex digits"),
            "a bad repo": (400, {"pr": 61, "commit": NEW_HEAD, "repo": "-x/../y"}, "owner/name"),
            "no number": (400, {"pr": "61", "commit": NEW_HEAD}, "number"),
        }
        for name, (code, fields, why) in cases.items():
            with self.subTest(name):
                status, body = self.sign_off(**fields)
                self.assertEqual(status, code, body)
                self.assertIn(why, body)
        self.assertEqual(self.signoffs()["signoffs"], [])
        self.assertEqual([e for e in self.events() if e["type"] == "signoff"], [])
        self.assertEqual(self.gh_calls("pr"), [])

    def test_a_second_sign_off_of_the_same_commit_is_refused(self):
        self.link(ticket(10, 61))
        self.assertEqual(self.sign_off()[0], 201)
        status, body = self.sign_off()
        self.assertEqual(status, 409)
        self.assertIn("already signed off", body)
        self.assertEqual(len(self.signoffs()["signoffs"]), 1)

    # A push voids the sign-off; a merge ends it.

    def test_a_new_head_commit_voids_the_sign_off_and_the_request_returns(self):
        self.link(ticket(10, 61))
        self.assertEqual(self.sign_off()[0], 201)
        self.gh_answers(ticket(10, 61, head=NEW_HEAD))
        shown = self.signoffs_when(lambda s: s["signoffs"][0]["state"] != "valid")
        self.assertEqual(shown["signoffs"][0]["state"], "voided")
        self.assertIsNotNone(shown["signoffs"][0]["ended"])
        self.assertEqual([(r["pr"], r["commit"]) for r in shown["requests"]], [(61, NEW_HEAD)])
        [todo] = self.todos()
        self.assertEqual((todo["kind"], todo["request"]["commit"]), ("signoff", NEW_HEAD))
        self.assertIsNone(self.tickets()["list"][0]["needs_approval"]["signed_off"])
        self.assertEqual(self.sign_off(commit=NEW_HEAD)[0], 201)   # the leader signs off the new commit
        self.assertEqual([s["state"] for s in self.signoffs()["signoffs"]], ["voided", "valid"])

    def test_an_open_pull_request_whose_head_commit_the_refresh_did_not_read_voids_the_sign_off(self):
        self.link(ticket(10, 61))
        self.assertEqual(self.sign_off()[0], 201)
        unread = ticket(10, 61)
        unread["openPullRequests"] = {"nodes": []}   # for example a third open pull request of the ticket
        self.gh_answers(unread)
        shown = self.signoffs_when(lambda s: s["signoffs"][0]["state"] != "valid")
        self.assertEqual(shown["signoffs"][0]["state"], "voided")

    def test_a_merge_ends_the_sign_off_as_merged_and_a_closed_pull_request_voids_it(self):
        self.link(ticket(10, 61), ticket(11, 62))
        self.assertEqual(self.sign_off(pr=61)[0], 201)
        self.assertEqual(self.sign_off(pr=62)[0], 201)
        self.gh_answers(ticket(10, 61, pr_state="MERGED"), ticket(11, 62, pr_state="CLOSED"))
        shown = self.signoffs_when(lambda s: all(x["state"] != "valid" for x in s["signoffs"]))
        self.assertEqual([(s["pr"], s["state"]) for s in shown["signoffs"]], [(61, "merged"), (62, "voided")])
        self.assertEqual(shown["requests"], [])

    # Only the leader link signs off: role x action, allow and deny.

    def test_only_the_leader_link_signs_off_and_only_the_leader_and_claude_read_the_sign_offs(self):
        self.link(ticket(10, 61))
        invited = self.json_of("invite", "--review", self.review, "--name", "Ana")["link"].split("?t=", 1)[1]
        revoked_link = self.json_of("invite", "--review", self.review, "--name", "Bo")
        self.json_of("revoke", "--review", self.review, "--id", revoked_link["id"])
        revoked = revoked_link["link"].split("?t=", 1)[1]
        tokens = {"leader": self.leader, "claude": self.claude, "invited": invited, "revoked": revoked,
                  "wrong link": "not-a-token", "no link": "", "home link": self.home_token}
        allowed = {"read the sign-offs": {"leader", "claude"}, "sign off": {"leader"}}
        calls = {"read the sign-offs": lambda t: self.call(f"/api/signoffs?t={t}"),
                 "sign off": lambda t: self.sign_off(token=t)}

        def seen():
            return self.signoffs(), [e for e in self.events() if e["type"] == "signoff"], self.gh_calls("pr")

        for action, roles in allowed.items():
            for role in sorted(tokens, key=lambda r: r in roles):   # refused roles first
                with self.subTest(action=action, role=role):
                    before = seen()
                    status, body = calls[action](tokens[role])
                    if role in roles:
                        self.assertIn(status, (200, 201), body)
                    else:
                        self.assertEqual(status, 403, body)
                        self.assertEqual(seen(), before)
        self.assertEqual([s["by"] for s in self.signoffs()["signoffs"]], ["Leader"])

    def test_the_page_data_says_only_the_leader_may_sign_off(self):
        state = lambda token: json.loads(self.call(f"/api/state?t={token}")[1])["can"]
        invited = self.json_of("invite", "--review", self.review, "--name", "Ana")["link"].split("?t=", 1)[1]
        self.assertIn("sign_off", state(self.leader))
        self.assertNotIn("sign_off", state(self.claude))
        self.assertNotIn("sign_off", state(invited))
        self.assertIn("read_signoffs", state(self.claude))
        self.assertNotIn("read_signoffs", state(invited))


if __name__ == "__main__":
    unittest.main()
