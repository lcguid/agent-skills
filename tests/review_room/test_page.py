"""review-room: tests at seam 2, the page in headless Chromium.

Only behavior that exists only in the browser is tested here: a comment saved
on the page appears in place, under the item it is about, and Claude's reply
appears there too. Each test starts a real server and a real browser.
Locally a missing browser is a skip; in CI it is a failure, so seam 2 runs there.
"""
import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import unittest

import browser

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CLI = os.path.join(REPO, "skills", "review-room", "scripts", "review_room.py")
BROWSER = browser.find()
if BROWSER is None and os.environ.get("CI"):
    raise RuntimeError("no Chromium found in CI")

ROUND = {"blocks": [{"id": "stories", "type": "section", "title": "User stories",
                     "text": "What the leader needs.", "blocks": [
                         {"id": "stories-intro", "type": "paragraph", "text": "Each story is one item."},
                         {"id": "us-1", "type": "item", "text": "As the leader, I want a page, so that I read in a browser."},
                         {"id": "us-2", "type": "item", "text": "As the leader, I want to invite people."}]}]}

# Find the element of one block, and press a button inside it by its visible name.
HELPERS = """
function block(id) { return document.querySelector('[data-block="' + id + '"]'); }
function own(id) { var b = block(id); return Array.from(b.querySelectorAll('*')).filter(function (n) {
  return n.closest('[data-block]') === b; }); }
function press(id, name) { var btn = own(id).find(function (n) { return n.tagName === 'BUTTON' && n.textContent.trim() === name; });
  btn.dispatchEvent(new MouseEvent('mousedown', {bubbles: true})); btn.click(); return true; }
function ownText(id) { return own(id).map(function (n) { return n.children.length ? '' : n.textContent; }).join(' | '); }
"""


def run(*args, env):
    out = subprocess.run([sys.executable, "-I", CLI, *args], env=env, capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        raise AssertionError(f"review_room.py {' '.join(args)} failed: {out.stderr}")
    return out.stdout


def read_line(stream, timeout=10):
    ready, _, _ = select.select([stream], [], [], timeout)
    return stream.readline().decode() if ready else ""


@unittest.skipIf(BROWSER is None, "no Chromium found")
class ReviewPage(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="review-room-test-")
        self.env = dict(os.environ, REVIEW_ROOM_HOME=self.home)
        started = json.loads(run("new", "--topic", "CSV export", "--project", "demo", env=self.env))
        self.review, self.leader = started["review"], started["leader_token"]
        self.server = subprocess.Popen(
            [sys.executable, "-I", CLI, "serve", "--review", self.review, "--port", "0"],
            env=self.env, stdout=subprocess.PIPE, bufsize=0)
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.addCleanup(self.server.stdout.close)
        self.addCleanup(self.server.wait, timeout=10)
        self.addCleanup(self.server.terminate)
        self.base = read_line(self.server.stdout).split()[1]
        round_file = os.path.join(self.home, "round.json")
        with open(round_file, "w") as f:
            json.dump(ROUND, f)
        run("publish", "--review", self.review, "--file", round_file, env=self.env)
        self.browser = browser.Browser(BROWSER)
        self.addCleanup(self.browser.close)
        self.browser.open(f"{self.base}/?t={self.leader}")
        self.browser.wait_for("document.querySelector('[data-block=\"us-1\"]') !== null")

    def page(self, expression):
        return self.browser.js(HELPERS + expression)

    def wait(self, expression):
        return self.browser.wait_for(f"(function () {{ {HELPERS} return {expression}; }})()")

    def comments(self):
        return json.loads(run("comments", "--review", self.review, env=self.env))["comments"]

    def write_comment(self, block_id, text, button="Comment"):
        self.page(f"press('{block_id}', {json.dumps(button)})")
        self.wait(f"own('{block_id}').some(function (n) {{ return n.tagName === 'TEXTAREA'; }})")
        self.page(f"own('{block_id}').find(function (n) {{ return n.tagName === 'TEXTAREA'; }}).value = {json.dumps(text)};"
                  f"press('{block_id}', 'Save')")

    def test_a_comment_saved_on_one_user_story_appears_under_that_story(self):
        self.write_comment("us-1", "Which browser?")
        shown = self.wait("ownText('us-1').indexOf('Which browser?') >= 0 && ownText('us-1')")
        self.assertIn("Leader", shown)
        self.assertIn("round 1", shown)
        self.assertNotIn("Which browser?", self.page("ownText('us-2') + ownText('stories')"))
        self.assertEqual([(c["block"], c["text"]) for c in self.comments()], [("us-1", "Which browser?")])

    def test_a_comment_saved_on_a_section_appears_under_the_section(self):
        self.write_comment("stories", "Add a story for phones.", button="Comment on this section")
        self.wait("ownText('stories').indexOf('Add a story for phones.') >= 0")
        self.assertEqual(self.comments()[0]["block"], "stories")

    def test_a_comment_quotes_the_text_selected_in_the_item(self):
        self.page("var t = own('us-1').find(function (n) { return n.textContent.indexOf('read in a browser') >= 0 && !n.children.length; });"
                  "var at = t.textContent.indexOf('read in a browser'); var r = document.createRange();"
                  "r.setStart(t.firstChild, at); r.setEnd(t.firstChild, at + 'read in a browser'.length);"
                  "getSelection().removeAllRanges(); getSelection().addRange(r); true")
        self.write_comment("us-1", "Also on a phone?")
        self.wait("ownText('us-1').indexOf('Also on a phone?') >= 0")
        self.assertEqual(self.comments()[0]["quote"], "read in a browser")

    def test_claudes_reply_appears_in_place_without_a_reload(self):
        self.write_comment("us-1", "Which browser?")
        self.wait("ownText('us-1').indexOf('Which browser?') >= 0")
        run("reply", "--review", self.review, "--comment", self.comments()[0]["id"],
            "--text", "Any current browser.", env=self.env)
        shown = self.wait("ownText('us-1').indexOf('Any current browser.') >= 0 && ownText('us-1')")
        self.assertIn("Claude", shown)

    def test_a_comment_on_an_item_that_left_the_document_stays_on_the_page(self):
        self.write_comment("us-2", "Is this story still needed?")
        self.wait("ownText('us-2').indexOf('Is this story still needed?') >= 0")
        round_file = os.path.join(self.home, "round2.json")
        with open(round_file, "w") as f:
            json.dump({"blocks": [{"id": "stories", "type": "section", "title": "User stories",
                                   "blocks": [ROUND["blocks"][0]["blocks"][1]]}]}, f)
        run("publish", "--review", self.review, "--file", round_file, env=self.env)
        self.browser.open(f"{self.base}/?t={self.leader}")
        shown = self.wait("(function () { var n = document.getElementById('earlier');"
                          " return n && n.textContent.indexOf('Is this story still needed?') >= 0 && n.textContent; })()")
        self.assertIn("us-2", shown)


if __name__ == "__main__":
    unittest.main()
