"""review-room: tests at seam 2, the page in a headless browser.

Only behavior that exists only in the browser is tested here: a comment saved
on the page appears in place, under the item it is about, and Claude's reply
appears there too. Each test starts a real server and a real browser.
The browser is Chromium, or headless Firefox when local Chromium cannot load a
page from 127.0.0.1 (see browser.py). Locally a missing browser is a skip; in CI
it is a failure, so seam 2 runs there.
"""
import datetime
import json
import os
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import zlib

import browser

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CLI = os.path.join(REPO, "skills", "review-room", "scripts", "review_room.py")
FAKE_GH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_gh")
BROWSER = browser.choose()   # in CI: Chromium, or an error
print(f"page tests use {BROWSER or 'no browser: skipped'}", file=sys.stderr)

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
function marker(id) { return own(id).find(function (n) { return n.classList.contains('marker'); }); }
function threadText(id) { return Array.from(document.querySelectorAll('#rail .thread[data-for="' + id + '"]')).map(function (t) {
  return t.textContent; }).join(' | '); }
"""


def run(*args, env):
    out = subprocess.run([sys.executable, "-I", CLI, *args], env=env, capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        raise AssertionError(f"review_room.py {' '.join(args)} failed: {out.stderr}")
    return out.stdout


def read_line(stream, timeout=10):
    ready, _, _ = select.select([stream], [], [], timeout)
    return stream.readline().decode() if ready else ""


@unittest.skipIf(BROWSER is None, "no browser found")
class ReviewPage(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="review-room-test-")
        # A fake gh comes first on the PATH, so no test ever calls GitHub (see fake_gh/gh).
        self.env = dict(os.environ, REVIEW_ROOM_HOME=self.home, PATH=FAKE_GH + os.pathsep + os.environ["PATH"],
                        REVIEW_ROOM_TICKETS_S="0.2", REVIEW_ROOM_GH_TIMEOUT_S="1")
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
        self.browser = BROWSER.start()
        self.addCleanup(self.browser.close)
        self.open_review(f"{self.base}/?t={self.leader}")
        self.browser.wait_for("document.querySelector('[data-block=\"us-1\"]') !== null")

    def open_review(self, link):
        """Open a link, then its Review tab, the tab these tests read. The Now tab opens first."""
        self.browser.open(link)
        self.browser.wait_for("(function () { var t = document.getElementById('topic');"
                              " if (!t || t.textContent === 'Loading…') return false;"
                              " document.getElementById('tab-review').click(); return true; })()")

    def page(self, expression):
        return self.browser.js(HELPERS + expression)

    def wait(self, expression):
        return self.browser.wait_for(f"(function () {{ {HELPERS} return {expression}; }})()")

    def comments(self):
        return json.loads(run("comments", "--review", self.review, env=self.env))["comments"]

    # A new comment is written in the right rail: the "+" marker of a block opens the composer there.
    def write_comment(self, block_id, text):
        self.page(f"marker('{block_id}').click(); true")
        self.wait("!document.getElementById('composer').hidden && !!document.querySelector('#composer textarea')")
        self.page(f"document.querySelector('#composer textarea').value = {json.dumps(text)};"
                  " document.querySelector('#composer button[type=submit]').click(); true")

    def test_a_comment_saved_on_one_user_story_appears_in_the_thread_of_that_story(self):
        self.write_comment("us-1", "Which browser?")
        shown = self.wait("threadText('us-1').indexOf('Which browser?') >= 0 && threadText('us-1')")
        self.assertIn("Leader", shown)
        self.assertIn("round 1", shown)
        self.assertNotIn("Which browser?", self.page("threadText('us-2') + threadText('stories') + ownText('us-1')"))
        self.assertEqual(self.page("marker('us-1').textContent.trim()"), "1")
        self.assertEqual([(c["block"], c["text"]) for c in self.comments()], [("us-1", "Which browser?")])

    def test_a_comment_saved_on_a_section_appears_in_the_thread_of_the_section(self):
        self.write_comment("stories", "Add a story for phones.")
        self.wait("threadText('stories').indexOf('Add a story for phones.') >= 0")
        self.assertEqual(self.comments()[0]["block"], "stories")

    def test_a_comment_on_selection_quotes_the_text_selected_in_the_item(self):
        self.page("var t = own('us-1').find(function (n) { return n.textContent.indexOf('read in a browser') >= 0 && !n.children.length; });"
                  "var at = t.textContent.indexOf('read in a browser'); var r = document.createRange();"
                  "r.setStart(t.firstChild, at); r.setEnd(t.firstChild, at + 'read in a browser'.length);"
                  "getSelection().removeAllRanges(); getSelection().addRange(r); true")
        self.wait("!document.getElementById('sel-pop').hidden")
        self.assertEqual(self.page("document.getElementById('sel-pop').textContent"), "Comment on selection")
        self.page("document.getElementById('sel-pop').click(); true")
        self.wait("document.querySelector('#composer .quote').textContent === 'read in a browser'")
        self.page("document.querySelector('#composer textarea').value = 'Also on a phone?';"
                  " document.querySelector('#composer button[type=submit]').click(); true")
        self.wait("threadText('us-1').indexOf('Also on a phone?') >= 0")
        self.assertEqual(self.comments()[0]["quote"], "read in a browser")

    def test_claudes_reply_appears_in_the_thread_without_a_reload(self):
        self.write_comment("us-1", "Which browser?")
        self.wait("threadText('us-1').indexOf('Which browser?') >= 0")
        run("reply", "--review", self.review, "--comment", self.comments()[0]["id"],
            "--text", "Any current browser.", env=self.env)
        shown = self.wait("threadText('us-1').indexOf('Any current browser.') >= 0 && threadText('us-1')")
        self.assertIn("Claude", shown)

    def test_a_comment_on_an_item_that_left_the_document_stays_on_the_page(self):
        self.write_comment("us-2", "Is this story still needed?")
        self.wait("threadText('us-2').indexOf('Is this story still needed?') >= 0")
        round_file = os.path.join(self.home, "round2.json")
        with open(round_file, "w") as f:
            json.dump({"blocks": [{"id": "stories", "type": "section", "title": "User stories",
                                   "blocks": [ROUND["blocks"][0]["blocks"][1]]}]}, f)
        run("publish", "--review", self.review, "--file", round_file, env=self.env)
        self.open_review(f"{self.base}/?t={self.leader}")
        shown = self.wait("(function () { var n = document.getElementById('earlier');"
                          " return n && n.textContent.indexOf('Is this story still needed?') >= 0 && n.textContent; })()")
        self.assertIn("us-2", shown)

    def publish(self, round_, name="next.json"):
        round_file = os.path.join(self.home, name)
        with open(round_file, "w") as f:
            json.dump(round_, f)
        run("publish", "--review", self.review, "--file", round_file, env=self.env)

    def wait_command(self, *args):
        return subprocess.run([sys.executable, "-I", CLI, "wait", "--review", self.review, "--timeout", "5", *args],
                              env=self.env, capture_output=True, text=True, timeout=30)

    def submit_button(self):
        return ("Array.from(document.querySelectorAll('button')).find(function (b) {"
                " return b.textContent.trim() === 'Submit round to Claude'; })")

    def submit_dialog(self):
        return "document.getElementById('submit-dialog')"

    # "Submit round to Claude" opens a dialog that shows what Claude receives; its Submit sends the round.
    def submit_round(self):
        self.page(f"{self.submit_button()}.click(); true")
        self.wait(f"{self.submit_dialog()}.open")
        self.page(f"{self.submit_dialog()}.querySelector('button.primary').click(); true")

    def test_the_sticky_submit_button_records_a_submit_that_wakes_claude(self):
        self.assertEqual(self.page(f"getComputedStyle({self.submit_button()}.parentElement).position"), "sticky")
        self.submit_round()
        shown = self.wait("document.body.textContent.indexOf('Submitted. Claude is working on the next round.') >= 0"
                          " && document.body.textContent")
        self.assertNotIn("Submit round to Claude", shown)
        event = json.loads(self.wait_command("--after", "0").stdout)
        self.assertEqual((event["type"], event["round"]), ("submit", 1))

    def test_a_page_with_an_unsent_comment_shows_a_reload_bar_after_a_republish(self):
        self.assertFalse(self.page("document.body.textContent.indexOf('Show it now') >= 0"))
        self.page("marker('us-2').click(); true")
        self.wait("!!document.querySelector('#composer textarea')")
        self.page("document.querySelector('#composer textarea').value = 'Half a thought'; true")
        self.publish({"changes": ["Story 1 now names the phone."], "blocks": [
            {"id": "stories", "type": "section", "title": "User stories", "blocks": [
                {"id": "us-1", "type": "item", "text": "As the leader, I want a page on my phone."}]}]})
        bar = self.wait("(function () { var b = Array.from(document.querySelectorAll('[role=status]')).find("
                        "function (n) { return n.textContent.indexOf('round 2') >= 0; }); return b && b.textContent; })()")
        self.assertIn("Show it now", bar)
        self.assertEqual(self.page("ownText('us-1')").count("phone"), 0)   # the old round stays while the reader writes

    def test_after_a_reload_the_next_round_shows_what_changed_and_marks_new_items(self):
        self.publish({"changes": ["Story 1 now names the phone."], "blocks": [
            {"id": "stories", "type": "section", "title": "User stories", "text": "What the leader needs.", "blocks": [
                {"id": "us-1", "type": "item", "text": "As the leader, I want a page on my phone."},
                {"id": "us-2", "type": "item", "text": "As the leader, I want to invite people."}]}]})
        self.open_review(f"{self.base}/?t={self.leader}")
        self.wait("document.body.textContent.indexOf('Story 1 now names the phone.') >= 0")
        self.assertIn("What changed", self.page("document.body.textContent"))
        self.assertTrue(self.page("block('us-1').classList.contains('new') && ownText('us-1').indexOf('New') >= 0"))
        self.assertFalse(self.page("block('us-2').classList.contains('new')"))
        self.assertFalse(self.page("block('stories').classList.contains('new')"))

    # Question cards, the leader's pick, and "Next open question".

    @staticmethod
    def question(question_id, title):
        def option(option_id, label, risk):
            return {"id": option_id, "label": label, "example": f"For example, {label}.",
                    "weakness": f"The weakest point of {label}.",
                    "ratings": {"user_experience": 4, "correctness": 5, "risk": risk, "cost": 2}}
        return {"id": question_id, "type": "question", "title": title,
                "problem": f"The problem of {question_id}.", "decide": f"What you decide in {question_id}.",
                "why": f"Why {question_id} matters.",
                "options": [option("a", "Option A", 3), option("b", "Option B", 1)],
                "recommended": "b", "importance": "Decide carefully"}

    def open_questions_round(self, answered=()):
        self.publish({"blocks": [
            {"id": "first", "type": "section", "title": "First", "blocks": [
                self.question("q-1", "Question one?"), self.question("q-2", "Question two?")]},
            {"id": "second", "type": "section", "title": "Second", "blocks": [
                {"id": "note", "type": "paragraph", "text": "A note between the questions."},
                self.question("q-3", "Question three?")]}]})
        for question_id in answered:   # the leader picked these before the page opened
            self.post(f"/api/answers?t={self.leader}", {"question": question_id, "option": "a"})
        self.open_review(f"{self.base}/?t={self.leader}")
        self.wait("block('q-3') !== null")

    def post(self, path, payload):
        req = urllib.request.Request(self.base + path, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status

    def pick_on_page(self, question_id, option_id):
        self.page(f"block('{question_id}').querySelector('input[value=\"{option_id}\"]').click(); true")

    def answers(self):
        return json.loads(run("answers", "--review", self.review, env=self.env))["answers"]

    def next_button(self):
        return ("Array.from(document.querySelectorAll('#bar button')).find(function (b) {"
                " return b.textContent.indexOf('Next open question') === 0; })")

    def test_a_question_card_shows_every_field_and_marks_the_recommended_option(self):
        self.open_questions_round()
        shown = self.page("block('q-1').textContent")
        for want in ["Question one?", "Decide carefully", "The problem of q-1.", "What you decide in q-1.",
                     "Why q-1 matters.", "Option A", "For example, Option A.", "The weakest point of Option A.",
                     "Easy to use", "Gets it right", "Safe to do", "Cheap to build"]:
            self.assertIn(want, shown)
        recommended = self.page("Array.from(block('q-1').querySelectorAll('.option.recommended'))"
                                ".map(function (n) { return n.textContent; })")
        self.assertEqual(len(recommended), 1)
        self.assertIn("Option B", recommended[0])
        self.assertIn("Recommended", recommended[0])

    def test_a_context_first_card_shows_context_then_the_question_then_what_the_pick_changes(self):
        new = {k: v for k, v in self.question("q-new", "Which clock ends the month?").items()
               if k not in ("problem", "decide", "why")}
        new.update(context="The month total shows in the finance file. Today each store uses its own clock. "
                           "For example, a sale at 23:30 in Vancouver counts in the next month in Toronto.",
                   changes="Which sales count in each month, and the totals finance reads.")
        self.publish({"blocks": [{"id": "s", "type": "section", "title": "Cards", "blocks": [
            new, self.question("q-old", "An old card?")]}]})
        self.open_review(f"{self.base}/?t={self.leader}")
        self.wait("block('q-old') !== null")
        shown = self.page("block('q-new').textContent")
        order = ["Context", "a sale at 23:30 in Vancouver", "Which clock ends the month?",
                 "What your pick changes", "the totals finance reads.", "Option A"]
        places = [shown.find(want) for want in order]
        self.assertNotIn(-1, places, shown)
        self.assertEqual(places, sorted(places), shown)
        self.assertEqual(self.page("block('q-new').querySelector('h3').textContent"), "Which clock ends the month?")
        old = self.page("block('q-old').textContent")
        for want in ["Problem", "The problem of q-old.", "You decide", "Why it matters", "Why q-old matters."]:
            self.assertIn(want, old)
        for never in ["Context", "What your pick changes"]:
            self.assertNotIn(never, old)

    def test_the_leaders_pick_is_stored_and_shown_and_a_new_pick_replaces_it(self):
        self.open_questions_round()
        self.pick_on_page("q-1", "a")
        self.wait("ownText('q-1').indexOf('Your pick: Option A') >= 0")
        self.assertEqual([(a["question"], a["option"]) for a in self.answers()], [("q-1", "a")])
        self.pick_on_page("q-1", "b")
        self.wait("ownText('q-1').indexOf('Your pick: Option B') >= 0")
        self.assertEqual([(a["question"], a["option"]) for a in self.answers()], [("q-1", "b")])
        self.open_review(f"{self.base}/?t={self.leader}")   # the pick survives a reload
        self.wait("block('q-1') && block('q-1').querySelector('input[value=\"b\"]').checked"
                  " && ownText('q-1').indexOf('Your pick: Option B') >= 0")

    def test_next_open_question_visits_each_unanswered_card_in_turn_and_shows_the_count(self):
        self.open_questions_round(answered=["q-2"])
        self.assertEqual(self.page(f"getComputedStyle({self.next_button()}.closest('.bar')).position"), "sticky")
        self.assertIn("2", self.page(f"{self.next_button()}.textContent"))
        visited = []
        for _ in range(3):
            self.page(f"{self.next_button()}.click(); true")
            visited.append(self.page("document.activeElement.closest('[data-block]').dataset.block"))
        self.assertEqual(visited, ["q-1", "q-3", "q-1"])
        self.pick_on_page("q-1", "a")
        self.wait(f"{self.next_button()}.textContent.indexOf('1') >= 0")
        self.page(f"{self.next_button()}.click(); true")
        self.assertEqual(self.page("document.activeElement.closest('[data-block]').dataset.block"), "q-3")
        self.pick_on_page("q-3", "b")
        self.wait("document.getElementById('bar').textContent.indexOf('Every question has an answer.') >= 0")
        self.assertIsNone(self.page(self.next_button()))


    # An invited person, on their own secret link.

    def open_as_invited(self, name="Ana"):
        link = json.loads(run("invite", "--review", self.review, "--name", name, env=self.env))["link"]
        self.open_review(link)
        self.wait("document.getElementById('meta').textContent.indexOf('Reading as " + name + "') >= 0")

    def test_an_invited_person_comments_and_replies_under_their_name(self):
        self.open_as_invited()
        self.write_comment("us-1", "Phones too?")
        shown = self.wait("threadText('us-1').indexOf('Phones too?') >= 0 && threadText('us-1')")
        self.assertIn("Ana", shown)
        thread = "document.querySelector('#rail .thread[data-for=\"us-1\"]')"
        self.page(f"{thread}.querySelector('.t-anchor').click(); true")
        self.wait(f"{thread}.hasAttribute('data-active') && !!{thread}.querySelector('textarea')")
        self.page(f"{thread}.querySelector('textarea').value = 'Or tablets.';"
                  f" {thread}.querySelector('.reply-form button[type=submit]').click(); true")
        self.wait("threadText('us-1').indexOf('Or tablets.') >= 0")
        [comment] = self.comments()
        self.assertEqual((comment["author"], comment["text"]), ("Ana", "Phones too?"))
        self.assertEqual([(r["author"], r["text"]) for r in comment["replies"]], [("Ana", "Or tablets.")])

    def test_an_invited_person_sees_the_leaders_pick_but_cannot_pick_or_submit(self):
        self.publish({"blocks": [{"id": "first", "type": "section", "title": "First", "blocks": [
            self.question("q-1", "Question one?")]}]})
        self.post(f"/api/answers?t={self.leader}", {"question": "q-1", "option": "a"})
        self.open_as_invited()
        self.assertEqual(self.page("block('q-1').querySelectorAll('input').length"), 0)
        self.assertIn("The leader picked: Option A", self.page("ownText('q-1')"))
        self.assertIsNone(self.page(self.submit_button()))
        self.assertTrue(self.page("marker('q-1').classList.contains('add')"))

    # The state of the round: closed comments, a blind round, and a submit, shown to everyone.

    def bar_text(self):
        return "document.getElementById('bar').textContent"

    def press_in_bar(self, name):
        self.page("Array.from(document.querySelectorAll('#bar button')).find(function (b) {"
                  f" return b.textContent.trim() === {json.dumps(name)}; }}).click(); true")

    def state(self):
        with urllib.request.urlopen(f"{self.base}/api/state?t={self.leader}", timeout=10) as r:
            return json.loads(r.read())

    def state_when(self, ready):
        """The server state once ready(state) is true, or as it is after 5 s."""
        for _ in range(50):
            got = self.state()
            if ready(got):
                break
            time.sleep(0.1)
        return got

    def test_the_leader_closes_and_reopens_comments_with_a_button_in_the_bar(self):
        self.assertIn("Comments are open.", self.page(self.bar_text()))
        self.press_in_bar("Close comments")
        self.wait(f"{self.bar_text()}.indexOf('Comments are closed.') >= 0")
        self.assertEqual(self.state()["comments"], "closed")
        self.press_in_bar("Reopen comments")
        self.wait(f"{self.bar_text()}.indexOf('Comments are open.') >= 0")
        self.assertEqual(self.state()["comments"], "open")

    def test_the_leader_makes_the_round_blind_with_a_button_in_the_bar(self):
        self.press_in_bar("Make this round blind")
        self.wait(f"{self.bar_text()}.indexOf('This round is blind.') >= 0")
        self.assertTrue(self.state()["blind"])
        self.press_in_bar("End blind")
        self.wait(f"{self.bar_text()}.indexOf('This round is blind.') < 0")
        self.assertFalse(self.state()["blind"])

    def test_an_invited_page_that_is_open_sees_comments_close_and_loses_its_comment_buttons(self):
        self.open_as_invited()
        self.assertTrue(self.page("marker('us-1').classList.contains('add')"))
        self.assertIsNone(self.page("Array.from(document.querySelectorAll('#bar button')).find(function (b) {"
                                    " return b.textContent.trim() === 'Close comments'; })"))
        run("round", "--review", self.review, "--comments", "closed", "--blind", "on", env=self.env)
        shown = self.wait(f"{self.bar_text()}.indexOf('Comments are closed.') >= 0 && {self.bar_text()}")
        self.assertIn("This round is blind.", shown)
        self.wait("!marker('us-1')")

    def test_an_invited_page_that_is_open_sees_the_leaders_new_pick_without_a_reload(self):
        self.publish({"blocks": [{"id": "first", "type": "section", "title": "First", "blocks": [
            self.question("q-1", "Question one?")]}]})
        self.open_as_invited()
        self.assertIn("No option picked yet.", self.page("ownText('q-1')"))
        self.post(f"/api/answers?t={self.leader}", {"question": "q-1", "option": "b"})
        self.wait("ownText('q-1').indexOf('The leader picked: Option B') >= 0")

    def test_after_a_submit_the_page_says_so_and_takes_no_more_comments(self):
        self.submit_round()
        shown = self.wait(f"{self.bar_text()}.indexOf('Round 1 is submitted.') >= 0 && {self.bar_text()}")
        self.assertNotIn("Close comments", shown)
        self.wait("!marker('us-1')")

    def tick_in_bar(self, label):
        self.page("Array.from(document.querySelectorAll('#bar label')).find(function (l) {"
                  f" return l.textContent.trim() === {json.dumps(label)}; }}).querySelector('input').click(); true")

    def test_the_leader_keeps_comments_closed_and_the_round_blind_and_the_next_round_starts_so(self):
        self.submit_round()
        self.wait(f"{self.bar_text()}.indexOf('Round 1 is submitted.') >= 0 && {self.bar_text()}.indexOf('In the next round:') >= 0")
        self.tick_in_bar("Keep comments closed")
        self.wait("!!document.querySelector('#bar .next-round input:checked')")
        self.tick_in_bar("Keep the round blind")
        self.wait("document.querySelectorAll('#bar .next-round input:checked').length === 2")
        # A box shows its tick at once; the server has the choice only when each request lands.
        chosen = {"comments": "closed", "blind": True}
        self.assertEqual(self.state_when(lambda s: s["next_round"] == chosen)["next_round"], chosen)
        self.publish(ROUND)
        self.open_as_invited()
        shown = self.wait(f"{self.bar_text()}.indexOf('Comments are closed.') >= 0 && {self.bar_text()}")
        self.assertIn("This round is blind.", shown)
        self.assertIsNone(self.page("document.querySelector('#bar .next-round')"))
        self.assertFalse(self.page("!!marker('us-1')"))

    def test_without_a_choice_the_next_round_opens_and_an_invited_page_has_no_choice(self):
        self.assertFalse(self.page("document.querySelector('#bar .next-round input:checked') !== null"))
        self.assertEqual(self.page("document.querySelectorAll('#bar .next-round input').length"), 2)
        self.open_as_invited()
        self.assertIsNone(self.page("document.querySelector('#bar .next-round')"))
        self.publish(ROUND)
        self.open_review(f"{self.base}/?t={self.leader}")
        self.wait(f"{self.bar_text()}.indexOf('Comments are open.') >= 0")

    # Votes, "I'm done reviewing", and the leader's activity panel.

    def invite_link(self, name):
        return json.loads(run("invite", "--review", self.review, "--name", name, env=self.env))["link"]

    def votes(self):
        return json.loads(run("votes", "--review", self.review, env=self.env))["votes"]

    def option_text(self, question_id, option_id):
        return (f"Array.from(block('{question_id}').querySelectorAll('.option')).find(function (n) {{"
                f" return n.dataset.option === '{option_id}'; }}).textContent")

    def test_an_invited_person_votes_on_an_option_and_the_count_shows_their_name(self):
        self.publish({"blocks": [{"id": "first", "type": "section", "title": "First", "blocks": [
            self.question("q-1", "Question one?")]}]})
        self.open_as_invited()
        self.assertIn("The leader's pick decides", self.page("ownText('q-1')"))
        self.page("block('q-1').querySelector('.option[data-option=\"a\"] button.vote').click(); true")
        shown = self.wait(f"{self.option_text('q-1', 'a')}.indexOf('1 vote: Ana') >= 0 && {self.option_text('q-1', 'a')}")
        self.assertIn("Your vote", shown)
        self.assertEqual([(v["author"], v["option"]) for v in self.votes()], [("Ana", "a")])
        self.page("block('q-1').querySelector('.option[data-option=\"b\"] button.vote').click(); true")
        self.wait(f"{self.option_text('q-1', 'b')}.indexOf('1 vote: Ana') >= 0")
        self.assertNotIn("Ana", self.page(self.option_text("q-1", "a")))

    def test_a_new_link_with_the_same_name_does_not_take_the_old_links_vote_as_its_own(self):
        self.publish({"blocks": [{"id": "first", "type": "section", "title": "First", "blocks": [
            self.question("q-1", "Question one?")]}]})
        old = self.invite_link("Ana").split("?t=")[1]
        self.post(f"/api/votes?t={old}", {"question": "q-1", "option": "a"})
        self.post(f"/api/invites/i1/revoke?t={self.leader}", {})
        self.open_as_invited("Ana")
        shown = self.wait(f"block('q-1') && {self.option_text('q-1', 'a')}.indexOf('1 vote: Ana') >= 0"
                          f" && {self.option_text('q-1', 'a')}")
        self.assertNotIn("Your vote", shown)
        self.assertEqual(self.page("block('q-1').querySelectorAll('button.vote').length"), 2)

    def test_the_leader_sees_vote_counts_with_names_but_cannot_vote(self):
        self.publish({"blocks": [{"id": "first", "type": "section", "title": "First", "blocks": [
            self.question("q-1", "Question one?")]}]})
        for name in ["Ana", "Ben"]:
            token = self.invite_link(name).split("?t=")[1]
            self.post(f"/api/votes?t={token}", {"question": "q-1", "option": "b"})
        self.open_review(f"{self.base}/?t={self.leader}")
        self.wait(f"block('q-1') && {self.option_text('q-1', 'b')}.indexOf('2 votes: Ana, Ben') >= 0")
        self.assertEqual(self.page("block('q-1').querySelectorAll('button.vote').length"), 0)

    def test_an_invited_person_marks_done_reviewing_and_can_undo_it(self):
        self.open_as_invited()
        self.press_in_bar("I'm done reviewing")
        self.wait(f"{self.bar_text()}.indexOf('You are done reviewing round 1.') >= 0")
        with urllib.request.urlopen(f"{self.base}/api/activity?t={self.leader}", timeout=10) as r:
            people = {p["name"]: p for p in json.loads(r.read())["people"]}
        self.assertTrue(people["Ana"]["done"])
        self.press_in_bar("Undo")
        self.wait(f"{self.bar_text()}.indexOf(\"I'm done reviewing\") >= 0")

    def activity_text(self):
        return "((document.getElementById('activity') || {}).textContent || '')"

    def test_the_leaders_activity_panel_lists_comments_and_votes_newest_first_and_jumps_to_the_item(self):
        self.publish({"blocks": [{"id": "first", "type": "section", "title": "First", "blocks": [
            {"id": "us-1", "type": "item", "text": "A story."}, self.question("q-1", "Question one?")]}]})
        ana = self.invite_link("Ana").split("?t=")[1]
        self.post(f"/api/comments?t={ana}", {"block": "us-1", "text": "Phones too?"})
        self.post(f"/api/votes?t={ana}", {"question": "q-1", "option": "a"})
        self.open_review(f"{self.base}/?t={self.leader}")
        self.wait(f"{self.activity_text()}.indexOf('Phones too?') >= 0")
        entries = self.page("Array.from(document.querySelectorAll('#activity .entry')).map(function (n) {"
                            " return n.textContent; })")
        self.assertEqual(len(entries), 2)
        self.assertIn("Ana voted for Option A", entries[0])
        self.assertIn("Ana commented", entries[1])
        self.page("document.querySelectorAll('#activity .entry')[1].click(); true")
        self.assertEqual(self.page("document.activeElement.closest('[data-block]').dataset.block"), "us-1")
        self.post(f"/api/comments?t={ana}", {"block": "us-1", "text": "And tablets?"})   # no reload needed
        self.wait("document.querySelector('#activity .entry').textContent.indexOf('And tablets?') >= 0")

    def test_the_leader_sees_who_has_the_page_open_and_who_is_done(self):
        ana = self.invite_link("Ana").split("?t=")[1]
        self.invite_link("Ben")
        self.post(f"/api/presence?t={ana}", {})
        self.post(f"/api/done?t={ana}", {"round": 1, "done": True})
        shown = self.wait(f"{self.activity_text()}.indexOf('Ana') >= 0 && {self.activity_text()}")
        rows = self.page("Array.from(document.querySelectorAll('#activity .person')).map(function (n) {"
                         " return n.textContent; })")
        [ana_row] = [r for r in rows if "Ana" in r]
        [ben_row] = [r for r in rows if "Ben" in r]
        self.assertIn("on the page now", ana_row)
        self.assertIn("done reviewing", ana_row)
        self.assertIn("not on the page", ben_row)
        self.assertIn("still reviewing", ben_row)
        self.assertIn("Leader", shown)   # the leader's own page counts too

    def test_an_invited_person_has_no_activity_panel(self):
        self.open_as_invited()
        self.assertFalse(self.page("!!document.getElementById('activity') && !document.getElementById('activity').hidden"))


    # The final input: the leader's box with Claude's draft, the left-out points, the preview, and the
    # status of each comment after submit.

    def final_text(self):
        return "((document.getElementById('final') || {}).textContent || '')"

    def draft(self, draft):
        draft_file = os.path.join(self.home, "draft.json")
        with open(draft_file, "w") as f:
            json.dump(draft, f)
        run("draft", "--review", self.review, "--file", draft_file, env=self.env)

    def press_in_final(self, name, nth=0):
        self.page("Array.from(document.querySelectorAll('#final button')).filter(function (b) {"
                  f" return b.textContent.trim() === {json.dumps(name)}; }})[{nth}].click(); true")

    def preview(self):
        return "document.querySelector('#final .preview').textContent"

    def comment_from(self, name, block_id, text):
        token = self.invite_link(name).split("?t=")[1]
        self.post(f"/api/comments?t={token}", {"block": block_id, "text": text})
        return token

    def test_claudes_draft_appears_in_the_leaders_box_and_the_preview_follows_each_decision(self):
        self.comment_from("Ana", "us-1", "Phones too?")
        self.comment_from("Ben", "us-2", "Keep the column order.")
        self.wait(f"{self.final_text()}.indexOf('Final input') >= 0")
        self.draft({"summary": "Ana asks for phones.", "covers": ["c1"],
                    "left_out": [{"text": "Ben: keep the column order.", "comments": ["c2"]}]})
        self.wait("document.querySelector('#final textarea').value === 'Ana asks for phones.'")   # no reload
        self.assertIn("Ben: keep the column order.", self.page(self.final_text()))
        self.assertEqual(self.page(self.preview()), "Ana asks for phones.")
        self.press_in_final("Add to my input")
        self.wait(f"{self.preview()}.indexOf('- Ben: keep the column order.') >= 0")
        self.page("var box = document.querySelector('#final textarea'); box.value = 'Phones first.'; true")
        self.press_in_final("Save")
        shown = self.wait(f"{self.preview()}.indexOf('Phones first.') === 0 && {self.preview()}")
        self.assertEqual(shown, "Phones first.\n\nPoints added from the left-out list:\n- Ben: keep the column order.")
        self.submit_round()
        self.wait(f"{self.bar_text()}.indexOf('Submitted.') >= 0")
        event = json.loads(self.wait_command("--after", "0").stdout)
        self.assertEqual(event["input"], shown)
        # The submit changes what the leader may do, so the page draws itself again; the new box keeps the text.
        self.page("document.querySelector('#final textarea').dataset.before = 'submit'; true")
        box = self.wait("(function () { var b = document.querySelector('#final textarea');"
                        " return b && !b.dataset.before && b.readOnly ? ['rebuilt', b.value] : false; })()")
        self.assertEqual(box, ["rebuilt", "Phones first."])

    def test_submit_with_an_open_left_out_point_is_refused_and_the_page_says_why(self):
        self.comment_from("Ana", "us-1", "Phones too?")
        self.draft({"summary": "Nothing yet."})
        self.wait(f"{self.final_text()}.indexOf('Ana: Phones too?') >= 0")
        self.submit_round()
        self.wait(f"{self.submit_dialog()}.textContent.indexOf('left-out point') >= 0")
        self.assertTrue(self.page(f"{self.submit_dialog()}.open"))
        self.assertNotIn("Submitted.", self.page(self.bar_text()))
        self.page(f"{self.submit_dialog()}.querySelector('button:not(.primary)').click(); true")
        self.press_in_final("Dismiss")
        self.wait(f"{self.final_text()}.indexOf('Dismissed') >= 0")
        self.submit_round()
        self.wait(f"{self.bar_text()}.indexOf('Submitted.') >= 0")

    def test_unsaved_text_is_saved_and_shown_in_the_submit_dialog_before_it_is_submitted(self):
        self.draft({"summary": "Draft text."})
        self.wait("document.querySelector('#final textarea').value === 'Draft text.'")
        self.page("document.querySelector('#final textarea').value = 'My last words.'; true")
        self.page(f"{self.submit_button()}.click(); true")
        self.wait(f"{self.submit_dialog()}.open && {self.submit_dialog()}.querySelector('.preview').textContent === 'My last words.'"
                  f" && {self.preview()} === 'My last words.'")
        self.assertNotIn("Submitted.", self.page(self.bar_text()))
        self.page(f"{self.submit_dialog()}.querySelector('button.primary').click(); true")
        self.wait(f"{self.bar_text()}.indexOf('Submitted.') >= 0")
        self.assertEqual(json.loads(self.wait_command("--after", "0").stdout)["input"], "My last words.")

    def test_after_submit_an_invited_person_sees_whether_each_comment_is_in_the_final_input(self):
        ana = self.comment_from("Ana", "us-1", "Phones too?")
        self.post(f"/api/comments?t={ana}", {"block": "us-2", "text": "Not needed."})
        self.draft({"summary": "Ana asks for phones.", "covers": ["c1"]})
        self.post(f"/api/final/left-out/l1?t={self.leader}", {"round": 1, "state": "dismissed"})
        self.open_review(f"{self.base}/?t={ana}")
        self.wait("threadText('us-1').indexOf('Phones too?') >= 0")
        self.assertNotIn("In the final input", self.page("threadText('us-1')"))
        self.post(f"/api/submit?t={self.leader}", {"round": 1})
        self.wait("threadText('us-1').indexOf('In the final input') >= 0")   # no reload
        self.wait("threadText('us-2').indexOf('Not included') >= 0")
        self.assertIsNone(self.page("document.querySelector('#final textarea')"))

    def test_an_invited_person_has_no_final_input_box(self):
        self.draft({"summary": "Draft text."})
        self.open_as_invited()
        self.assertFalse(self.page("!!document.getElementById('final') && !document.getElementById('final').hidden"))

    # The chat with Claude, and Apply for a change that Claude proposes.

    def chat_text(self):
        return "((document.getElementById('chat') || {}).textContent || '')"

    def press_in_chat(self, name):
        self.page("Array.from(document.querySelectorAll('#chat button')).find(function (b) {"
                  f" return b.textContent.trim() === {json.dumps(name)}; }}).click(); true")

    def claude_says(self, text, proposal=None):
        args = ["say", "--review", self.review, "--text", text]
        if proposal is not None:
            proposal_file = os.path.join(self.home, "proposal.json")
            with open(proposal_file, "w") as f:
                json.dump(proposal, f)
            args += ["--propose", proposal_file]
        run(*args, env=self.env)

    def test_the_leader_asks_in_the_chat_and_claudes_answer_appears_without_a_reload(self):
        self.wait("!!document.querySelector('#chat textarea')")
        self.page("document.querySelector('#chat textarea').value = 'What does story 1 mean?'; true")
        self.press_in_chat("Send")
        self.wait(f"{self.chat_text()}.indexOf('What does story 1 mean?') >= 0")
        event = json.loads(self.wait_command("--after", "0").stdout)   # the message woke Claude
        self.assertEqual((event["type"], event["text"]), ("chat", "What does story 1 mean?"))
        self.assertEqual(self.page("document.querySelector('#chat textarea').value"), "")
        self.claude_says("It means a page in a browser.")
        shown = self.wait(f"{self.chat_text()}.indexOf('It means a page in a browser.') >= 0 && {self.chat_text()}")
        self.assertIn("Claude", shown)

    def test_apply_changes_the_page_only_when_the_leader_clicks_it_and_marks_the_item_updated(self):
        self.claude_says("I can say story 1 more clearly.",
                         {"blocks": [{"id": "us-1", "text": "As the leader, I want a web page."}]})
        shown = self.wait(f"{self.chat_text()}.indexOf('As the leader, I want a web page.') >= 0 && {self.chat_text()}")
        self.assertIn("Apply", shown)
        self.assertNotIn("a web page", self.page("ownText('us-1')"))   # nothing changes before Apply
        self.press_in_chat("Apply")
        self.wait("ownText('us-1').indexOf('As the leader, I want a web page.') >= 0")
        self.assertTrue(self.page("block('us-1').classList.contains('updated') && ownText('us-1').indexOf('Updated') >= 0"))
        self.assertFalse(self.page("block('us-2').classList.contains('updated')"))
        self.wait(f"{self.chat_text()}.indexOf('Applied') >= 0")
        self.assertFalse(self.page("Array.from(document.querySelectorAll('#chat button')).some(function (b) {"
                                   " return b.textContent.trim() === 'Apply'; })"))

    def test_an_open_invited_page_offers_a_reload_after_the_leader_applies_a_change(self):
        self.claude_says("Clearer.", {"blocks": [{"id": "us-1", "text": "As the leader, I want a web page."}]})
        self.open_as_invited()
        self.post(f"/api/chat/m1/apply?t={self.leader}", {})
        shown = self.wait(f"{self.bar_text()}.indexOf('Reload') >= 0 && {self.bar_text()}")
        self.assertIn("The leader applied a change", shown)
        self.press_in_bar("Reload")
        self.wait("ownText('us-1').indexOf('As the leader, I want a web page.') >= 0 && ownText('us-1').indexOf('Updated') >= 0")

    def test_an_invited_person_has_no_chat(self):
        self.claude_says("An answer for the leader only.")
        self.open_as_invited()
        self.assertFalse(self.page("!!document.getElementById('chat') && !document.getElementById('chat').hidden"))
        self.assertNotIn("An answer for the leader only.", self.page("document.body.textContent"))

    # Diagrams: a hand-drawn SVG and a Mermaid diagram render in place, in both themes, and the leader
    # asks Claude to improve a Mermaid diagram.

    SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 120">'
           '<rect class="actor" x="10" y="40" width="100" height="40" rx="6"/>'
           '<text x="60" y="60" text-anchor="middle">Leader &lt;img src=x onerror="window.pwned = 1"&gt;</text>'
           '<line class="line" x1="110" y1="60" x2="200" y2="60"/>'
           '<rect class="store" x="200" y="40" width="100" height="40"/></svg>')
    MERMAID = ("flowchart LR\n  page[Page] -->|submit| server(Server):::service\n"
               "  server --> log[(events.log)]:::store\n  log --> bad[\"<img src=x onerror=window.pwned=1>\"]")

    def diagrams_round(self):
        self.publish({"blocks": [{"id": "design", "type": "section", "title": "Design", "blocks": [
            {"id": "d-svg", "type": "diagram", "title": "The parts", "svg": self.SVG, "caption": "Two parts."},
            {"id": "d-big", "type": "diagram", "title": "The flow", "mermaid": self.MERMAID}]}]})

    def open_diagrams(self, link=None):
        self.diagrams_round()
        self.open_review(link or f"{self.base}/?t={self.leader}")
        self.wait("!!block('d-big') && !!block('d-big').querySelector('svg')")

    def theme(self, scheme):
        """The reader's system theme, with the page's toggle on "System", so the page follows it."""
        self.browser.send("Emulation.setEmulatedMedia",
                          {"features": [{"name": "prefers-color-scheme", "value": scheme}]})
        self.page("document.querySelector('#theme input[value=system]').click(); true")

    def colours(self):
        return self.page("(function () { var svg = block('d-svg').querySelector('svg');"
                         " function c(sel, p) { return getComputedStyle(svg.querySelector(sel))[p]; }"
                         " return [c('rect.actor', 'fill'), c('rect.actor', 'stroke'), c('rect.store', 'fill'),"
                         " c('text', 'fill')]; })()")

    def test_a_hand_drawn_svg_diagram_renders_in_place_in_the_light_and_the_dark_theme(self):
        self.open_diagrams()
        self.theme("light")
        shown = self.page("(function () { var svg = block('d-svg').querySelector('.drawing svg');"
                          " return [svg.namespaceURI, svg.getAttribute('aria-label'), svg.getBoundingClientRect().width > 0,"
                          " svg.querySelectorAll('rect').length, block('d-svg').textContent]; })()")
        self.assertEqual(shown[:4], ["http://www.w3.org/2000/svg", "The parts", True, 2])
        for want in ["The parts", "Two parts.", 'Leader <img src=x onerror="window.pwned = 1">']:
            self.assertIn(want, shown[4])
        light = self.colours()
        self.theme("dark")
        dark = self.colours()
        for before, after in zip(light, dark):
            self.assertNotEqual(before, after)   # every role colour and the text follow the theme
        self.assertNotEqual(light[0], "rgb(0, 0, 0)")
        self.assertFalse(self.page("Array.from(block('d-svg').querySelectorAll('button')).some(function (b) {"
                                   " return b.textContent.trim() === 'Improve this diagram'; })"))

    def test_a_mermaid_diagram_renders_as_boxes_and_arrows_with_its_labels(self):
        self.open_diagrams()
        shown = self.page("(function () { var svg = block('d-big').querySelector('.drawing svg');"
                          " return [svg.querySelectorAll('rect.service, rect.store').length,"
                          " svg.querySelectorAll('line').length, svg.textContent,"
                          " svg.getBoundingClientRect().height > 0]; })()")
        self.assertEqual(shown[0], 2)
        self.assertEqual(shown[1], 3)
        for label in ["Page", "Server", "events.log", "submit"]:
            self.assertIn(label, shown[2])
        self.assertTrue(shown[3])

    def test_a_malicious_svg_cannot_run_script_on_the_page(self):
        bad = {"blocks": [{"id": "design", "type": "section", "title": "Design", "blocks": [
            {"id": "d-bad", "type": "diagram", "title": "Bad",
             "svg": '<svg viewBox="0 0 9 9" onload="window.pwned = 1"><script>window.pwned = 1</script></svg>'}]}]}
        req = urllib.request.Request(f"{self.base}/api/rounds?t={self.leader}", data=json.dumps(bad).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(refused.exception.code, 400)
        self.open_diagrams()   # labels that look like markup stay text
        self.assertEqual(self.page("[typeof window.pwned, document.querySelectorAll('#doc img, #doc script,"
                                   " #doc foreignObject').length]"), ["undefined", 0])
        self.assertIn("<img src=x onerror=window.pwned=1>", self.page("block('d-big').textContent"))

    def test_improve_this_diagram_sends_a_chat_request_that_names_the_diagram(self):
        self.open_diagrams()
        self.page("press('d-big', 'Improve this diagram')")
        self.wait(f"{self.chat_text()}.indexOf('d-big') >= 0")
        self.wait("ownText('d-big').indexOf('Sent to Claude in the chat.') >= 0")
        event = json.loads(self.wait_command("--after", "0").stdout)   # the request woke Claude
        self.assertEqual((event["type"], event["improve"]), ("chat", "d-big"))
        self.assertIn("The flow", event["text"])

    def test_an_invited_person_has_no_improve_button(self):
        self.diagrams_round()
        link = self.invite_link("Ana")
        self.open_review(link)
        self.wait("!!block('d-big') && !!block('d-big').querySelector('svg')")
        self.assertNotIn("Improve this diagram", self.page("block('d-big').textContent"))

    def test_applying_a_proposed_svg_replaces_the_mermaid_drawing(self):
        self.open_diagrams()
        self.claude_says("Here is a clearer drawing.", {"blocks": [{"id": "d-big", "svg": self.SVG}]})
        self.wait("!!document.querySelector('#chat .proposal svg rect.actor')")   # the leader sees it first
        self.assertEqual(self.page("block('d-big').querySelectorAll('rect.actor').length"), 0)
        self.press_in_chat("Apply")
        self.wait("!!block('d-big') && block('d-big').querySelectorAll('.drawing rect.actor').length === 1")
        self.assertNotIn("Improve this diagram", self.page("block('d-big').textContent"))
        self.assertIn("Updated", self.page("ownText('d-big')"))

    # The workflow bar on every page, "Prepare the next step", and the Workflow tab.

    def workflow(self, *args):
        return json.loads(run("workflow", "--review", self.review, *args, env=self.env))

    def set_step(self, step, checklist=()):
        file = os.path.join(self.home, "workflow.json")
        with open(file, "w") as f:
            json.dump({"step": step, "checklist": list(checklist)}, f)
        return self.workflow("--file", file)

    def workflow_text(self):
        return "document.getElementById('workflow').textContent"

    def press_in(self, panel, name):
        self.page(f"Array.from(document.querySelectorAll('#{panel} button')).find(function (b) {{"
                  f" return b.textContent.trim() === {json.dumps(name)}; }}).click(); true")

    def test_the_workflow_bar_shows_the_step_and_the_checklist_that_claude_sets(self):
        self.wait(f"{self.workflow_text()}.indexOf('Step 1 of 5: Grill with docs') >= 0")
        self.set_step("spec", [{"text": "Every question has an answer.", "done": True},
                               {"text": "The spec names each decision.", "done": False}])
        shown = self.wait(f"{self.workflow_text()}.indexOf('Step 2 of 5: Spec issue') >= 0 && {self.workflow_text()}")
        self.assertIn("Done: Every question has an answer.", shown)
        self.assertIn("To do: The spec names each decision.", shown)
        self.assertEqual(self.page("document.querySelector('#workflow [aria-current=step]').textContent"), "Spec issue")
        self.assertFalse(self.page("document.getElementById('workflow').hidden"))

    def test_prepare_the_next_step_wakes_claude_and_the_page_shows_claude_working_until_the_command_is_ready(self):
        self.wait("!!document.querySelector('#workflow button')")
        self.press_in("workflow", "Prepare the next step: Spec issue")
        self.wait("!!document.querySelector('#workflow .working[aria-busy=true]')")
        self.assertIn("Claude is preparing the next step, Spec issue", self.page(self.workflow_text()))
        event = json.loads(self.wait_command("--after", "0").stdout)
        self.assertEqual((event["type"], event["step"], event["next"]), ("prepare", "grill", "spec"))
        self.workflow("--ready", "/to-spec", "--note", "Every decision is in the document.")
        shown = self.wait("!!document.querySelector('#workflow .command code') && " + self.workflow_text())
        self.assertNotIn("Claude is preparing", shown)
        self.assertIn("Every decision is in the document.", shown)
        self.assertEqual(self.page("document.querySelector('#workflow .command code').textContent"), "/to-spec")
        self.press_in("workflow", "Copy")
        self.wait("document.querySelector('#workflow .command .copied').textContent !== ''")

    def test_the_leader_stops_waiting_and_the_next_step_button_comes_back(self):
        self.wait("!!document.querySelector('#workflow button')")
        self.press_in("workflow", "Prepare the next step: Spec issue")
        self.wait("!!document.querySelector('#workflow .working')")
        self.press_in("workflow", "Stop waiting")
        self.wait("!document.querySelector('#workflow .working') && "
                  f"{self.workflow_text()}.indexOf('Prepare the next step: Spec issue') >= 0")
        self.assertFalse(self.workflow()["preparing"])

    def test_an_invited_person_sees_the_step_but_cannot_prepare_or_copy_the_next_command(self):
        self.open_review(self.invite_link("Ana"))
        self.wait(f"{self.workflow_text()}.indexOf('Step 1 of 5') >= 0")
        self.assertIsNone(self.page("document.querySelector('#workflow button')"))
        self.post(f"/api/workflow/prepare?t={self.leader}", {"step": "grill"})
        self.wait(f"{self.workflow_text()}.indexOf('Claude is preparing') >= 0")
        self.workflow("--ready", "/to-spec")
        self.wait(f"{self.workflow_text()}.indexOf('The leader starts it.') >= 0")
        self.assertIsNone(self.page("document.querySelector('#workflow .command')"))

    def test_the_workflow_tab_explains_the_flow_with_a_diagram_that_marks_the_current_step(self):
        self.set_step("tickets")
        self.open_review(f"{self.base}/?t={self.leader}")
        self.wait("!!document.querySelector('#workflow-tab svg')")
        self.assertTrue(self.page("document.getElementById('workflow-tab').hidden"))
        self.page("document.getElementById('tab-workflow').click(); true")
        self.wait("!document.getElementById('workflow-tab').hidden")
        self.assertTrue(self.page("document.getElementById('review-tab').hidden"))
        self.assertEqual(self.page("document.getElementById('tab-workflow').getAttribute('aria-selected')"), "true")
        marked = self.page("(function () { var r = document.querySelector('#workflow-tab svg rect.accent');"
                           " return [document.querySelectorAll('#workflow-tab svg rect.accent').length,"
                           " r.parentNode.textContent, r.getBoundingClientRect().width > 0]; })()")
        self.assertEqual(marked, [1, "Tickets", True])
        self.assertEqual(self.page("document.querySelector('#workflow-tab [aria-current=step] h3').textContent"),
                         "TicketsYou are here")
        commands = self.page("Array.from(document.querySelectorAll('#workflow-tab .command')).map(function (c) {"
                             " return [c.querySelector('code').textContent, c.querySelector('button').textContent]; })")
        self.assertEqual([c[0] for c in commands][:3], ["/grill-with-docs", "/to-spec", "/to-tickets <spec issue>"])
        self.assertTrue(all(c[1] == "Copy" for c in commands))
        self.set_step("build")   # the open page follows the step without a reload
        self.wait("document.querySelector('#workflow-tab svg rect.accent').parentNode.textContent === 'Build'")
        self.page("document.getElementById('tab-review').click(); true")
        self.wait("!document.getElementById('review-tab').hidden && document.getElementById('workflow-tab').hidden")

    def test_the_workflow_tab_draws_a_hand_drawn_svg_that_reads_in_the_light_and_the_dark_theme(self):
        run("stage", "--review", self.review, "--close", "grill", "--result", "lcguid/agent-skills#86",
            "--focus", "The design.", env=self.env)   # a closed stage is green; its close moves the step to spec
        self.set_step("spec")
        self.page("document.getElementById('tab-workflow').click(); true")
        self.wait("!!document.querySelector('#workflow-tab svg rect.accent') && "
                  "document.querySelector('#workflow-tab svg rect.accent').parentNode.textContent === 'Spec issue'")
        shown = self.page("(function () { var svg = document.querySelector('#workflow-tab .drawing svg');"
                          " return [svg.querySelector('title').textContent, svg.textContent.indexOf('You are here') >= 0,"
                          " svg.querySelectorAll('rect.service').length, svg.querySelectorAll('rect.box').length,"
                          " svg.getBoundingClientRect().width > 0]; })()")
        self.assertEqual(shown, ["The workflow. The current step is Spec issue.", True, 1, 3, True])

        def colours():
            return self.page("(function () { var svg = document.querySelector('#workflow-tab .drawing svg');"
                             " function c(sel, p) { return getComputedStyle(svg.querySelector(sel))[p]; }"
                             " return [c('rect.accent', 'fill'), c('rect.service', 'fill'), c('rect.box', 'fill'),"
                             " c('text', 'fill')]; })()")
        self.theme("light")
        light = colours()
        self.theme("dark")
        dark = colours()
        for before, after in zip(light, dark):
            self.assertNotEqual(before, after)
        self.assertEqual(len(set(light[:3])), 3)   # done, current and later each have their own colour

    # The ticket tracker on the Progress tab.

    def gh_answers(self, *nodes):
        folder = os.path.join(self.home, "fake-gh")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "answer"), "w") as f:
            json.dump({"data": {"repository": {"issue": {"subIssues": {"nodes": [
                {"number": n, "title": title, "state": "CLOSED" if prs == ["MERGED"] else "OPEN",
                 "repository": {"nameWithOwner": "lcguid/agent-skills"}, "labels": {"nodes": []},
                 "closedByPullRequestsReferences": {"nodes": [{"state": s} for s in prs]}}
                for n, title, prs in nodes]}}}}}, f)

    def test_the_progress_tab_lists_each_ticket_with_its_state_and_a_link_and_keeps_it_after_a_failed_update(self):
        self.page("document.getElementById('tab-progress').click(); true")
        self.wait("document.getElementById('tickets').textContent.indexOf('No spec issue is linked yet') >= 0")
        self.gh_answers((10, "Tracer bullet", []), (11, "<img src=x onerror=alert(1)>", ["OPEN"]),
                        (12, "Comments", ["MERGED"]))
        run("tickets", "--review", self.review, "--repo", "lcguid/agent-skills", "--spec", "9", env=self.env)
        self.wait("document.querySelectorAll('#tickets .ticket').length === 3")
        shown = self.page("Array.from(document.querySelectorAll('#tickets .ticket')).map(function (t) {"
                          " var a = t.querySelector('a'); return [t.querySelector('.ticket-state').textContent,"
                          " a.textContent, a.getAttribute('href')]; })")
        self.assertEqual(shown, [
            ["Open", "#10 Tracer bullet", "https://github.com/lcguid/agent-skills/issues/10"],
            ["PR open", "#11 <img src=x onerror=alert(1)>", "https://github.com/lcguid/agent-skills/issues/11"],
            ["Merged", "#12 Comments", "https://github.com/lcguid/agent-skills/issues/12"]])
        self.assertIsNone(self.page("document.querySelector('#tickets img')"))   # a title is text, never markup
        self.assertEqual(self.page("document.querySelector('#tickets p a').getAttribute('href')"),
                         "https://github.com/lcguid/agent-skills/issues/9")
        self.assertIn("Updated", self.page("document.getElementById('tickets').textContent"))
        os.remove(os.path.join(self.home, "fake-gh", "answer"))   # GitHub stops answering
        self.wait("!!document.querySelector('#tickets .ticket-error')")
        text = self.page("document.getElementById('tickets').textContent")
        self.assertIn("The last update failed", text)
        self.assertIn("from the last update that worked", text)
        self.assertEqual(self.page("document.querySelectorAll('#tickets .ticket').length"), 3)

    # The end of a review: Claude's finish command writes the spec issue, and the page shows the next step.

    def test_after_finish_the_page_links_the_spec_issue_shows_the_next_command_and_takes_no_comment(self):
        folder = os.path.join(self.home, "fake-gh")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "answer-issue"), "w") as f:
            f.write("https://github.com/lcguid/agent-skills/issues/42\n")
        spec = os.path.join(self.home, "spec.md")
        with open(spec, "w") as f:
            f.write("## Problem Statement\n\nReports are hard to share.\n")
        self.wait("document.getElementById('bar').textContent.indexOf('Submit round to Claude') >= 0")
        run("finish", "--review", self.review, "--repo", "lcguid/agent-skills", "--title", "CSV export",
            "--body-file", spec, env=self.env)
        shown = self.wait("!!document.querySelector('#workflow .finished') && " + self.workflow_text())
        self.assertIn("This review is finished.", shown)
        self.assertEqual(self.page("document.querySelector('#workflow .finished a').getAttribute('href')"),
                         "https://github.com/lcguid/agent-skills/issues/42")
        self.assertEqual(self.page("document.querySelector('#workflow .command code').textContent"), "/to-tickets 42")
        self.wait("!marker('us-1')")
        self.wait("document.getElementById('bar').textContent.indexOf('Submit round to Claude') < 0")
        self.assertIn("The review is finished.", self.page("document.getElementById('round-state').textContent"))


    # Stages that close with a result, and the Closed banner of a closed review.

    def stage(self, *args):
        return json.loads(run("stage", "--review", self.review, *args, env=self.env))

    def banner_text(self):
        return "document.getElementById('closed-banner').textContent"

    def test_a_closed_review_shows_a_banner_with_the_result_and_the_focus_and_takes_no_comment(self):
        self.wait("!!marker('us-1') && document.getElementById('closed-banner').hidden")
        self.stage("--close-review", "--result", "lcguid/agent-skills#86", "--focus", "Spec #86 holds the design.")
        shown = self.wait(f"!document.getElementById('closed-banner').hidden && {self.banner_text()}")
        self.assertIn("This review is closed.", shown)
        self.assertIn("Spec #86 holds the design.", shown)
        self.assertEqual(self.page("document.querySelector('#closed-banner a').getAttribute('href')"),
                         "https://github.com/lcguid/agent-skills/issues/86")
        self.assertEqual(self.page("document.querySelector('#closed-banner a').textContent"), "lcguid/agent-skills#86")
        self.wait("!marker('us-1')")   # comments close; the text stays readable
        self.assertIn("Each story is one item.", self.page("document.getElementById('doc').textContent"))
        self.wait("document.getElementById('round-state').textContent.indexOf('The review is closed.') >= 0")
        self.assertEqual(self.page("!!document.getElementById('closed-banner').closest('#review-tab')"), True)
        self.press_in("closed-banner", "Reopen")
        self.wait("document.getElementById('closed-banner').hidden && !!marker('us-1')")
        event = json.loads(self.wait_command("--after", "0").stdout)
        self.assertEqual((event["type"], event["stage"]), ("reopen", None))

    def test_an_invited_person_reads_the_banner_but_has_no_reopen(self):
        self.stage("--close-review", "--result", "https://github.com/lcguid/agent-skills/pull/95", "--focus", "Merged.")
        self.open_review(self.invite_link("Ana"))
        self.wait(f"!document.getElementById('closed-banner').hidden && {self.banner_text()}.indexOf('Merged.') >= 0")
        self.assertIsNone(self.page("document.querySelector('#closed-banner button')"))

    def test_closed_stages_are_ticked_with_their_result_in_the_rail_and_the_workflow_tab_and_the_leader_reopens_one(self):
        self.stage("--close", "grill", "--result", "lcguid/agent-skills#86", "--focus", "The design of the stages.")
        rail = "document.querySelector('#workflow li[data-stage=grill]')"
        self.wait(f"{rail}.classList.contains('closed')")
        self.assertEqual(self.page(f"{rail}.firstChild.textContent"), "✓ Grill with docs")
        self.assertEqual(self.page(f"{rail}.querySelector('a').getAttribute('href')"),
                         "https://github.com/lcguid/agent-skills/issues/86")
        self.assertEqual(self.page("document.querySelector('#workflow [aria-current=step]').textContent"), "Spec issue")
        self.page("document.getElementById('tab-workflow').click(); true")
        tab = "document.querySelector('#workflow-tab li[data-step=grill]')"
        shown = self.wait(f"!!{tab}.querySelector('.stage-result') && {tab}.textContent")
        self.assertIn("✓ Grill with docs", shown)
        self.assertIn("The design of the stages.", shown)
        self.assertEqual(self.page(f"{tab}.querySelector('.stage-result a').getAttribute('href')"),
                         "https://github.com/lcguid/agent-skills/issues/86")
        self.page(f"{tab}.querySelector('button[aria-label=\"Reopen the stage Grill with docs\"]').click(); true")
        self.wait(f"!{rail}.classList.contains('closed') && !{tab}.querySelector('.stage-result')")
        event = json.loads(self.wait_command("--after", "0").stdout)
        self.assertEqual((event["type"], event["stage"]), ("reopen", "grill"))

    # The GitHub check: a warning when GitHub shows that the work is past the current stage.

    def test_a_stage_that_github_shows_is_over_gets_a_warning_in_the_rail_and_the_workflow_tab_until_it_closes(self):
        step = os.path.join(self.home, "step.json")
        with open(step, "w") as f:
            json.dump({"step": "build", "checklist": []}, f)
        run("workflow", "--review", self.review, "--file", step, env=self.env)
        self.gh_answers((10, "Tracer bullet", ["MERGED"]), (11, "<img src=x onerror=alert(1)>", ["MERGED"]))
        run("tickets", "--review", self.review, "--repo", "lcguid/agent-skills", "--spec", "86", env=self.env)
        rail = "document.querySelector('#workflow .stage-warning')"
        shown = self.wait(f"!!{rail} && {rail}.textContent")
        self.assertIn("All 2 tickets of lcguid/agent-skills#86 are done, but the stage is still Build.", shown)
        self.assertEqual(self.page(f"{rail}.getAttribute('role')"), "status")
        self.assertEqual(self.page(f"{rail}.querySelector('a').getAttribute('href')"),
                         "https://github.com/lcguid/agent-skills/issues/86")
        self.page("document.getElementById('tab-workflow').click(); true")
        tab = "document.querySelector('#workflow-tab .stage-warning')"
        self.assertIn("but the stage is still Build.", self.wait(f"!!{tab} && {tab}.textContent"))
        self.stage("--close", "build", "--result", "lcguid/agent-skills#86", "--focus", "Every ticket is built.")
        self.wait(f"!{rail} && !{tab}")

    # The Now tab: it opens first, with where we are, Your turn, what Claude is doing and the closed stages.

    def open_now(self, link=None):
        self.browser.open(link or f"{self.base}/?t={self.leader}")
        self.wait("!!document.getElementById('now-where')")

    def now_text(self, part):
        return f"(document.getElementById('{part}') ? document.getElementById('{part}').textContent : '')"

    TODOS = "Array.from(document.querySelectorAll('#your-turn .todo'))"

    def test_the_now_tab_opens_first_and_the_review_workflow_and_progress_tabs_stay(self):
        self.open_now()
        tabs = self.page("Array.from(document.querySelectorAll('.tabs [role=tab]')).map(function (t) {"
                         " return [t.textContent, t.getAttribute('aria-selected')]; })")
        self.assertEqual(tabs, [["Now", "true"], ["Review", "false"], ["Workflow", "false"], ["Progress", "false"]])
        self.assertEqual(self.page("[document.getElementById('now-tab').hidden, document.getElementById('review-tab').hidden]"),
                         [False, True])
        self.assertIn("Where we are: Grill with docs · step 1 of 5", self.page(self.now_text("now-where")))
        self.assertEqual(self.page("document.querySelector('#now-where [aria-current=step]').textContent"),
                         "Grill with docs")
        self.page("document.getElementById('tab-review').click(); true")
        self.wait("!document.getElementById('review-tab').hidden && document.getElementById('now-tab').hidden")
        self.assertEqual(self.page("location.hash"), "#review")   # a reload opens the same tab
        self.page("window.beforeReload = true; setTimeout(function () { location.reload(); }, 0); true")
        self.wait("!window.beforeReload && document.readyState === 'complete' && !!document.getElementById('now-where')"
                  " && !document.getElementById('review-tab').hidden && document.getElementById('now-tab').hidden")

    def test_with_nothing_open_your_turn_says_all_done(self):
        self.open_now()
        self.wait(f"{self.now_text('your-turn')}.indexOf('All done. Nothing is waiting for you.') >= 0")
        self.assertIn("Nothing now.", self.page(self.now_text("now-doing")))
        self.assertIsNone(self.page("document.getElementById('now-closed')"))

    def test_open_question_cards_are_a_to_do_whose_go_shows_the_first_open_card(self):
        self.open_questions_round()
        self.open_now()
        self.wait(f"{self.TODOS}.length === 1")
        self.assertEqual(self.page(f"{self.TODOS}[0].querySelector('.todo-text').textContent"),
                         "Pick on 3 question cards in Review")
        self.assertIn("Your turn · 1", self.page(self.now_text("your-turn")))
        self.page(f"{self.TODOS}[0].querySelector('button').click(); true")
        self.wait("!document.getElementById('review-tab').hidden && document.activeElement === block('q-1')")
        self.pick_on_page("q-1", "a")
        self.pick_on_page("q-2", "a")
        self.pick_on_page("q-3", "a")
        self.page("document.getElementById('tab-now').click(); true")
        self.wait(f"{self.now_text('your-turn')}.indexOf('All done.') >= 0")

    def test_a_ready_command_is_a_to_do_with_copy(self):
        run("workflow", "--review", self.review, "--ready", "/to-spec", env=self.env)
        self.open_now()
        self.wait(f"{self.TODOS}.length === 1")
        row = self.page(f"[{self.TODOS}[0].querySelector('.todo-text').textContent,"
                        f" {self.TODOS}[0].querySelector('code').textContent,"
                        f" {self.TODOS}[0].querySelector('button').textContent]")
        self.assertEqual(row, ["Type /to-spec in the terminal", "/to-spec", "Copy"])

    def test_claudes_added_to_dos_show_their_buttons_and_the_leaders_done_wakes_claude(self):
        run("todo", "--review", self.review, "--add", "Approve PR #77: the note box gets Save", "--kind", "approve",
            "--link", "https://github.com/lcguid/agent-skills/pull/77", env=self.env)
        run("todo", "--review", self.review, "--add", "Yes or no on the text change", env=self.env)
        self.open_now()
        self.wait(f"{self.TODOS}.length === 2")
        rows = self.page(f"{self.TODOS}.map(function (r) {{ var go = r.querySelector('.todo-go');"
                         " return [r.querySelector('.todo-text').textContent, go.textContent, go.getAttribute('href'),"
                         " go.getAttribute('target'), r.querySelector('button[aria-label^=\"Done\"]') !== null]; })")
        self.assertEqual(rows, [
            ["Approve PR #77: the note box gets Save", "Open PR", "https://github.com/lcguid/agent-skills/pull/77",
             "_blank", True],
            ["Yes or no on the text change", "Answer", None, None, True]])
        self.page(f"{self.TODOS}[1].querySelector('.todo-go').click(); true")   # Answer opens the chat with Claude
        self.wait("!document.getElementById('review-tab').hidden && !document.getElementById('chat').hidden")
        self.page("document.getElementById('tab-now').click(); true")
        self.page(f"{self.TODOS}[1].querySelector('button[aria-label^=\"Done\"]').click(); true")
        self.wait(f"{self.TODOS}.length === 1 && document.activeElement.id === 'your-turn-title'")   # focus stays here
        event = json.loads(self.wait_command("--after", "0").stdout)
        self.assertEqual((event["type"], event["text"]), ("todo_done", "Yes or no on the text change"))

    def test_an_invited_person_sees_the_stages_but_not_the_leaders_to_dos(self):
        run("todo", "--review", self.review, "--add", "Approve PR #77", "--kind", "approve",
            "--link", "https://github.com/lcguid/agent-skills/pull/77", env=self.env)
        self.open_now(self.invite_link("Ana"))
        self.wait("!!document.getElementById('now-doing')")
        self.assertIsNone(self.page("document.getElementById('your-turn')"))

    def test_claude_is_doing_shows_the_status_and_closed_stages_show_their_result_and_focus(self):
        run("status", "--review", self.review, "--working", "Building #80 and #7", env=self.env)
        self.stage("--close", "grill", "--result", "lcguid/agent-skills#86", "--focus", "The design of the stages.")
        self.open_now()
        self.wait(f"{self.now_text('now-doing')}.indexOf('Building #80 and #7') >= 0 && !!document.getElementById('now-closed')")
        closed = self.page(self.now_text("now-closed"))
        self.assertIn("✓ Grill with docs closed", closed)
        self.assertIn("The design of the stages.", closed)
        self.assertEqual(self.page("document.querySelector('#now-closed a').getAttribute('href')"),
                         "https://github.com/lcguid/agent-skills/issues/86")
        self.assertIn("Where we are: Spec issue · step 2 of 5", self.page(self.now_text("now-where")))
        self.assertEqual(self.page("document.querySelector('#now-where li[data-stage=grill]').textContent"),
                         "✓ Grill with docs")

    def test_the_now_tab_shows_the_github_warning_until_the_stage_closes(self):
        self.set_step("build")
        self.gh_answers((10, "Tracer bullet", ["MERGED"]), (11, "Export", ["MERGED"]))
        run("tickets", "--review", self.review, "--repo", "lcguid/agent-skills", "--spec", "86", env=self.env)
        self.open_now()
        now = "document.querySelector('#now-where .stage-warning')"
        self.assertIn("but the stage is still Build.", self.wait(f"!!{now} && {now}.textContent"))
        self.assertEqual(self.page(f"{now}.querySelector('a').getAttribute('href')"),
                         "https://github.com/lcguid/agent-skills/issues/86")
        self.stage("--close", "build", "--result", "lcguid/agent-skills#86", "--focus", "Every ticket is built.")
        self.wait(f"!{now}")

    def test_a_closed_review_says_so_on_the_now_tab_and_shows_no_next_open_question(self):
        self.open_questions_round()
        self.open_review(f"{self.base}/?t={self.leader}")
        self.wait("document.getElementById('next-question').textContent.indexOf('Next open question') >= 0")
        self.stage("--close-review", "--result", "lcguid/agent-skills#86", "--focus", "Spec #86 holds it.")
        self.wait("!document.getElementById('closed-banner').hidden")
        self.wait("document.getElementById('next-question').textContent === ''")
        self.page("document.getElementById('tab-now').click(); true")
        self.wait(f"{self.now_text('now-where')}.indexOf('Where we are: the review is closed') >= 0")
        self.assertIn("Spec #86 holds it.", self.page(self.now_text("now-where")))
        self.wait(f"{self.now_text('your-turn')}.indexOf('All done.') >= 0")   # no card waits for a pick

    def test_the_now_tab_reads_in_the_light_and_the_dark_theme_and_on_a_phone(self):
        run("todo", "--review", self.review, "--add", "Approve PR #77", "--kind", "approve",
            "--link", "https://github.com/lcguid/agent-skills/pull/77", env=self.env)
        self.open_now()
        self.wait(f"{self.TODOS}.length === 1")

        def colours():
            return self.page(f"(function () {{ var r = {self.TODOS}[0], s = getComputedStyle(r), g = getComputedStyle(r.querySelector('.todo-go'));"
                             " return [s.backgroundColor, s.borderTopColor, g.backgroundColor, g.color]; })()")
        self.theme("light")
        light = colours()
        self.theme("dark")
        dark = colours()
        for before, after in zip(light, dark):
            self.assertNotEqual(before, after)
        self.size(390, 844)
        self.assertFalse(self.page("document.documentElement.scrollWidth > window.innerWidth"))

    # The platform pass: a poll redraw gives the reader back the focus, the text cursor, a half-typed
    # comment and the scroll position; every colour token resolves in both themes.

    def test_a_poll_redraw_of_the_workflow_tab_keeps_the_focus_on_the_same_control(self):
        self.page("document.getElementById('tab-workflow').click(); true")
        copy = "document.querySelector('#workflow-tab button[aria-label=\"Copy the command /to-spec\"]')"
        self.wait(f"!!{copy}")
        self.page(f"window.before = {copy}; window.before.focus(); true")
        self.set_step("grill", [{"text": "A new line on the checklist.", "done": False}])   # the poll redraws the tab
        self.wait(f"{self.workflow_text()}.indexOf('A new line on the checklist.') >= 0")
        self.assertEqual(self.page("[document.activeElement !== window.before,"
                                   " document.activeElement.getAttribute('aria-label')]"),
                         [True, "Copy the command /to-spec"])

    def test_a_reader_at_the_top_stays_at_the_top_while_the_page_draws_its_parts(self):
        self.open_questions_round()
        self.browser.send("Emulation.setDeviceMetricsOverride",   # a tall screen: the view starts below the header
                          {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
        self.page("window.beforeReload = true; setTimeout(function () { location.reload(); }, 0); true")
        self.wait("!window.beforeReload && document.readyState === 'complete' && block('q-3') !== null")
        self.wait("!!document.querySelector('#workflow .steps') && !!document.querySelector('#chat textarea')"
                  " && !!document.querySelector('#activity .people')")
        self.assertEqual(self.page("window.scrollY"), 0)

    def test_a_poll_redraw_keeps_the_focus_on_a_button_whose_count_changed(self):
        self.open_questions_round()
        self.page(f"{self.next_button()}.focus(); true")
        self.post(f"/api/answers?t={self.leader}", {"question": "q-1", "option": "a"})   # a pick from another page
        self.wait(f"{self.next_button()}.textContent.indexOf('2 open') >= 0")
        self.assertEqual(self.page(f"document.activeElement === {self.next_button()}"), True)

    def half_typed(self):
        return "document.querySelector('#composer textarea')"

    def test_a_redraw_keeps_a_half_typed_comment_its_text_cursor_and_its_place_on_the_screen(self):
        self.page("document.body.style.paddingBottom = '3000px'; true")   # room to scroll
        self.page("marker('us-2').click(); true")
        self.wait(f"!!{self.half_typed()} && !document.getElementById('composer').hidden")
        self.page(f"var box = {self.half_typed()}; box.value = 'Half a thought'; box.focus(); box.setSelectionRange(4, 7);"
                  " window.scrollTo(0, 300); window.top0 = box.getBoundingClientRect().top; true")
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        self.wait("threadText('us-1').indexOf('Which browser?') >= 0")   # the poll redrew the threads and the markers
        self.assertEqual(self.page(f"var box = {self.half_typed()}; [document.activeElement === box, box.value,"
                                   " box.selectionStart, box.selectionEnd,"
                                   " Math.abs(box.getBoundingClientRect().top - window.top0) < 2]"),
                         [True, "Half a thought", 4, 7, True])
        # Apply draws the whole round again; the comment that is still being written stays, in its place.
        self.claude_says("Clearer wording.", {"blocks": [{"id": "us-1", "text": "As the leader, I want a page."}]})
        self.wait(f"{self.chat_text()}.indexOf('Clearer wording.') >= 0")
        self.page(f"var box = {self.half_typed()}; box.focus(); box.setSelectionRange(4, 7);"
                  " window.top0 = box.getBoundingClientRect().top; true")
        self.press_in_chat("Apply")
        self.wait("ownText('us-1').indexOf('I want a page.') >= 0")
        self.assertEqual(self.page(f"var box = {self.half_typed()}; [box.value, Math.abs(box.getBoundingClientRect().top"
                                   " - window.top0) < 2]"), ["Half a thought", True])

    def test_a_poll_redraw_of_the_activity_panel_keeps_the_scroll_position_of_its_list(self):
        for n in range(15):
            self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": f"Comment {n}."})
        entries = "document.querySelector('#activity .entries')"
        panel = "document.getElementById('activity')"   # the Activity tab of the rail scrolls
        self.page("document.getElementById('open-rail').click(); document.getElementById('tab-activity').click(); true")
        self.wait(f"!!{entries} && {entries}.children.length === 15 && {panel}.scrollHeight > {panel}.clientHeight + 100")
        self.page(f"{panel}.scrollTop = 100; window.list = {entries}; true")
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "One more."})
        self.wait(f"{entries}.children.length === 16")
        self.assertEqual(self.page(f"[{entries} !== window.list, {panel}.scrollTop]"), [True, 100])

    def tokens(self):
        """Each colour token on :root, as the page resolves it now. A token that does not resolve leaves
        the probe with the colour of its parent, rgb(1, 2, 3)."""
        return self.page("""(function () {
          var names = [];
          (function walk(rules) { Array.from(rules).forEach(function (r) {
            if (r.cssRules) walk(r.cssRules);
            if (r.selectorText === ':root') for (var i = 0; i < r.style.length; i++) {
              if (r.style[i].indexOf('--') === 0 && r.style[i] !== '--mono') names.push(r.style[i]); } }); })(
            document.styleSheets[0].cssRules);
          var parent = document.createElement('p'), probe = document.createElement('span');
          parent.style.color = 'rgb(1, 2, 3)'; parent.appendChild(probe); document.body.appendChild(parent);
          var out = {};
          names.forEach(function (n) { probe.style.color = 'var(' + n + ')'; out[n] = getComputedStyle(probe).color; });
          parent.remove();
          return out; })()""")

    def test_every_colour_token_resolves_in_the_light_and_the_dark_theme(self):
        self.theme("light")
        light = self.tokens()
        self.theme("dark")
        dark = self.tokens()
        self.assertGreaterEqual(len(light), 20)
        self.assertEqual(sorted(light), sorted(dark))
        for name in light:
            self.assertNotIn(light[name], ("rgb(1, 2, 3)", ""), name)
            self.assertNotIn(dark[name], ("rgb(1, 2, 3)", ""), name)
            self.assertNotEqual(light[name], dark[name], f"{name} is the same in both themes")

    def test_the_styles_follow_the_readers_text_size_and_define_each_colour_once(self):
        found = self.page("""(function () {
          var pxText = [], literals = [], outside = [], layers = [];
          var colour = /#[0-9a-f]{3,8}\\b|rgba?\\(|hsla?\\(/i;
          (function walk(rules) { Array.from(rules).forEach(function (r) {
            if (r instanceof CSSLayerBlockRule) layers.push(r.name);
            if (r.cssRules) walk(r.cssRules);
            if (!r.style) return;
            for (var i = 0; i < r.style.length; i++) {
              var prop = r.style[i], value = r.style.getPropertyValue(prop).replace(/rgba\\(0, 0, 0, 0\\)/g, 'transparent');
              if (/^(font-size|line-height|letter-spacing)$/.test(prop) && /px/.test(value)) pxText.push(r.selectorText + ' ' + prop);
              if (/^(html|:root)$/.test(r.selectorText) && prop === 'font-size') pxText.push('root font size');
              if (colour.test(value)) {
                if (r.selectorText === ':root' && prop.indexOf('--') === 0) literals.push.apply(literals, value.match(/#[0-9a-f]{3,8}\\b/gi));
                else outside.push(r.selectorText + ' ' + prop);
              }
            }
          }); })(document.styleSheets[0].cssRules);
          var seen = {}, twice = literals.filter(function (c) { c = c.toLowerCase(); var again = seen[c]; seen[c] = true; return again; });
          return {pxText: pxText, outside: outside, twice: twice, layers: layers,
                  scale: !!document.querySelector('meta[name="text-scale"][content="scale"]')}; })()""")
        self.assertEqual(found["pxText"], [])
        self.assertEqual(found["outside"], [])   # every colour is a token
        self.assertEqual(found["twice"], [])     # and each one is defined once
        self.assertEqual(found["layers"][:4], ["base", "layout", "components", "diagrams"])
        self.assertTrue(found["scale"])

    # The review workspace: a marker column at the right edge of each item, threads in the right rail,
    # filters and the outline in the left rail, the top bar, the theme toggle, the font, and the drawers.

    def size(self, width, height=900):
        self.browser.send("Emulation.setDeviceMetricsOverride",
                          {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False})

    @staticmethod
    def marker(block_id):
        return f"own('{block_id}').find(function (n) {{ return n.classList.contains('marker'); }})"

    @staticmethod
    def thread(block_id):
        return f"document.querySelector('#rail .thread[data-for=\"{block_id}\"]')"

    def test_each_item_has_a_marker_at_its_right_edge_and_no_comment_link_in_the_text(self):
        self.size(1440)
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        self.wait(f"{self.marker('us-1')}.textContent.trim() === '1'")
        edges = self.page(f"(function () {{ var m = {self.marker('us-1')}, say = block('us-1').querySelector('.say');"
                          " return [m.closest('.gut') !== null, !!m.closest('.say'),"
                          " m.getBoundingClientRect().left >= say.getBoundingClientRect().right,"
                          " m.getAttribute('aria-label')]; })()")
        self.assertEqual(edges, [True, False, True, "1 comment on this item"])
        links = self.page("Array.from(document.querySelectorAll('#doc button, #doc a')).filter(function (b) {"
                          " return /^(Comment|Reply)/.test(b.textContent.trim()); }).length")
        self.assertEqual(links, 0)
        # An item without comments has a "+" that shows only on hover or focus.
        add = self.marker("us-2")
        self.assertEqual(self.page(f"[{add}.classList.contains('add'), {add}.getAttribute('aria-label'),"
                                   f" getComputedStyle({add}).opacity]"), [True, "Comment on this item", "0"])
        self.page(f"{add}.focus(); true")
        self.assertEqual(self.page(f"getComputedStyle({add}).opacity"), "1")

    def test_a_marker_opens_its_thread_in_the_rail_and_a_thread_scrolls_to_its_item(self):
        self.size(1440, 600)
        ana = self.invite_link("Ana").split("?t=")[1]
        self.post(f"/api/comments?t={ana}", {"block": "us-1", "text": "Phones too?"})
        self.post(f"/api/comments?t={ana}", {"block": "us-2", "text": "Who is invited?"})
        self.wait(f"!!{self.thread('us-2')} && {self.marker('us-2')}.classList.contains('unread')")
        self.assertEqual(self.page(f"{self.marker('us-2')}.getAttribute('aria-label')"), "1 comment, 1 new, on this item")
        self.page(f"{self.marker('us-2')}.click(); true")
        self.wait(f"{self.thread('us-2')}.hasAttribute('data-active') && block('us-2').hasAttribute('data-active')")
        self.assertFalse(self.page(f"{self.thread('us-1')}.hasAttribute('data-active')"))
        self.wait(f"!{self.marker('us-2')}.classList.contains('unread')")   # opened, so read
        self.assertTrue(self.page(f"{self.marker('us-1')}.classList.contains('unread')"))
        self.page("document.body.style.paddingBottom = '3000px'; window.scrollTo(0, 2500); true")
        self.page(f"{self.thread('us-1')}.querySelector('.t-anchor').click(); true")
        self.wait("(function () { var r = block('us-1').getBoundingClientRect();"
                  " return r.top >= 0 && r.bottom <= innerHeight && block('us-1').hasAttribute('data-active'); })()")
        self.open_review(f"{self.base}/?t={self.leader}")   # read stays read in this browser
        self.wait(f"!!{self.thread('us-2')}")
        self.assertEqual(self.page(f"[{self.marker('us-1')}.classList.contains('unread'),"
                                   f" {self.marker('us-2')}.classList.contains('unread')]"), [False, False])

    def test_a_block_with_comments_takes_one_more_from_its_open_threads(self):
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        self.wait(f"!!{self.thread('us-1')}")
        self.page(f"{self.marker('us-1')}.click(); true")
        more = "document.querySelector('#thread-list .new-comment')"
        self.wait(f"!!{more} && {more}.textContent === 'New comment on this item'")
        self.page(f"{more}.click(); true")
        self.wait("!document.getElementById('composer').hidden")
        self.page("document.querySelector('#composer textarea').value = 'And phones?';"
                  " document.getElementById('composer').querySelector('button').click(); true")
        self.wait("document.querySelectorAll('#rail .thread[data-for=\"us-1\"]').length === 2")
        self.assertEqual([c["text"] for c in self.comments()], ["Which browser?", "And phones?"])

    # Conversations: threads are chat bubbles, each with its state, and a marker shows Claude's answer.

    def bubbles(self, block_id):
        """Each message of the block's thread: its text, whose it is, and the side of the thread it sits on."""
        return self.page(f"Array.from({self.thread(block_id)}.querySelectorAll('.message')).map(function (m) {{"
                         " var t = m.closest('.thread').getBoundingClientRect(), r = m.getBoundingClientRect();"
                         " return [m.querySelector('.said').textContent,"
                         " m.classList.contains('mine') ? 'mine' : m.classList.contains('from-claude') ? 'claude' : 'other',"
                         " t.right - r.right < r.left - t.left ? 'right' : 'left']; })")

    def test_threads_are_chat_bubbles_with_the_readers_own_messages_on_the_right(self):
        self.size(1440)
        self.wait("document.getElementById('rail').checkVisibility()")
        ana = self.invite_link("Ana")
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        cid = self.comments()[0]["id"]
        run("reply", "--review", self.review, "--comment", cid, "--text", "Any current browser.", env=self.env)
        self.post(f"/api/comments/{cid}/replies?t={ana.split('?t=')[1]}", {"text": "Not on my old phone."})
        self.wait(f"!!{self.thread('us-1')} && {self.thread('us-1')}.querySelectorAll('.message').length === 3")
        self.assertEqual(self.bubbles("us-1"), [["Which browser?", "mine", "right"],
                                                ["Any current browser.", "claude", "left"],
                                                ["Not on my old phone.", "other", "left"]])
        self.open_review(ana)   # the same thread, read by Ana: now her message is on the right
        self.size(1440)   # a new page may not keep the size, and a narrow page hides the rail in a drawer
        self.wait("document.getElementById('rail').checkVisibility()")
        self.wait(f"!!{self.thread('us-1')} && {self.thread('us-1')}.querySelectorAll('.message').length === 3")
        self.assertEqual(self.bubbles("us-1"), [["Which browser?", "other", "left"],
                                                ["Any current browser.", "claude", "left"],
                                                ["Not on my old phone.", "mine", "right"]])

    def test_each_thread_shows_waiting_for_claude_until_claude_replies_then_answered(self):
        chip = f"{self.thread('us-1')}.querySelector('.thread-state')"
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        self.wait(f"!!{self.thread('us-1')} && {chip}.textContent === 'Waiting for Claude'")
        run("reply", "--review", self.review, "--comment", self.comments()[0]["id"],
            "--text", "Any current browser.", env=self.env)
        self.wait(f"{chip}.textContent === 'Answered'")   # without a reload
        self.assertEqual(self.page(f"{chip}.dataset.state"), "answered")

    def test_a_marker_shows_in_sepia_when_claude_has_answered_on_its_block(self):
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        self.post(f"/api/comments?t={self.leader}", {"block": "us-2", "text": "Who is invited?"})
        self.wait(f"!!{self.thread('us-2')}")
        self.assertFalse(self.page(f"{self.marker('us-1')}.classList.contains('answered')"))
        run("reply", "--review", self.review, "--comment", self.comments()[0]["id"],
            "--text", "Any current browser.", env=self.env)
        self.wait(f"{self.marker('us-1')}.classList.contains('answered')")
        self.assertEqual(self.page(f"{self.marker('us-1')}.getAttribute('aria-label')"),
                         "1 comment, 1 new, Claude answered, on this item")
        self.assertFalse(self.page(f"{self.marker('us-2')}.classList.contains('answered')"))
        sepia = self.page("(function () { var p = document.createElement('span'); p.style.color = 'var(--claude)';"
                          " document.body.appendChild(p); var c = getComputedStyle(p).color; p.remove(); return c; })()")
        self.assertEqual(self.page(f"getComputedStyle({self.marker('us-1')}).borderTopColor"), sepia)

    # Notes on picks: after the submit, Claude replies under the leader's note, and the note becomes a thread.

    def note_round(self, note="Option A, but only for Toronto?"):
        """A round with one card (round 2: setUp published round 1), the leader's pick with a note, and the submit."""
        self.publish({"blocks": [{"id": "month", "type": "section", "title": "Month-end", "blocks": [
            self.question("q-1", "Which time zone ends the month?")]}]})
        self.post(f"/api/answers?t={self.leader}", {"question": "q-1", "option": "a", "note": note})
        self.post(f"/api/submit?t={self.leader}", {"round": 2})

    def reply_note(self, text="That is a third option. I add it as option C."):
        run("reply-note", "--review", self.review, "--question", "q-1", "--text", text, env=self.env)

    def note_reply(self):
        return "block('q-1').querySelector('.note-reply')"

    def test_claudes_reply_to_a_note_shows_under_the_note_without_a_reload(self):
        self.note_round()
        self.open_review(f"{self.base}/?t={self.leader}")
        self.wait("block('q-1') !== null")
        self.assertIsNone(self.page(self.note_reply()))
        self.assertIn("Your pick: Option A", self.page("ownText('q-1')"))   # the leader's own, also after the submit
        self.reply_note()
        shown = self.wait(f"!!{self.note_reply()} && {self.note_reply()}.textContent")
        # The submitted round has no note box, so the card shows the note, then Claude's reply under it, in sepia.
        order = ["Your note", "Option A, but only for Toronto?", "Claude", "replied to your note",
                 "That is a third option. I add it as option C."]
        places = [shown.find(want) for want in order]
        self.assertNotIn(-1, places, shown)
        self.assertEqual(places, sorted(places), shown)
        sepia = self.page("(function () { var p = document.createElement('span'); p.style.color = 'var(--claude)';"
                          " document.body.appendChild(p); var c = getComputedStyle(p).color; p.remove(); return c; })()")
        self.assertEqual(self.page(f"getComputedStyle({self.note_reply()}.querySelector('.note-answer')).borderLeftColor"), sepia)

    def test_the_note_and_claudes_reply_are_a_thread_in_the_rail_and_the_leader_replies_back(self):
        self.size(1440)
        self.note_round()
        self.reply_note()
        self.publish({"blocks": [{"id": "month", "type": "section", "title": "Month-end", "blocks": [
            self.question("q-1", "Which time zone ends the month?")]}]})
        self.open_review(f"{self.base}/?t={self.leader}")
        self.size(1440)
        self.wait(f"!!{self.thread('q-1')} && document.getElementById('rail').checkVisibility()")
        self.assertIn("your note on the pick", self.page(f"{self.thread('q-1')}.querySelector('.t-anchor').textContent"))
        self.assertEqual(self.bubbles("q-1"), [["Option A, but only for Toronto?", "mine", "right"],
                                               ["That is a third option. I add it as option C.", "claude", "left"]])
        self.assertIn("replied to your note", self.page(f"{self.note_reply()}.textContent"))
        # "Reply" under the note opens its thread, where the leader replies back.
        self.page(f"{self.note_reply()}.querySelector('button').click(); true")
        self.wait(f"{self.thread('q-1')}.hasAttribute('data-active') && !!{self.thread('q-1')}.querySelector('textarea')")
        self.page(f"{self.thread('q-1')}.querySelector('textarea').value = 'Yes, add it.';"
                  f" {self.thread('q-1')}.querySelector('.reply-form button[type=submit]').click(); true")
        self.wait(f"{self.thread('q-1')}.querySelector('.thread-state').textContent === 'Waiting for Claude'")
        [thread] = self.comments()
        self.assertEqual([r["text"] for r in thread["replies"]],
                         ["That is a third option. I add it as option C.", "Yes, add it."])

    def test_an_invited_person_reads_the_leaders_note_and_claudes_reply_on_the_card(self):
        self.note_round()
        self.reply_note()
        self.open_as_invited()
        shown = self.wait(f"!!{self.note_reply()} && {self.note_reply()}.textContent")
        for want in ["replied to the leader's note", "Option A, but only for Toronto?",
                     "That is a third option. I add it as option C."]:
            self.assertIn(want, shown)

    def test_a_new_note_in_the_next_round_leaves_the_old_reply_in_the_rail_only(self):
        self.note_round()
        self.reply_note()
        self.publish({"blocks": [{"id": "month", "type": "section", "title": "Month-end", "blocks": [
            self.question("q-1", "Which time zone ends the month?")]}]})
        self.open_review(f"{self.base}/?t={self.leader}")
        self.wait(f"!!{self.note_reply()}")
        self.post(f"/api/answers?t={self.leader}", {"question": "q-1", "option": "b", "note": "A new thought."})
        self.wait(f"!{self.note_reply()}")
        self.assertIsNotNone(self.page(self.thread("q-1")))

    def test_the_filters_count_what_needs_the_reader_and_dim_the_rest(self):
        self.open_questions_round(answered=["q-2"])

        def counts():
            return self.page("Array.from(document.querySelectorAll('#filters button')).map(function (b) {"
                             " return [b.dataset.filter, b.querySelector('.label').textContent, b.querySelector('.count').textContent]; })")
        self.assertEqual(counts(), [["needs", "Needs you", "2"], ["new", "New in round 2", "4"], ["all", "Everything", "4"]])
        self.page("document.querySelector('#filters [data-filter=needs]').click(); true")
        shown = self.page("[document.querySelector('#filters [data-filter=needs]').getAttribute('aria-pressed'),"
                          " getComputedStyle(block('q-1')).opacity, getComputedStyle(block('q-2')).opacity]")
        self.assertEqual(shown[0], "true")
        self.assertEqual(shown[1], "1")
        self.assertLess(float(shown[2]), 1)
        ana = self.invite_link("Ana").split("?t=")[1]
        self.post(f"/api/comments?t={ana}", {"block": "note", "text": "Is this note needed?"})   # an unread comment
        self.wait("document.querySelector('#filters [data-filter=needs] .count').textContent === '3'")
        self.assertEqual(self.page("getComputedStyle(block('note')).opacity"), "1")
        self.page("document.querySelector('#filters [data-filter=all]').click(); true")
        self.assertEqual(self.page("getComputedStyle(block('q-2')).opacity"), "1")

    def test_the_outline_marks_each_section_with_dots_and_follows_the_scroll(self):
        self.size(1440, 600)
        self.open_questions_round(answered=["q-1", "q-2"])
        self.post(f"/api/comments?t={self.leader}", {"block": "note", "text": "A comment."})

        def dots():
            return self.page("Array.from(document.querySelectorAll('#toc a')).map(function (a) {"
                             " return [a.getAttribute('href'), Array.from(a.querySelectorAll('.dot')).map(function (d) {"
                             " return d.classList[1]; }).join(' ')]; })")
        self.wait("document.querySelectorAll('#toc a .dot.thread').length === 1")
        self.assertEqual(dots(), [["#b-first", "new"], ["#b-second", "open new thread"]])
        self.page("document.body.style.paddingBottom = '3000px'; block('second').scrollIntoView(); true")
        self.wait("document.querySelector('#toc a[href=\"#b-second\"]').getAttribute('aria-current') === 'location'")
        self.assertIsNone(self.page("document.querySelector('#toc a[href=\"#b-first\"]').getAttribute('aria-current')"))

    def test_the_top_bar_shows_the_round_its_state_the_step_the_progress_and_the_reviewers(self):
        self.size(1440)
        self.wait("document.getElementById('rail').checkVisibility()")
        ana = self.invite_link("Ana").split("?t=")[1]
        self.invite_link("Ben")
        self.open_questions_round(answered=["q-2"])
        self.post(f"/api/done?t={ana}", {"round": 2, "done": True})
        bar = self.wait(f"{self.bar_text()}.indexOf('Step: Grill with docs') >= 0 && {self.bar_text()}")
        for want in ["CSV export", "Round 2", "Comments are open.", "1 of 3 decided", "Next open question",
                     "Submit round to Claude"]:
            self.assertIn(want, bar)
        self.assertEqual(self.page("['aria-valuenow', 'aria-valuemax'].map(function (a) {"
                                   " return document.querySelector('#bar [role=progressbar]').getAttribute(a); })"), ["1", "3"])
        people = self.wait("document.querySelectorAll('#reviewers li[data-done]').length === 1 && Array.from("
                           "document.querySelectorAll('#reviewers li')).map(function (p) {"
                           " return [p.querySelector('.sr').textContent, p.hasAttribute('data-done')]; })")
        self.assertEqual(people, [["Ana: done reviewing", True], ["Ben: still reviewing", False]])

    def test_the_theme_starts_dark_and_the_readers_choice_is_kept(self):
        def scheme():
            return self.page("[document.documentElement.dataset.theme, getComputedStyle(document.documentElement).colorScheme,"
                             " getComputedStyle(document.body).backgroundColor]")
        dark = scheme()
        self.assertEqual(dark[:2], ["dark", "dark"])
        self.assertTrue(self.page("document.querySelector('#theme input[value=dark]').checked"))
        self.page("document.querySelector('#theme input[value=light]').click(); true")
        light = scheme()
        self.assertEqual(light[:2], ["light", "light"])
        self.assertNotEqual(light[2], dark[2])
        self.open_review(f"{self.base}/?t={self.leader}")
        self.wait("block('us-1') !== null")
        self.assertEqual(scheme(), light)
        self.assertTrue(self.page("document.querySelector('#theme input[value=light]').checked"))
        self.page("document.querySelector('#theme input[value=system]').click(); true")
        self.theme("light")   # "System" follows the reader's system setting
        self.assertEqual(scheme()[2], light[2])
        self.theme("dark")
        self.assertEqual(scheme()[2], dark[2])

    def test_the_page_reads_in_the_bundled_atkinson_hyperlegible_next_font(self):
        self.assertTrue(self.page("getComputedStyle(document.body).fontFamily.replace(/[\"']/g, '')"
                                  ".indexOf('Atkinson Hyperlegible Next') === 0"))
        loaded = self.page("document.fonts.load('1rem \"Atkinson Hyperlegible Next\"', 'Review').then(function (f) {"
                           " return f.length > 0 && f[0].status === 'loaded'; })")
        self.assertTrue(loaded)

    def test_both_rails_become_drawers_on_narrow_screens(self):
        def seen():
            return self.page("['outline', 'rail'].map(function (id) { var n = document.getElementById(id);"
                             " return [n.checkVisibility(), n.matches(':popover-open')]; })")
        self.size(1440)
        self.assertEqual(seen(), [[True, False], [True, False]])
        self.assertFalse(self.page("document.getElementById('open-rail').checkVisibility()"))
        self.size(1000)
        self.wait("!document.getElementById('rail').checkVisibility()")
        self.assertEqual(seen(), [[True, False], [False, False]])
        self.page("document.getElementById('open-rail').click(); true")
        self.assertEqual(seen()[1], [True, True])
        self.page("document.getElementById('rail').hidePopover(); true")
        self.page(f"{self.marker('us-1')}.click(); true")   # a marker opens the drawer too
        self.wait("document.getElementById('rail').matches(':popover-open') && !!document.querySelector('#composer textarea')")
        self.page("document.getElementById('rail').hidePopover(); true")
        self.size(390, 844)
        self.wait("!document.getElementById('outline').checkVisibility()")
        self.page("document.querySelector('#bar [popovertarget=outline]').click(); true")
        self.assertEqual(seen()[0], [True, True])

    # Question cards: lettered options, rating bars that explain themselves, shortcomings, and a note.

    @staticmethod
    def decision(question_id="q-tz"):
        return {"id": question_id, "type": "question", "title": "Which time zone ends the month?",
                "problem": "The stores are in three time zones.", "decide": "Which clock decides the month.",
                "why": "Finance reconciles totals per month.", "importance": "Decide carefully",
                "recommended": "local", "options": [
                    {"id": "local", "label": "Store's local time", "example": "The 23:30 order counts in its own month.",
                     "weakness": "Head office sums three cut-off times.",
                     "ratings": {"user_experience": {"score": 5, "why": "each store sees its own month"},
                                 "correctness": {"score": 4, "why": "head office sums three cut-offs"},
                                 "risk": {"score": 4, "why": "easy to change later"},
                                 "cost": {"score": 3, "why": "needs each store's time zone"}}},
                    {"id": "utc", "label": "UTC", "example": "Every order uses UTC.",
                     "weakness": "Nobody thinks in UTC.",   # number-only ratings, as rounds had them before
                     "ratings": {"user_experience": 2, "correctness": 5, "risk": 3, "cost": 5}}]}

    def decision_round(self, *extra, token=None):
        self.publish({"blocks": [{"id": "month", "type": "section", "title": "Month-end", "blocks": [
            {"id": "tz-intro", "type": "paragraph", "text": "Stores are in three time zones."},
            self.decision(), *extra]}]})
        self.open_review(f"{self.base}/?t={token or self.leader}")
        self.wait("block('q-tz') !== null && !!block('q-tz').querySelector('.rating')")

    @staticmethod
    def option_of(option_id, question_id="q-tz"):
        return f"block('{question_id}').querySelector('.option[data-option=\"{option_id}\"]')"

    # The colour a token resolves to now, as the page computes it.
    TOKEN = ("function token(name) { var p = document.createElement('span'); p.style.color = 'var(' + name + ')';"
             " document.body.appendChild(p); var c = getComputedStyle(p).color; p.remove(); return c; }")

    def test_a_decision_card_letters_its_options_outlines_the_recommended_one_and_turns_green_when_decided(self):
        self.decision_round()
        self.assertEqual(self.page("Array.from(block('q-tz').querySelectorAll('.letter')).map(function (n) {"
                                   " return n.textContent; })"), ["A", "B"])
        self.assertEqual(self.page("Array.from(block('q-tz').querySelectorAll('.option.recommended')).map(function (n) {"
                                   " return n.dataset.option; })"), ["local"])
        self.assertIn("Recommended", self.page(f"{self.option_of('local')}.textContent"))
        border = f"getComputedStyle({self.option_of('local')}).borderTopColor"
        self.assertNotEqual(self.page(border), self.page(f"getComputedStyle({self.option_of('utc')}).borderTopColor"))
        self.assertEqual(self.page("block('q-tz').querySelector('.chip.state').textContent"), "Open")
        card = "getComputedStyle(block('q-tz').querySelector(':scope > .body')).borderTopColor"
        open_colour = self.page(card)
        self.page(f"{self.option_of('utc')}.querySelector('.o-ex').click(); true")   # a click anywhere on an option picks it
        self.wait("block('q-tz').querySelector('.chip.state').textContent === 'Decided: B'")
        self.assertNotEqual(self.page(card), open_colour)   # the card turns green
        self.assertTrue(self.page(f"{self.option_of('utc')}.hasAttribute('data-picked')"))

    def rating_rows(self, option_id):
        return self.page(f"Array.from({self.option_of(option_id)}.querySelectorAll('.rating')).map(function (r) {{"
                         " return [r.querySelector('.r-label').textContent, r.querySelectorAll('.r-bar i.on').length,"
                         " r.querySelectorAll('.r-bar i').length, r.querySelector('.r-num').textContent,"
                         " r.querySelector('.r-word').textContent]; })")

    def test_each_rating_is_a_five_segment_bar_with_its_label_number_and_anchor_word(self):
        self.decision_round()
        self.assertEqual(self.rating_rows("local"), [["Easy to use", 5, 5, "5", "effortless"],
                                                     ["Gets it right", 4, 5, "4", "right, with a small gap"],
                                                     ["Safe to do", 4, 5, "4", "low risk"],
                                                     ["Cheap to build", 3, 5, "3", "moderate"]])
        self.assertEqual(self.rating_rows("utc"), [["Easy to use", 2, 5, "2", "awkward"],   # a number-only rating
                                                   ["Gets it right", 5, 5, "5", "no known gaps"],
                                                   ["Safe to do", 3, 5, "3", "some risk, can be undone"],
                                                   ["Cheap to build", 5, 5, "5", "almost free"]])
        for scheme in ["dark", "light"]:
            self.theme(scheme)
            colours = self.page(f"(function () {{ {self.TOKEN} var bar = {self.option_of('local')}.querySelector('.r-bar');"
                                " return Array.from(bar.querySelectorAll('i')).map(function (seg, i) {"
                                " return [getComputedStyle(seg).backgroundColor, token('--r' + (i + 1))]; }); })()")
            self.assertEqual([c[0] for c in colours], [c[1] for c in colours], scheme)   # each segment has its level's colour
            self.assertEqual(len({c[1] for c in colours}), 5, scheme)
            empty = self.page(f"getComputedStyle({self.option_of('local')}.querySelectorAll('.rating')[3]"
                              ".querySelectorAll('.r-bar i')[4]).backgroundColor")
            self.assertNotIn(empty, [c[1] for c in colours], scheme)   # an empty segment has no level colour
        # The reason is not inline: it waits in the closed detail.
        self.assertTrue(self.page(f"Array.from({self.option_of('local')}.querySelectorAll('.r-detail')).every("
                                  "function (d) { return !d.checkVisibility(); })"))

    def test_a_click_on_a_rating_shows_what_its_scale_measures_what_the_score_means_and_the_reason(self):
        self.decision_round()
        rating = f"{self.option_of('local')}.querySelectorAll('.rating')[1]"
        button = f"{rating}.querySelector('button.r-btn')"
        self.assertEqual(self.page(f"[{button}.getAttribute('aria-expanded'), {button}.tabIndex >= 0]"), ["false", True])
        detail = self.page(f"document.getElementById({button}.getAttribute('aria-controls')) === {rating}.querySelector('.r-detail')")
        self.assertTrue(detail)
        self.page(f"{button}.click(); true")
        shown = self.wait(f"{button}.getAttribute('aria-expanded') === 'true' && {rating}.querySelector('.r-detail').checkVisibility()"
                          f" && {rating}.querySelector('.r-detail').textContent")
        self.assertIn("Gets it right: How fully and reliably the option does the right thing", shown)
        self.assertIn("1 often wrong · 2 misses important cases · 3 right with known gaps · 4 right, with a small gap · "
                      "5 no known gaps", shown)
        self.assertIn("4 of 5: right, with a small gap. Why: head office sums three cut-offs.", shown)
        self.assertEqual(self.answers(), [])   # a click on a rating does not pick its option
        self.page(f"{button}.click(); true")
        self.wait(f"{button}.getAttribute('aria-expanded') === 'false' && !{rating}.querySelector('.r-detail').checkVisibility()")
        old = f"{self.option_of('utc')}.querySelectorAll('.rating')[0]"
        self.page(f"{old}.querySelector('button').click(); true")
        shown = self.wait(f"{old}.querySelector('.r-detail').checkVisibility() && {old}.querySelector('.r-detail').textContent")
        self.assertIn("Easy to use: How easy and pleasant", shown)
        self.assertIn("2 of 5: awkward", shown)

    def shortcomings(self, option_id):
        return self.page(f"(function () {{ var s = {self.option_of(option_id)}.querySelector('.short');"
                         " return [s.tagName, s.querySelector('.short-head').textContent,"
                         " Array.from(s.querySelectorAll('li')).map(function (li) { return li.textContent; }),"
                         " s.checkVisibility(), s.querySelectorAll('details, summary').length]; })()")

    def test_each_option_shows_its_shortcomings_the_weakest_point_first_then_each_rating_of_three_or_less(self):
        self.decision_round()
        self.assertEqual(self.shortcomings("local"),
                         ["DIV", "Shortcomings · 2", ["Weakest point: Head office sums three cut-off times.",
                                                     "Cheap to build 3/5: needs each store's time zone"], True, 0])
        self.assertEqual(self.shortcomings("utc"),
                         ["DIV", "Shortcomings · 3", ["Weakest point: Nobody thinks in UTC.",
                                                     "Easy to use 2/5: awkward",
                                                     "Safe to do 3/5: some risk, can be undone"], True, 0])

    def answers_when(self, ready):
        """The (option, note) of each answer, once ready() is true for them, or as they are after 5 s."""
        for _ in range(50):
            got = [(a["option"], a.get("note")) for a in self.answers()]
            if ready(got):
                break
            time.sleep(0.1)
        return got

    def test_the_leader_adds_a_note_to_the_pick_and_an_invited_person_has_no_note_box(self):
        self.decision_round()
        note = "block('q-tz').querySelector('.d-foot textarea')"
        self.page(f"{note}.value = 'Ask finance first.'; true")
        self.pick_on_page("q-tz", "local")
        self.wait("ownText('q-tz').indexOf('Your pick: Store') >= 0")
        self.assertEqual(self.answers_when(lambda a: a), [("local", "Ask finance first.")])
        self.page(f"{note}.value = 'Finance agreed.'; {note}.dispatchEvent(new Event('input', {{bubbles: true}}));"
                  " block('q-tz').querySelector('.d-foot button.save-note').click(); true")   # Save sends a changed note
        self.assertEqual(self.answers_when(lambda a: a and a[0][1] == "Finance agreed."), [("local", "Finance agreed.")])
        self.assertEqual(self.page(f"{note}.value"), "Finance agreed.")   # a poll keeps the note in its box
        self.open_as_invited()
        self.wait("block('q-tz') !== null")
        self.assertIsNone(self.page(note))

    # The note box: Save stores the note, and the box says whether it is saved.

    NOTE = "block('{0}').querySelector('.d-foot textarea')"

    def note_box(self, question_id="q-tz"):
        return self.NOTE.format(question_id)

    def note_state(self, question_id="q-tz"):
        return f"block('{question_id}').querySelector('.note-state').textContent"

    def type_note(self, text, question_id="q-tz"):
        self.page(f"var box = {self.note_box(question_id)}; box.value = {json.dumps(text)};"
                  " box.dispatchEvent(new Event('input', {bubbles: true})); true")

    def press_save(self, question_id="q-tz"):
        self.page(f"block('{question_id}').querySelector('.d-foot button.save-note').click(); true")

    def test_with_a_pick_save_stores_the_note_and_the_box_shows_the_time_the_server_saved_it(self):
        self.decision_round()
        self.pick_on_page("q-tz", "local")
        self.wait("ownText('q-tz').indexOf('Your pick: Store') >= 0")
        self.assertEqual(self.page(self.note_state()), "")   # no note: nothing to say
        self.type_note("Finance agreed.")
        self.assertEqual(self.page(self.note_state()), "Not saved")
        # Leaving the box sends nothing by itself.
        self.page(f"var box = {self.note_box()}; box.focus(); box.dispatchEvent(new Event('change', {{bubbles: true}}));"
                  " box.blur(); true")
        time.sleep(1)
        self.assertEqual(self.answers_when(lambda a: False), [("local", None)])
        self.assertEqual(self.page(self.note_state()), "Not saved")
        # Save waits for the server, so a second click cannot send the pick twice.
        self.assertTrue(self.page("var save = block('q-tz').querySelector('.d-foot button.save-note'); save.click();"
                                  " save.disabled"))
        self.assertEqual(self.answers_when(lambda a: a and a[0][1]), [("local", "Finance agreed.")])
        at = self.answers()[0]["at"]
        want = self.page(f"'Saved ' + new Date({json.dumps(at)}).toLocaleTimeString([], {{hour: '2-digit', minute: '2-digit'}})")
        self.assertEqual(self.wait(f"{self.note_state()} !== 'Not saved' && {self.note_state()}"), want)
        self.open_review(f"{self.base}/?t={self.leader}")   # a reload reads the time from the server
        self.wait(f"!!{self.note_box()} && {self.note_box()}.value === 'Finance agreed.'")
        self.assertEqual(self.page(self.note_state()), want)

    def test_without_a_pick_save_posts_the_note_as_a_comment_on_the_card(self):
        self.decision_round()
        self.type_note("Is UTC used anywhere today?")
        self.assertEqual(self.page(self.note_state()), "Not saved")
        self.press_save()
        self.wait(f"{self.note_state()} === 'Saved as a comment'")
        self.assertEqual(self.page(f"{self.note_box()}.value"), "")
        self.assertEqual([(c["block"], c["text"], c.get("kind")) for c in self.comments()],
                         [("q-tz", "Is UTC used anywhere today?", None)])
        self.assertEqual(self.answers(), [])   # no pick is made
        self.wait("threadText('q-tz').indexOf('Is UTC used anywhere today?') >= 0")
        self.type_note("And")
        self.assertEqual(self.page(self.note_state()), "Not saved")

    def test_a_save_the_server_refuses_shows_why_and_keeps_the_text(self):
        self.decision_round()
        self.pick_on_page("q-tz", "local")
        self.wait("ownText('q-tz').indexOf('Your pick: Store') >= 0")
        too_long = "x" * 1001
        self.type_note(too_long)
        self.press_save()
        error = self.wait("block('q-tz').querySelector('.d-foot .error').textContent")
        self.assertIn("note", error)
        self.assertEqual(self.page(f"{self.note_box()}.value"), too_long)
        self.assertEqual(self.page(self.note_state()), "Not saved")
        self.assertEqual(self.answers_when(lambda a: False), [("local", None)])

    def test_the_submit_dialog_names_each_card_whose_note_box_holds_unsaved_text(self):
        self.decision_round(self.question("q-2", "Question two?"), self.question("q-3", "Question three?"))
        self.type_note("Saved one.", "q-3")
        self.press_save("q-3")
        self.wait(f"{self.note_state('q-3')} === 'Saved as a comment'")
        self.type_note("Not saved yet.", "q-2")
        self.page(f"{self.submit_button()}.click(); true")
        self.wait(f"{self.submit_dialog()}.open")
        unsaved = self.page(f"Array.from({self.submit_dialog()}.querySelectorAll('.warn.unsaved li')).map(function (li) {{"
                            " return li.textContent; })")
        self.assertEqual(unsaved, ["Question two?"])
        self.assertIn("not saved", self.page(f"{self.submit_dialog()}.querySelector('.warn.unsaved').textContent"))
        self.page(f"{self.submit_dialog()}.close(); true")
        self.type_note("", "q-2")   # an empty box has nothing to lose
        self.page(f"{self.submit_button()}.click(); true")
        self.wait(f"{self.submit_dialog()}.open")
        self.assertIsNone(self.page(f"{self.submit_dialog()}.querySelector('.warn.unsaved')"))

    def test_a_saved_note_deleted_from_the_box_holds_a_new_round_back(self):
        self.decision_round()
        self.post(f"/api/answers?t={self.leader}", {"question": "q-tz", "option": "utc", "note": "Ask finance."})
        self.wait(f"{self.note_box()}.value === 'Ask finance.'")
        self.type_note("")
        self.assertEqual(self.page(self.note_state()), "Not saved")
        self.publish({"blocks": [{"id": "month", "type": "section", "title": "Month-end", "blocks": [self.decision()]}]},
                     name="round2.json")
        self.wait("document.getElementById('reload').textContent.indexOf('round 3') >= 0")   # the round waits
        self.assertEqual(self.page(f"{self.note_box()}.value"), "")

    def test_a_redraw_keeps_the_unsaved_note_and_its_state(self):
        self.decision_round()
        self.type_note("Half a note")
        self.claude_says("Clearer wording.", {"blocks": [{"id": "tz-intro", "text": "Stores are in 3 time zones."}]})
        self.wait(f"{self.chat_text()}.indexOf('Clearer wording.') >= 0")
        self.press_in_chat("Apply")   # Apply draws the whole round again
        self.wait("ownText('tz-intro').indexOf('3 time zones') >= 0")
        self.assertEqual(self.page(f"[{self.note_box()}.value, {self.note_state()}]"), ["Half a note", "Not saved"])
        # A pick from another page does not overwrite the unsaved text.
        self.post(f"/api/answers?t={self.leader}", {"question": "q-tz", "option": "utc", "note": "From elsewhere."})
        self.wait("ownText('q-tz').indexOf('Your pick: UTC') >= 0")
        self.assertEqual(self.page(f"[{self.note_box()}.value, {self.note_state()}]"), ["Half a note", "Not saved"])

    # The keys: J/K, N, C, 1-9 and Ctrl/Cmd+Enter. None fires while the reader types in a text box.

    def key(self, name, ctrl=False):
        self.page("(document.activeElement || document.body).dispatchEvent(new KeyboardEvent('keydown',"
                  f" {{key: {json.dumps(name)}, ctrlKey: {json.dumps(ctrl)}, bubbles: true, cancelable: true}})); true")

    def focused_block(self):
        return self.page("(function () { var n = document.activeElement.closest('[data-block]'); return n && n.dataset.block; })()")

    def test_j_and_k_move_between_items_n_goes_to_the_next_open_question_and_c_comments_on_the_item(self):
        self.decision_round({"id": "tz-after", "type": "paragraph", "text": "After the question."})
        self.key("j")
        self.assertEqual(self.focused_block(), "tz-intro")
        self.key("j")
        self.assertEqual(self.focused_block(), "q-tz")
        self.key("j")
        self.assertEqual(self.focused_block(), "tz-after")
        self.key("k")
        self.assertEqual(self.focused_block(), "q-tz")
        self.key("k")
        self.key("n")
        self.assertEqual(self.focused_block(), "q-tz")
        self.key("k")
        self.key("c")
        self.wait("!document.getElementById('composer').hidden && document.activeElement === document.querySelector('#composer textarea')")
        self.assertIn("Stores are in three", self.page("document.querySelector('#composer .hint').textContent"))

    def test_number_keys_pick_an_option_of_the_card_in_focus_and_no_key_fires_in_a_text_box(self):
        self.decision_round()
        self.key("n")
        self.key("2")
        self.wait("block('q-tz').querySelector('.chip.state').textContent === 'Decided: B'")
        self.assertEqual([a["option"] for a in self.answers()], ["utc"])
        self.key("9")   # no ninth option: nothing changes
        self.page("block('q-tz').querySelector('.d-foot textarea').focus(); true")
        for name in ["1", "j", "n", "c"]:
            self.key(name)
        self.assertEqual(self.page("document.activeElement.tagName"), "TEXTAREA")
        self.assertTrue(self.page("document.getElementById('composer').hidden"))
        self.key("Enter", ctrl=True)
        self.assertFalse(self.page(f"{self.submit_dialog()}.open"))
        self.assertEqual([a["option"] for a in self.answers()], ["utc"])

    def test_ctrl_enter_opens_the_submit_dialog_and_the_rail_lists_the_keys_this_reader_has(self):
        self.size(1440)
        self.decision_round()
        self.key("Enter", ctrl=True)
        self.wait(f"{self.submit_dialog()}.open")
        self.page(f"{self.submit_dialog()}.close(); true")
        keys = "Array.from(document.querySelectorAll('#keys li')).map(function (li) { return li.textContent; })"
        self.assertEqual(self.page(keys), ["J next item", "K previous item", "N next open question",
                                           "C comment on the item", "1–9 pick an option", "Ctrl+Enter submit the round"])
        self.open_as_invited()
        self.wait("block('q-tz') !== null")
        self.assertEqual(self.page(keys), ["J next item", "K previous item", "N next open question",
                                           "C comment on the item", "1–9 vote for an option"])

    # The submit dialog: exactly what Claude receives, and a warning about questions without a pick.

    def test_the_submit_dialog_lists_the_picks_and_the_final_input_and_warns_about_open_questions(self):
        self.decision_round(self.question("q-2", "Question two?"))
        self.post(f"/api/answers?t={self.leader}", {"question": "q-tz", "option": "utc", "note": "Ask finance."})
        self.draft({"summary": "Phones first."})
        self.wait("ownText('q-tz').indexOf('Your pick: UTC') >= 0"
                  " && document.querySelector('#final textarea').value === 'Phones first.'")
        self.page(f"{self.submit_button()}.click(); true")
        shown = self.wait(f"{self.submit_dialog()}.open && {self.submit_dialog()}.textContent")
        self.assertIn("Which time zone ends the month? → B, UTC", shown)
        self.assertIn("Ask finance.", shown)
        self.assertEqual(self.page(f"{self.submit_dialog()}.querySelector('.preview').textContent"), "Phones first.")
        warning = self.page(f"{self.submit_dialog()}.querySelector('.warn').textContent")
        self.assertIn("1 question has no pick", warning)
        self.assertIn("Question two?", warning)
        self.page(f"{self.submit_dialog()}.querySelector('button:not(.primary)').click(); true")
        self.wait(f"!{self.submit_dialog()}.open")
        self.assertFalse(self.state()["submitted"])   # "Keep reviewing" sends nothing
        self.submit_round()
        self.wait(f"{self.bar_text()}.indexOf('Submitted.') >= 0")
        event = json.loads(self.wait_command("--after", "0").stdout)
        self.assertEqual((event["type"], event["input"]), ("submit", "Phones first."))

    def test_the_submit_dialog_without_open_questions_has_no_warning(self):
        self.decision_round()
        self.post(f"/api/answers?t={self.leader}", {"question": "q-tz", "option": "local"})
        self.wait("ownText('q-tz').indexOf('Your pick: Store') >= 0")
        self.page(f"{self.submit_button()}.click(); true")
        shown = self.wait(f"{self.submit_dialog()}.open && {self.submit_dialog()}.textContent")
        self.assertIn("Every question has a pick.", shown)
        self.assertIsNone(self.page(f"{self.submit_dialog()}.querySelector('.warn')"))

    # The progress meter and the Workflow diagram's current step, in both themes.

    def test_the_progress_meter_reads_correctly_at_none_some_and_all_decided_in_both_themes(self):
        self.size(1440)
        self.decision_round(self.question("q-2", "Question two?"))
        def meter():
            return self.page(f"(function () {{ {self.TOKEN} var m = document.querySelector('#bar [role=progressbar]'),"
                             " f = m.querySelector('.fill'), t = m.getBoundingClientRect().width;"
                             " return [Math.round(f.getBoundingClientRect().width / t * 100) + '%', m.getAttribute('aria-label'),"
                             " getComputedStyle(m).backgroundColor === token('--line-strong'),"
                             " getComputedStyle(f).backgroundColor === token('--done')]; })()")
        for scheme in ["dark", "light"]:
            self.theme(scheme)
            self.size(1440)
            self.wait("document.querySelector('#bar [role=progressbar]').checkVisibility()")
            self.assertEqual(meter(), ["0%", "Questions decided", True, True], scheme)
        self.pick_on_page("q-tz", "local")
        self.wait("document.getElementById('progress').textContent.indexOf('1 of 2 decided') >= 0")
        self.assertEqual(meter()[0], "50%")
        self.pick_on_page("q-2", "a")
        self.wait("document.getElementById('progress').textContent.indexOf('2 of 2 decided') >= 0")
        self.assertEqual(meter()[0], "100%")

    def test_the_workflow_diagram_marks_the_current_step_in_the_accent_colour_not_red(self):
        self.set_step("build")
        self.wait("!!document.querySelector('#workflow-tab svg rect.accent')")
        for scheme in ["dark", "light"]:
            self.theme(scheme)
            stroke = self.page(f"(function () {{ {self.TOKEN} var r = document.querySelector('#workflow-tab svg rect.accent');"
                               " var s = getComputedStyle(r).stroke;"
                               " return [s === token('--accent'), s === token('--risk')]; })()")
            self.assertEqual(stroke, [True, False], scheme)

    # Refinements from using the page (#47): grey zero counts, a smaller rail, a colour per importance,
    # earlier comments folded, and a red role for diagrams.

    def count_colour(self, name):
        return self.page(f"(function () {{ {self.TOKEN} var c = getComputedStyle("
                         f"document.querySelector('#filters [data-filter={name}] .count'));"
                         " return [c.color === token('--faint'), c.color === token('--open'),"
                         " c.backgroundColor === token('--open-soft')]; })()")

    def test_a_zero_count_is_grey_and_needs_you_is_amber_only_when_something_needs_the_reader(self):
        self.open_questions_round(answered=["q-1", "q-2", "q-3"])
        self.assertEqual(self.page("document.querySelector('#filters [data-filter=needs] .count').textContent"), "0")
        for scheme in ["dark", "light"]:
            self.theme(scheme)
            self.assertEqual(self.count_colour("needs"), [True, False, False], scheme)
        ana = self.invite_link("Ana").split("?t=")[1]
        self.post(f"/api/comments?t={ana}", {"block": "note", "text": "Is this note needed?"})   # an unread comment
        self.wait("document.querySelector('#filters [data-filter=needs] .count').textContent === '1'")
        for scheme in ["dark", "light"]:
            self.theme(scheme)
            self.assertEqual(self.count_colour("needs"), [False, True, True], scheme)
            self.assertEqual(self.count_colour("all")[1:], [False, False], scheme)   # a count that is not "needs" stays grey

    def test_the_rail_text_is_one_step_smaller_than_the_document_and_follows_the_readers_text_size(self):
        self.size(1440)
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        self.wait(f"!!{self.thread('us-1')}")
        sizes = ("[parseFloat(getComputedStyle(block('us-1').querySelector('.say')).fontSize),"
                 f" parseFloat(getComputedStyle({self.thread('us-1')}.querySelector('.said')).fontSize)]")
        self.assertEqual(self.page(sizes), [17, 15])   # 1.0625rem and .9375rem at 16 px
        self.page("document.documentElement.style.fontSize = '20px'; true")
        self.assertEqual(self.page(sizes), [21.25, 18.75])

    def test_each_importance_has_its_own_colour_and_none_is_red(self):
        def card(question_id, importance):
            return dict(self.question(question_id, f"Question {question_id}?"), importance=importance)
        self.publish({"blocks": [{"id": "first", "type": "section", "title": "First", "blocks": [
            card("q-skim", "Skim"), card("q-check", "Check"), card("q-care", "Decide carefully"), card("q-call", "Your call")]}]})
        self.open_review(f"{self.base}/?t={self.leader}")
        self.wait("block('q-call') !== null")
        chip = ("(function (id) {{ {token} var c = getComputedStyle(block(id).querySelector('.chip.imp'));"
                " return [c.color, c.backgroundColor, c.boxShadow, token('--risk'), token('--risk-soft')]; }})")
        chip = chip.format(token=self.TOKEN)
        for scheme in ["dark", "light"]:
            self.theme(scheme)
            tokens = self.page(f"(function () {{ {self.TOKEN} return ['--muted', '--line', '--accent', '--accent-soft',"
                               " '--open', '--open-soft', '--ink'].map(token); })()")
            muted, line, accent, accent_soft, amber, amber_soft, ink = tokens
            skim, check, care, call = (self.page(f"{chip}('{q}')") for q in ("q-skim", "q-check", "q-care", "q-call"))
            self.assertEqual(skim[:2], [muted, line], scheme)
            self.assertEqual(check[:2], [accent, accent_soft], scheme)
            self.assertEqual(care[:2], [amber, amber_soft], scheme)
            self.assertEqual(call[:2], [ink, "rgba(0, 0, 0, 0)"], scheme)
            self.assertIn(ink, call[2], scheme)   # "Your call" is outlined in ink
            for shown in (skim, check, care, call):
                self.assertNotIn(shown[3], shown[:2], scheme)   # red means risk only
                self.assertNotEqual(shown[1], shown[4], scheme)

    def test_comments_on_items_that_left_the_document_fold_at_the_end_of_the_rail_with_a_count(self):
        self.post(f"/api/comments?t={self.leader}", {"block": "us-2", "text": "Is this story still needed?"})
        self.post(f"/api/comments?t={self.leader}", {"block": "stories-intro", "text": "Shorter, please."})
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        self.publish({"blocks": [{"id": "stories", "type": "section", "title": "User stories",
                                  "blocks": [ROUND["blocks"][0]["blocks"][1]]}]})
        self.open_review(f"{self.base}/?t={self.leader}")
        self.size(1440)   # each new tab has its own size; at 1440 the rail is in the page, not a closed drawer
        earlier = "document.getElementById('earlier')"
        self.wait(f"!{earlier}.hidden && {earlier}.textContent.indexOf('Shorter, please.') >= 0")
        shown = self.page(f"(function () {{ var e = {earlier}, panel = document.getElementById('threads');"
                          " var said = Array.from(e.querySelectorAll('.said'));"
                          " return [e.tagName, e.open, e.querySelector('summary').textContent.trim(),"
                          " panel.lastElementChild === e, said.length, said.some(function (s) { return s.checkVisibility(); }),"
                          f" {self.thread('us-1')}.compareDocumentPosition(e) === Node.DOCUMENT_POSITION_FOLLOWING]; }})()")
        self.assertEqual(shown, ["DETAILS", False, "Earlier comments · 2", True, 2, False, True])
        self.page(f"{earlier}.querySelector('summary').click(); true")
        self.wait(f"{earlier}.open")
        self.wait(f"{earlier}.querySelector('.said').getBoundingClientRect().height > 0")
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "And phones?"})   # the rail redraws
        self.wait("document.querySelectorAll('#rail .thread[data-for=\"us-1\"]').length === 2")
        self.assertTrue(self.page(f"{earlier}.open"))   # a redraw keeps it open

    def test_a_risk_box_in_a_diagram_is_red_in_both_themes(self):
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 120">'
               '<rect class="risk" x="10" y="40" width="100" height="40" rx="6"/></svg>')
        self.publish({"blocks": [{"id": "design", "type": "section", "title": "Design", "blocks": [
            {"id": "d-risk", "type": "diagram", "title": "What fails", "svg": svg}]}]})
        self.open_review(f"{self.base}/?t={self.leader}")
        self.wait("!!block('d-risk') && !!block('d-risk').querySelector('rect.risk')")
        for scheme in ["dark", "light"]:
            self.theme(scheme)
            shown = self.page(f"(function () {{ {self.TOKEN} var r = getComputedStyle(block('d-risk').querySelector('rect.risk'));"
                              " return [r.stroke === token('--risk'), r.fill === token('--risk-soft')]; })()")
            self.assertEqual(shown, [True, True], scheme)

    # Ticket times, the approval mark, Claude's status in the top bar, and a new round without a click.

    TIME_FORMAT = "{month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'}"

    def timed_tickets(self):
        """Three tickets: #10 not started, #11 in progress with a pull request that waits, #12 merged."""
        folder = os.path.join(self.home, "fake-gh")
        os.makedirs(folder, exist_ok=True)

        def issue(number, state, labeled=(), closed_at=None, prs=()):
            return {"number": number, "title": f"Ticket {number}", "state": state, "closedAt": closed_at,
                    "repository": {"nameWithOwner": "lcguid/agent-skills"}, "labels": {"nodes": []},
                    "timelineItems": {"nodes": [{"createdAt": at, "label": {"name": "in-progress"}} for at in labeled]},
                    "closedByPullRequestsReferences": {"nodes": [
                        {"number": n, "state": s, "isDraft": False, "reviewDecision": None, "mergedAt": m,
                         "repository": {"nameWithOwner": "lcguid/agent-skills"}} for n, s, m in prs]}}
        with open(os.path.join(folder, "answer"), "w") as f:
            json.dump({"data": {"repository": {"issue": {"subIssues": {"nodes": [
                issue(10, "OPEN"),
                issue(11, "OPEN", ["2026-12-27T04:01:31Z"], prs=[(61, "OPEN", None)]),
                issue(12, "CLOSED", ["2026-12-27T04:02:05Z"], "2026-12-27T05:04:28Z",
                      prs=[(62, "MERGED", "2026-12-27T05:04:26Z")])]}}}}}, f)
        run("tickets", "--review", self.review, "--repo", "lcguid/agent-skills", "--spec", "51", env=self.env)

    def ticket_row(self, number):
        return (f"Array.from(document.querySelectorAll('#tickets .ticket')).find(function (t) {{"
                f" return t.querySelector('a').textContent.indexOf('#{number} ') === 0; }})")

    def test_each_ticket_shows_started_estimate_and_done_in_local_time_and_late_in_amber(self):
        self.timed_tickets()
        run("estimate", "--review", self.review, "--ticket", "11", "--at", "2020-01-01T09:00:00Z", env=self.env)
        run("estimate", "--review", self.review, "--ticket", "12", "--at", "2099-01-01T09:00:00Z", env=self.env)
        self.page("document.getElementById('tab-progress').click(); true")
        self.wait(f"!!{self.ticket_row(11)} && !!{self.ticket_row(11)}.querySelector('.late')")
        times = self.page("Array.from(document.querySelectorAll('#tickets .ticket')).map(function (t) {"
                          " return Array.from(t.querySelectorAll('.ticket-times > div')).map(function (d) {"
                          " var at = d.querySelector('time'); return [d.querySelector('dt').textContent,"
                          f" at.getAttribute('datetime'), at.textContent === new Date(at.getAttribute('datetime'))"
                          f".toLocaleString([], {self.TIME_FORMAT})]; }}); }})")
        self.assertEqual(times, [
            [],   # not started, no estimate, not done: no times at all
            [["Started", "2026-12-27T04:01:31Z", True], ["Estimate", "2020-01-01T09:00:00Z", True]],
            [["Started", "2026-12-27T04:02:05Z", True], ["Estimate", "2099-01-01T09:00:00Z", True],
             ["Done", "2026-12-27T05:04:26Z", True]]])
        self.assertEqual(self.page(f"{self.ticket_row(11)}.querySelector('.late').textContent"), "late")
        self.assertIsNone(self.page(f"{self.ticket_row(12)}.querySelector('.late')"))   # done, so never late
        self.assertTrue(self.page(f"(function () {{ {self.TOKEN} return getComputedStyle("
                                  f"{self.ticket_row(11)}.querySelector('.late')).color === token('--open'); }})()"))

    def test_a_ticket_whose_pull_request_waits_for_the_leaders_approval_is_marked_with_its_link(self):
        self.timed_tickets()
        self.page("document.getElementById('tab-progress').click(); true")
        self.wait(f"!!{self.ticket_row(11)} && !!{self.ticket_row(11)}.querySelector('.approval')")
        mark = self.page(f"(function () {{ var m = {self.ticket_row(11)}.querySelector('.approval'), a = m.querySelector('a');"
                         " return [m.textContent, a.getAttribute('href'), a.target, a.rel]; })()")
        self.assertEqual(mark[:3], ["Waits for your approval: PR #61", "https://github.com/lcguid/agent-skills/pull/61",
                                    "_blank"])
        self.assertIn("noopener", mark[3])
        self.assertEqual(self.page("document.querySelectorAll('#tickets .approval').length"), 1)

    # The timeline above the ticket list on the Progress tab: a bar per ticket, an hour scale in local time, and a now line.

    @staticmethod
    def at(minutes):
        """A time in GitHub's form, some minutes from now (before now when negative)."""
        moment = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=minutes)
        return moment.strftime("%Y-%m-%dT%H:%M:%SZ")

    def live_tickets(self, merge_11=False):
        """Five tickets around now: #12 done, #13 past its estimate, #11 building, #14 with a PR open,
        #10 not started. Every title has the same "review-room: " start, as the tickets of one spec do."""
        folder = os.path.join(self.home, "fake-gh")
        os.makedirs(folder, exist_ok=True)

        def issue(number, title, state, started=None, closed_at=None, prs=()):
            return {"number": number, "title": "review-room: " + title, "state": state, "closedAt": closed_at,
                    "repository": {"nameWithOwner": "lcguid/agent-skills"},
                    "labels": {"nodes": [{"name": "in-progress"}] if started else []},
                    "timelineItems": {"nodes": [{"createdAt": started, "label": {"name": "in-progress"}}] if started else []},
                    "closedByPullRequestsReferences": {"nodes": [
                        {"number": n, "state": s, "isDraft": False, "reviewDecision": "APPROVED", "mergedAt": m,
                         "repository": {"nameWithOwner": "lcguid/agent-skills"}} for n, s, m in prs]}}
        self.times = t = {name: self.at(minutes) for name, minutes in
                          [("done", -240), ("merged", -1), ("late", -60), ("building", 60), ("review", 30)]}
        nodes = [issue(10, "<img src=x> not yet", "OPEN"),
                 issue(11, "Building now", "CLOSED" if merge_11 else "OPEN", self.at(-120),
                       t["merged"] if merge_11 else None, prs=[(71, "MERGED", t["merged"])] if merge_11 else ()),
                 issue(12, "Done early", "CLOSED", self.at(-300), t["done"], prs=[(72, "MERGED", t["done"])]),
                 issue(13, "Past its estimate", "OPEN", self.at(-200)),
                 issue(14, "Waits in review", "OPEN", self.at(-90), prs=[(74, "OPEN", None)])]
        with open(os.path.join(folder, "answer"), "w") as f:
            json.dump({"data": {"repository": {"issue": {"subIssues": {"nodes": nodes}}}}}, f)
        if merge_11:
            return
        run("tickets", "--review", self.review, "--repo", "lcguid/agent-skills", "--spec", "51", env=self.env)
        for ticket, name in [(11, "building"), (13, "late"), (14, "review")]:
            run("estimate", "--review", self.review, "--ticket", str(ticket), "--at", t[name], env=self.env)
        self.page("document.getElementById('tab-progress').click(); true")
        self.wait("document.querySelectorAll('#timeline [data-ticket]').length === 5"
                  " && !!document.querySelector('#timeline [data-ticket=\"13\"][data-bar=late]')"
                  " && !!document.querySelector('#timeline [data-ticket=\"14\"][data-bar=building]')")

    ROWS = ("Array.from(document.querySelectorAll('#timeline [data-ticket]')).map(function (r) {"
            " var bar = r.querySelector('rect'); return [Number(r.dataset.ticket), r.dataset.bar,"
            " bar && bar.getAttribute('class'), r.querySelector('.label').textContent, r.querySelector('.name').textContent]; })")

    @staticmethod
    def right_of(number):
        return (f"(function () {{ var b = document.querySelector('#timeline [data-ticket=\"{number}\"] rect');"
                " return Number(b.getAttribute('x')) + Number(b.getAttribute('width')); })()")

    NOW_X = "Number(document.querySelector('#timeline .now line').getAttribute('x1'))"   # in the drawing's units

    def test_the_timeline_shows_a_bar_for_each_ticket_coloured_by_its_state_above_the_ticket_list(self):
        self.live_tickets()
        self.assertEqual(self.page(self.ROWS), [
            [12, "done", "service", "done " + self.page_time(self.times["done"]), "Done early"],
            [13, "late", "risk", "late · est. " + self.page_time(self.times["late"]), "Past its estimate"],
            [11, "building", "actor", "In progress · est. " + self.page_time(self.times["building"]), "Building now"],
            [14, "building", "actor", "PR open · est. " + self.page_time(self.times["review"]), "Waits in review"],
            [10, "waiting", None, "waiting to start", "<img src=x> not yet"]])
        self.assertIsNone(self.page("document.querySelector('#timeline img')"))   # a title is text, never markup
        self.assertEqual(self.page("document.querySelector('#timeline [data-ticket=\"12\"] title').textContent"),
                         "#12 review-room: Done early")   # the full title shows on hover
        now_x = self.page(self.NOW_X)
        self.assertLess(self.page(self.right_of(12)), now_x)                        # done: to the done time
        self.assertAlmostEqual(self.page(self.right_of(13)), now_x, delta=0.5)       # late: red to now
        self.assertGreater(self.page(self.right_of(11)), now_x)                     # building: to the estimate
        self.assertGreater(self.page(self.right_of(11)), self.page(self.right_of(14)))
        self.assertTrue(self.page("!!(document.getElementById('timeline').compareDocumentPosition("
                                  "document.querySelector('#tickets .ticket-list')) & Node.DOCUMENT_POSITION_FOLLOWING)"))
        for scheme in ["dark", "light"]:
            self.theme(scheme)
            colours = self.page(f"(function () {{ {self.TOKEN} return ['service', 'risk', 'actor'].map(function (c) {{"
                                " return getComputedStyle(document.querySelector('#timeline rect.' + c)).stroke; }); })()")
            self.assertEqual(colours, self.page(f"(function () {{ {self.TOKEN} return [token('--done'), token('--risk'),"
                                                " token('--accent')]; })()"), scheme)

    def page_time(self, at):
        """How the page writes a time on the timeline: hours and minutes in the reader's time zone."""
        return self.page(f"(function () {{ var d = new Date({json.dumps(at)});"
                         " return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); })()")

    def test_the_timeline_has_an_hour_scale_in_local_time_and_a_line_for_now(self):
        self.live_tickets()
        ticks = self.page("Array.from(document.querySelectorAll('#timeline .tick')).map(function (t) {"
                          " var d = new Date(t.dataset.at); return [t.querySelector('text').textContent,"
                          " String(d.getHours()).padStart(2, '0') + ':00', d.getMinutes(), d.getSeconds(),"
                          " t.querySelector('line').getBoundingClientRect().left]; })")
        self.assertGreaterEqual(len(ticks), 3)
        for label, hour, minutes, seconds, _ in ticks:
            self.assertEqual((label, minutes, seconds), (hour, 0, 0))   # whole hours of the reader's clock
        xs = [t[4] for t in ticks]
        self.assertEqual(xs, sorted(xs))
        self.assertLessEqual(xs[0], self.page("document.querySelector('#timeline [data-ticket=\"12\"] rect')"
                                              ".getBoundingClientRect().left"))   # the scale starts before the first start
        now = self.page("(function () { var n = document.querySelector('#timeline .now'); var d = new Date(n.dataset.at);"
                        " return [n.querySelector('text').textContent, 'now ' + String(d.getHours()).padStart(2, '0') + ':'"
                        " + String(d.getMinutes()).padStart(2, '0'), Math.abs(Date.now() - d) < 60000]; })()")
        self.assertEqual(now[0], now[1])
        self.assertTrue(now[2])
        self.assertTrue(self.page("document.querySelector('#timeline .now line').classList.contains('thick')"))
        drawn = self.page("document.querySelector('#timeline .now').dataset.at")
        self.wait(f"document.querySelector('#timeline .now').dataset.at > {json.dumps(drawn)}")   # each refresh of the list moves it on

    def test_the_timeline_follows_the_ticket_list_when_it_updates(self):
        self.live_tickets()
        self.live_tickets(merge_11=True)
        self.wait("!!document.querySelector('#timeline [data-ticket=\"11\"][data-bar=done]')")
        self.assertLess(self.page(self.right_of(11)), self.page(self.NOW_X))
        self.assertIn("Merged", self.page(f"{self.ticket_row(11)}.textContent"))

    def test_on_a_phone_the_timeline_scrolls_inside_its_own_box_and_the_page_does_not(self):
        self.live_tickets()
        self.size(390, 844)
        box = "document.getElementById('timeline').querySelector('.drawing')"
        self.wait(f"{box}.getBoundingClientRect().width < window.innerWidth")
        self.assertFalse(self.page("document.documentElement.scrollWidth > window.innerWidth"))
        self.assertEqual(self.page(f"getComputedStyle({box}).overflowX"), "auto")
        self.assertGreater(self.page(f"{box}.scrollWidth"), self.page(f"{box}.clientWidth"))   # text stays readable

    # The Progress tab: Claude's status in full, the timeline and the ticket list, after Now, Review and Workflow.

    def progress_status(self):
        return "document.getElementById('progress-status')"

    def test_the_progress_tab_comes_last_and_holds_the_status_then_the_timeline_then_the_ticket_list(self):
        self.assertEqual(self.page("Array.from(document.querySelectorAll('#bar [role=tab]')).map(function (t) {"
                                   " return t.textContent; })"), ["Now", "Review", "Workflow", "Progress"])
        self.assertTrue(self.page("document.getElementById('progress-tab').hidden"))
        run("status", "--review", self.review, "--waiting", "Approve PR #61",
            "--link", "https://github.com/lcguid/agent-skills/pull/61", env=self.env)
        self.live_tickets()
        # The same tab pattern: the arrow key moves from Workflow to Progress.
        self.page("document.getElementById('tab-workflow').focus();"
                  " document.getElementById('tab-workflow').dispatchEvent(new KeyboardEvent('keydown',"
                  " {key: 'ArrowRight', bubbles: true})); true")
        self.wait("!document.getElementById('progress-tab').hidden")
        self.assertEqual(self.page("[document.activeElement.id, document.activeElement.getAttribute('aria-selected'),"
                                   " document.getElementById('review-tab').hidden, document.getElementById('workflow-tab').hidden]"),
                         ["tab-progress", "true", True, True])
        status = self.wait(f"{self.progress_status()}.textContent.indexOf('Approve PR #61') >= 0 && {self.progress_status()}.textContent")
        self.assertIn("Waiting for you", status)
        self.assertEqual(self.page(f"{self.progress_status()}.querySelector('a').getAttribute('href')"),
                         "https://github.com/lcguid/agent-skills/pull/61")
        self.assertTrue(self.page(f"{self.progress_status()}.checkVisibility() && document.getElementById('timeline')"
                                  ".checkVisibility() && document.querySelector('#tickets .ticket-list').checkVisibility()"))
        order = ("!!(document.querySelector({0}).compareDocumentPosition(document.querySelector({1}))"
                 " & Node.DOCUMENT_POSITION_FOLLOWING)")
        self.assertTrue(self.page(order.format("'#progress-status'", "'#timeline'")))
        self.assertTrue(self.page(order.format("'#timeline'", "'#tickets .ticket-list'")))
        run("status", "--review", self.review, "--working", "Building #54", env=self.env)
        status = self.wait(f"{self.progress_status()}.textContent.indexOf('Building #54') >= 0 && {self.progress_status()}.textContent")
        self.assertIn("Claude is working", status)
        run("status", "--review", self.review, "--clear", env=self.env)
        self.wait(f"{self.progress_status()}.textContent.indexOf('No status') >= 0")

    def test_the_workflow_tab_keeps_the_flow_and_says_that_progress_lives_on_the_progress_tab(self):
        self.live_tickets()
        self.page("document.getElementById('tab-workflow').click(); true")
        self.wait("!document.getElementById('workflow-tab').hidden")
        self.assertIsNone(self.page("document.querySelector('#workflow-tab #timeline, #workflow-tab #tickets')"))
        self.assertTrue(self.page("!!document.querySelector('#workflow-tab .drawing svg')"
                                  " && document.querySelectorAll('#workflow-tab .flow-steps > li').length === 5"))
        self.assertIn("Progress tab", self.page("document.getElementById('workflow-tab').textContent"))
        self.page("document.querySelector('#workflow-tab .to-progress').click(); true")
        self.wait("!document.getElementById('progress-tab').hidden && document.getElementById('workflow-tab').hidden")

    def test_without_a_linked_spec_the_progress_tab_says_so(self):
        self.page("document.getElementById('tab-progress').click(); true")
        self.wait("!document.getElementById('progress-tab').hidden")
        text = self.wait("document.getElementById('progress-tab').textContent.indexOf('No spec issue is linked yet') >= 0"
                         " && document.getElementById('progress-tab').textContent")
        self.assertIn("No status", text)
        self.assertIsNone(self.page("document.getElementById('timeline')"))

    def test_the_timeline_shows_a_short_label_and_keeps_the_full_title_in_the_list_and_the_accessible_name(self):
        folder = os.path.join(self.home, "fake-gh")
        os.makedirs(folder, exist_ok=True)
        titles = {20: "review-room conversations 1: chat-bubble threads with Waiting/Answered",
                  21: "Review-room: a Progress tab", 22: "Plain title without a prefix"}
        nodes = [{"number": n, "title": title, "state": "OPEN", "repository": {"nameWithOwner": "lcguid/agent-skills"},
                  "labels": {"nodes": []}, "closedByPullRequestsReferences": {"nodes": []}} for n, title in titles.items()]
        with open(os.path.join(folder, "answer"), "w") as f:
            json.dump({"data": {"repository": {"issue": {"subIssues": {"nodes": nodes}}}}}, f)
        run("tickets", "--review", self.review, "--repo", "lcguid/agent-skills", "--spec", "51", env=self.env)
        self.page("document.getElementById('tab-progress').click(); true")
        self.wait("document.querySelectorAll('#timeline [data-ticket]').length === 3")
        rows = self.page("Array.from(document.querySelectorAll('#timeline [data-ticket]')).map(function (r) {"
                         " return [Number(r.dataset.ticket), r.querySelector('.name').textContent,"
                         " r.getAttribute('aria-label'), r.querySelector('title').textContent]; })")
        self.assertEqual(rows, [
            [20, "chat-bubble threads with Waiting/Answered", "#20 " + titles[20], "#20 " + titles[20]],
            [21, "a Progress tab", "#21 " + titles[21], "#21 " + titles[21]],
            [22, "Plain title without a prefix", "#22 " + titles[22], "#22 " + titles[22]]])
        self.assertEqual(self.page("Array.from(document.querySelectorAll('#tickets .ticket a')).map(function (a) {"
                                   " return a.textContent; })"), ["#" + str(n) + " " + t for n, t in titles.items()])

    def test_the_status_in_the_top_bar_opens_the_progress_tab(self):
        run("status", "--review", self.review, "--waiting", "Approve PR #61",
            "--link", "https://github.com/lcguid/agent-skills/pull/61", env=self.env)
        opener = f"{self.claude_status()}.querySelector('.to-progress')"
        self.wait(f"!!{opener}")
        self.assertEqual(self.page(f"{opener}.textContent"), "Waiting for you")
        self.page(f"{opener}.click(); true")
        self.wait("!document.getElementById('progress-tab').hidden")
        self.assertEqual(self.page("[document.getElementById('tab-progress').getAttribute('aria-selected'),"
                                   " document.getElementById('review-tab').hidden]"), ["true", True])
        self.assertTrue(self.page(f"{self.progress_status()}.contains(document.activeElement)"))

    def claude_status(self):
        return "document.getElementById('claude-status')"

    def test_the_top_bar_shows_waiting_for_you_in_amber_with_a_link_on_every_tab_then_working_then_nothing(self):
        self.assertTrue(self.page(f"{self.claude_status()}.hidden"))
        run("status", "--review", self.review, "--waiting", "Approve PR #61",
            "--link", "https://github.com/lcguid/agent-skills/pull/61", env=self.env)
        shown = self.wait(f"!{self.claude_status()}.hidden && {self.claude_status()}.textContent")
        self.assertIn("Waiting for you", shown)
        self.assertIn("Approve PR #61", shown)
        self.assertEqual(self.page(f"(function () {{ var a = {self.claude_status()}.querySelector('a');"
                                   " return [a.getAttribute('href'), a.target, a.rel.indexOf('noopener') >= 0]; })()"),
                         ["https://github.com/lcguid/agent-skills/pull/61", "_blank", True])
        self.assertTrue(self.page(f"(function () {{ {self.TOKEN} return getComputedStyle({self.claude_status()})"
                                  ".borderTopColor === token('--open'); })()"))
        self.page("document.getElementById('tab-workflow').click(); true")
        self.assertTrue(self.page(f"{self.claude_status()}.checkVisibility()"))   # the bar is on every tab
        run("status", "--review", self.review, "--working", "Building #54 and #55", env=self.env)
        shown = self.wait(f"{self.claude_status()}.textContent.indexOf('Building #54') >= 0 && {self.claude_status()}.textContent")
        self.assertIn("Claude is working", shown)
        self.assertNotIn("Waiting", shown)
        self.assertFalse(self.page(f"(function () {{ {self.TOKEN} return getComputedStyle({self.claude_status()})"
                                   ".borderTopColor === token('--open'); })()"))
        run("status", "--review", self.review, "--clear", env=self.env)
        self.wait(f"{self.claude_status()}.hidden")

    def test_the_tab_title_names_the_topic_and_the_project_and_starts_with_a_marker_while_claude_waits(self):
        self.wait("document.title === 'CSV export · demo'")
        run("status", "--review", self.review, "--waiting", "Approve PR #61", env=self.env)
        self.wait("document.title === '● Waiting · CSV export · demo'")
        run("status", "--review", self.review, "--working", "Building #54", env=self.env)
        self.wait("document.title === 'CSV export · demo'")
        run("status", "--review", self.review, "--waiting", "Pick on 3 cards", env=self.env)
        self.wait("document.title.indexOf('● Waiting · ') === 0")
        run("status", "--review", self.review, "--clear", env=self.env)
        self.wait("document.title === 'CSV export · demo'")

    def test_an_invited_persons_tab_title_has_no_waiting_marker_because_claude_waits_for_the_leader(self):
        run("status", "--review", self.review, "--waiting", "Pick on 3 cards", env=self.env)
        self.open_as_invited()
        self.wait(f"!{self.claude_status()}.hidden")
        self.assertEqual(self.page("document.title"), "CSV export · demo")

    # The tab marker: changes that arrive while the tab is in the background count in the title, and the icon
    # gets a green dot. The tests set the page's visibility state as a browser does when the reader changes tabs.

    HIDE_TAB = ("Object.defineProperty(document, 'hidden', {configurable: true, get: function () { return true; }});"
                " Object.defineProperty(document, 'visibilityState', {configurable: true, get: function () { return 'hidden'; }});"
                " document.dispatchEvent(new Event('visibilitychange')); true")
    SHOW_TAB = ("delete document.hidden; delete document.visibilityState;"
                " document.dispatchEvent(new Event('visibilitychange')); true")
    ICON = "document.querySelector('link[rel=icon]').getAttribute('href')"

    def test_changes_received_while_the_tab_is_hidden_count_in_the_title_and_dot_the_icon_until_the_reader_looks(self):
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        self.post(f"/api/asks?t={self.leader}", {"block": "us-2", "text": "Why invite people?"})
        self.wait("threadText('us-1').indexOf('Which browser?') >= 0 && threadText('us-2').indexOf('Why invite') >= 0")
        self.wait("document.title === 'CSV export · demo'")
        self.page(self.HIDE_TAB)
        comment = [c for c in self.comments() if c.get("kind") != "ask"][0]
        run("reply", "--review", self.review, "--comment", comment["id"], "--text", "Any current browser.", env=self.env)
        self.wait("document.title === '(1 new) CSV export · demo'")
        self.assertEqual(self.page(self.ICON), "/icon-new.svg")
        ask = [c for c in self.comments() if c.get("kind") == "ask"][0]
        run("clarify", "--review", self.review, "--ask", ask["id"], "--text", "To share the review.", env=self.env)
        self.wait("document.title === '(2 new) CSV export · demo'")
        self.publish_round_two()
        self.wait("document.title === '(3 new) CSV export · demo'")
        self.page(self.SHOW_TAB)
        self.wait("document.title === 'CSV export · demo'")
        self.assertEqual(self.page(self.ICON), "/icon.svg")

    def test_a_ticket_done_while_the_tab_is_hidden_counts_as_new(self):
        self.live_tickets()
        self.page(self.HIDE_TAB)
        self.live_tickets(merge_11=True)
        self.wait("document.title === '(1 new) CSV export · demo'")
        self.assertEqual(self.page(self.ICON), "/icon-new.svg")

    def test_a_change_received_while_the_reader_looks_at_the_tab_does_not_count(self):
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        self.wait("threadText('us-1').indexOf('Which browser?') >= 0")
        run("reply", "--review", self.review, "--comment", self.comments()[0]["id"], "--text", "Any.", env=self.env)
        self.wait("threadText('us-1').indexOf('Any.') >= 0")
        self.page(self.HIDE_TAB)
        self.page(self.SHOW_TAB)
        self.assertEqual(self.page("document.title"), "CSV export · demo")
        self.assertEqual(self.page(self.ICON), "/icon.svg")

    def test_waiting_for_the_leader_wins_over_the_count_and_the_dot(self):
        self.post(f"/api/comments?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        self.wait("threadText('us-1').indexOf('Which browser?') >= 0")
        self.page(self.HIDE_TAB)
        run("status", "--review", self.review, "--waiting", "Approve PR #61", env=self.env)
        run("reply", "--review", self.review, "--comment", self.comments()[0]["id"], "--text", "Any.", env=self.env)
        self.wait("threadText('us-1').indexOf('Any.') >= 0")
        self.wait("document.title === '● Waiting · CSV export · demo'")
        self.assertEqual(self.page(self.ICON), "/icon.svg")
        run("status", "--review", self.review, "--clear", env=self.env)
        self.wait("document.title === '(1 new) CSV export · demo'")   # the count kept going under the marker
        self.assertEqual(self.page(self.ICON), "/icon-new.svg")

    def test_the_header_shows_the_project_next_to_the_round_and_the_tab_has_the_icon(self):
        self.assertIn("demo · Round 1", self.page("document.getElementById('meta').textContent"))
        self.assertEqual(self.page("document.querySelector('link[rel=icon]').getAttribute('href')"), "/icon.svg")

    def test_an_invited_person_sees_that_claude_waits_for_the_leader_not_for_them(self):
        run("status", "--review", self.review, "--waiting", "Pick on 3 cards", env=self.env)
        self.open_as_invited()
        shown = self.wait(f"!{self.claude_status()}.hidden && {self.claude_status()}.textContent")
        self.assertIn("Claude waits for the leader", shown)
        self.assertIn("Pick on 3 cards", shown)
        self.assertNotIn("Waiting for you", shown)

    def publish_round_two(self):
        self.publish({"changes": ["Story 1 now names the phone."], "blocks": [
            {"id": "stories", "type": "section", "title": "User stories", "text": "What the leader needs.", "blocks": [
                {"id": "stories-intro", "type": "paragraph", "text": "Each story is one item."},
                {"id": "us-1", "type": "item", "text": "As the leader, I want a page on my phone."},
                {"id": "us-2", "type": "item", "text": "As the leader, I want to invite people."}]}]})

    def reload_bar(self):
        return "document.getElementById('reload').textContent"

    def test_a_new_round_appears_without_a_click_and_keeps_the_scroll_position_and_the_open_thread(self):
        self.page("document.body.style.paddingBottom = '3000px'; true")   # room to scroll
        self.post(f"/api/comments?t={self.leader}", {"block": "us-2", "text": "Invite by email?"})
        self.wait(f"!!{self.thread('us-2')}")
        self.page(f"{self.thread('us-2')}.querySelector('.t-anchor').click(); true")
        self.wait(f"{self.thread('us-2')}.hasAttribute('data-active')")
        # The click scrolls story 2 into view smoothly. A script scroll does not stop that, as a reader's
        # wheel does, so the reader's place is taken only when the page stands still.
        self.page("new Promise(function (done) { var y = -1, still = 0; (function look() {"
                  " still = scrollY === y ? still + 1 : 0; y = scrollY;"
                  " if (still >= 10) done(true); else setTimeout(look, 20); })(); })")
        # The reader reads story 2: it sits a third down the screen, where the page finds the reader's place.
        self.page("document.activeElement.blur();"
                  " var r = block('us-2').getBoundingClientRect(); window.scrollBy(0, (r.top + r.bottom) / 2 - innerHeight / 3);"
                  " window.top0 = block('us-2').getBoundingClientRect().top; true")
        self.publish_round_two()
        self.wait("ownText('us-1').indexOf('phone') >= 0")
        self.assertEqual(self.page(self.reload_bar()), "")
        self.assertIn("What changed in round 2", self.page("document.getElementById('doc').textContent"))
        self.assertIn("Round 2", self.page("document.getElementById('meta').textContent"))
        self.assertTrue(self.page("block('us-1').classList.contains('new')"))
        self.assertTrue(self.page(f"{self.thread('us-2')}.hasAttribute('data-active') && block('us-2').hasAttribute('data-active')"))
        self.assertLess(self.page("Math.abs(block('us-2').getBoundingClientRect().top - window.top0)"), 2)

    def test_with_unsent_text_the_reload_bar_shows_and_the_round_comes_when_the_text_is_sent(self):
        self.page("marker('us-2').click(); true")
        self.wait(f"!!{self.half_typed()} && !document.getElementById('composer').hidden")
        self.page(f"{self.half_typed()}.value = 'Invite by email?'; document.activeElement.blur(); true")
        self.publish_round_two()
        self.wait(f"{self.reload_bar()}.indexOf('round 2') >= 0")
        time.sleep(3.5)   # one more poll: the round still waits, and the text is kept
        self.assertEqual(self.page("ownText('us-1')").count("phone"), 0)
        self.assertEqual(self.page(f"{self.half_typed()}.value"), "Invite by email?")
        self.page("document.querySelector('#composer button[type=submit]').click(); true")
        self.wait("ownText('us-1').indexOf('phone') >= 0")
        self.assertEqual(self.page(self.reload_bar()), "")
        self.assertEqual([c["text"] for c in self.comments()], ["Invite by email?"])

    def test_a_focused_empty_text_box_holds_the_new_round_until_it_loses_the_focus(self):
        self.page("marker('us-2').click(); true")
        self.wait(f"!!{self.half_typed()} && document.activeElement === {self.half_typed()}")
        self.publish_round_two()
        self.wait(f"{self.reload_bar()}.indexOf('round 2') >= 0")
        self.assertEqual(self.page("ownText('us-1')").count("phone"), 0)
        self.page("document.activeElement.blur(); true")
        self.wait("ownText('us-1').indexOf('phone') >= 0")
        self.assertEqual(self.page(self.reload_bar()), "")

    def test_a_final_input_emptied_but_not_saved_holds_the_new_round(self):
        self.wait("!!document.querySelector('#final textarea')")
        self.page("var box = document.querySelector('#final textarea'); box.value = 'Phones first.';"
                  " box.dispatchEvent(new Event('input')); true")
        self.page("Array.from(document.querySelectorAll('#final button')).find(function (b) {"
                  " return b.textContent === 'Save'; }).click(); true")
        self.wait("document.querySelector('#final .preview').textContent === 'Phones first.'")
        self.page("document.querySelector('#final textarea').value = ''; document.activeElement.blur(); true")
        # The poll asks for the round and for the final input at the same time. The round answers last here,
        # so the final input of round 2 arrives while the page still shows round 1.
        self.page("var fetchNow = window.fetch; window.fetch = function (url) { var answer = fetchNow.apply(window, arguments);"
                  " return String(url).indexOf('/api/state') === 0 ? answer.then(function (r) {"
                  " return new Promise(function (done) { setTimeout(done, 1000, r); }); }) : answer; }; true")
        self.publish_round_two()
        self.wait(f"{self.reload_bar()}.indexOf('round 2') >= 0")
        self.assertEqual(self.page("ownText('us-1')").count("phone"), 0)
        self.assertEqual(self.page("document.querySelector('#final textarea').value"), "")   # the deletion is kept

    def test_show_it_now_brings_the_new_round_and_keeps_the_unsent_comment(self):
        self.page("marker('us-2').click(); true")
        self.wait(f"!!{self.half_typed()}")
        self.page(f"{self.half_typed()}.value = 'Half a thought'; true")
        self.publish_round_two()
        self.wait(f"{self.reload_bar()}.indexOf('round 2') >= 0")
        self.press_in_bar("Show it now")
        self.wait("ownText('us-1').indexOf('phone') >= 0")
        self.assertEqual(self.page(f"{self.half_typed()}.value"), "Half a thought")

    # Asks and clarifications: Ask on a block wakes Claude, and the clarification shows under the block.

    EXPLAINS = "own('{0}').find(function (n) {{ return n.classList.contains('explains'); }})"

    def explains(self, block_id):
        return self.EXPLAINS.format(block_id)

    def asks(self):
        return [c for c in self.comments() if c.get("kind") == "ask"]

    def test_the_leader_asks_about_an_item_and_claudes_clarification_shows_under_it_with_the_ask_above(self):
        self.size(1440)
        self.page("press('us-1', 'Ask')")
        self.wait("!document.getElementById('composer').hidden")
        self.assertEqual(self.page("document.querySelector('#composer button[type=submit]').textContent"), "Ask Claude")
        self.page("document.querySelector('#composer textarea').value = 'Do refunds count in the month they happen?';"
                  " document.querySelector('#composer button[type=submit]').click(); true")
        box = self.explains("us-1")
        self.wait(f"!!{box} && {box}.textContent.indexOf('Waiting for Claude') >= 0")
        self.assertIn("You asked: Do refunds count in the month they happen?", self.page(f"{box}.textContent"))
        [ask] = self.asks()
        self.assertEqual((ask["block"], ask["text"]), ("us-1", "Do refunds count in the month they happen?"))
        run("clarify", "--review", self.review, "--ask", ask["id"], "--text",
            "Yes. A refund counts in the month it is paid back.", env=self.env)
        self.wait(f"{box}.textContent.indexOf('A refund counts') >= 0")   # without a reload
        shown = self.page(f"(function () {{ var b = {box}; return [b.getAttribute('role'),"
                          " Array.from(b.children).map(function (n) { return n.textContent; })]; })()")
        self.assertEqual(shown, ["note", ["You asked: Do refunds count in the month they happen?", "CClaude explains",
                                          "Yes. A refund counts in the month it is paid back."]])
        self.assertIn("A refund counts", self.page("threadText('us-1')"))   # and in the thread
        self.assertNotIn("A refund counts", self.page("ownText('us-2') + ownText('stories')"))

    def test_the_clarification_box_is_sepia_and_sits_under_the_text_of_its_block(self):
        self.post(f"/api/asks?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        run("clarify", "--review", self.review, "--ask", self.asks()[0]["id"], "--text", "Any.", env=self.env)
        box = self.explains("us-1")
        self.wait(f"!!{box} && {box}.textContent.indexOf('Any.') >= 0")
        for scheme in ["dark", "light"]:
            self.theme(scheme)
            shown = self.page(f"(function () {{ {self.TOKEN} var b = {box}, s = getComputedStyle(b);"
                              " var say = block('us-1').querySelector('.say').getBoundingClientRect();"
                              " return [s.backgroundColor === token('--claude-soft'), s.borderLeftColor === token('--claude'),"
                              " b.getBoundingClientRect().top >= say.bottom]; })()")
            self.assertEqual(shown, [True, True, True], scheme)

    def test_only_the_latest_clarification_shows_in_place_and_earlier_ones_are_counted_and_open_the_thread(self):
        self.size(1440)
        for text in ["Which browser?", "And phones?", "And tablets?"]:
            self.post(f"/api/asks?t={self.leader}", {"block": "us-1", "text": text})
        for ask, text in zip(self.asks(), ["Any current browser.", "Yes, phones too.", "Tablets as well."]):
            run("clarify", "--review", self.review, "--ask", ask["id"], "--text", text, env=self.env)
        box = self.explains("us-1")
        self.wait(f"!!{box} && {box}.textContent.indexOf('Tablets as well.') >= 0")
        text = self.page(f"{box}.textContent")
        self.assertIn("You asked: And tablets?", text)
        self.assertNotIn("Any current browser.", text)
        self.assertEqual(self.page(f"{box}.querySelector('button').textContent"), "2 earlier")
        self.page(f"{box}.querySelector('button').click(); true")
        self.wait(f"{self.thread('us-1')}.hasAttribute('data-active')")
        self.assertIn("Any current browser.", self.page("threadText('us-1')"))

    def test_an_invited_person_sees_the_clarification_but_has_no_ask_button(self):
        self.post(f"/api/asks?t={self.leader}", {"block": "us-1", "text": "Which browser?"})
        run("clarify", "--review", self.review, "--ask", self.asks()[0]["id"], "--text", "Any.", env=self.env)
        self.open_review(self.invite_link("Ana"))
        box = self.explains("us-1")
        self.wait(f"!!{box} && {box}.textContent.indexOf('Any.') >= 0")
        self.assertIn("Leader asked: Which browser?", self.page(f"{box}.textContent"))
        self.assertEqual(self.page("document.querySelectorAll('#doc .marker.ask').length"), 0)
        self.open_review(f"{self.base}/?t={self.leader}")
        self.wait("!!block('us-1')")
        self.assertGreater(self.page("document.querySelectorAll('#doc .marker.ask').length"), 3)

    # Show me: on a question card the leader asks for a picture, and Claude's diagram shows under the card.

    PICTURES = "own('{0}').find(function (n) {{ return n.classList.contains('pictures'); }})"
    SHOW_ME_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 120">'
           '<rect class="actor" x="10" y="40" width="100" height="40"/><text x="60" y="65">Store</text>'
           '<rect class="store" x="200" y="40" width="100" height="40"/></svg>')

    def pictures_of(self, question_id):
        return self.PICTURES.format(question_id)

    def show_me_requests(self):
        return json.loads(run("show-me", "--review", self.review, env=self.env))["requests"]

    def attach_diagram(self, *target):
        file = os.path.join(self.home, "diagram.json")
        with open(file, "w") as f:
            json.dump({"title": "Where the month ends", "caption": "Each store closes at midnight.", "svg": self.SHOW_ME_SVG}, f)
        run("show-me", "--review", self.review, *target, "--file", file, env=self.env)

    def test_show_me_offers_three_choices_to_the_leader_and_the_request_waits_under_the_card(self):
        self.size(1440)
        self.open_questions_round()
        self.page("press('q-1', 'Show me')")
        self.wait("own('q-1').some(function (n) { return n.tagName === 'BUTTON' && n.textContent.trim() === 'A diagram'; })")
        choices = self.page("own('q-1').filter(function (n) { return n.closest('.show-choices') && n.tagName === 'BUTTON'; })"
                            ".map(function (n) { return n.textContent.trim(); })")
        self.assertEqual(choices, ["A diagram", "One mockup", "Three mockup options"])
        self.page("press('q-1', 'A diagram')")
        box = self.pictures_of("q-1")
        self.wait(f"!!{box} && {box}.textContent.indexOf('Waiting for Claude') >= 0")
        self.assertIn("You asked for a diagram", self.page(f"{box}.textContent"))
        self.assertFalse(self.page(f"!!{self.pictures_of('q-2')}"))
        [request] = self.show_me_requests()
        self.assertEqual((request["question"], request["choice"]), ("q-1", "diagram"))
        event = json.loads(self.wait_command("--after", "0").stdout)
        self.assertEqual((event["type"], event["question"], event["choice"]), ("show_me", "q-1", "diagram"))

    def test_claudes_diagram_shows_on_its_card_before_the_options_marked_new_without_a_reload(self):
        self.size(1440)
        self.open_questions_round()
        self.post(f"/api/show-me?t={self.leader}", {"question": "q-1", "choice": "diagram"})
        box = self.pictures_of("q-1")
        self.wait(f"!!{box} && {box}.textContent.indexOf('Waiting for Claude') >= 0")
        self.attach_diagram("--request", self.show_me_requests()[0]["id"])
        self.wait(f"!!{box}.querySelector('.drawing svg')")   # without a reload
        shown = self.page(f"(function () {{ var b = {box}, options = block('q-1').querySelector(':scope > .body > .options');"
                          " var svg = b.querySelector('.drawing svg');"
                          " return [b.querySelector('.mark').textContent, svg.namespaceURI, svg.querySelectorAll('rect').length,"
                          " svg.getAttribute('aria-label'), b.getBoundingClientRect().bottom <= options.getBoundingClientRect().top + 0.5,"
                          " b.textContent.indexOf('Waiting for Claude') >= 0, b.textContent]; })()")
        self.assertEqual(shown[:6], ["New", "http://www.w3.org/2000/svg", 2, "Where the month ends", True, False])
        for want in ["Where the month ends", "Each store closes at midnight.", "Store"]:
            self.assertIn(want, shown[6])
        self.assertFalse(self.page(f"!!{self.pictures_of('q-2')}"))
        for scheme in ["dark", "light"]:   # Claude's picture is sepia, so it never reads as the document
            self.theme(scheme)
            self.assertTrue(self.page(f"(function () {{ {self.TOKEN} var s = getComputedStyle({box}.querySelector('.picture'));"
                                      " return s.borderLeftColor === token('--claude'); })()"), scheme)

    def test_a_diagram_added_unasked_shows_under_its_card_and_is_not_new_in_a_later_round(self):
        self.open_questions_round()
        self.attach_diagram("--question", "q-3")
        box = self.pictures_of("q-3")
        self.wait(f"!!{box} && !!{box}.querySelector('.drawing svg')")
        self.assertEqual(self.page(f"{box}.querySelector('.mark').textContent"), "New")
        self.open_questions_round()   # round 2 keeps the card, and the diagram from round 1
        self.wait(f"!!{box} && !!{box}.querySelector('.drawing svg')")
        self.assertIsNone(self.page(f"{box}.querySelector('.mark')"))

    def test_a_diagram_added_after_the_submit_is_new_in_the_next_round(self):
        self.open_questions_round()
        self.post(f"/api/submit?t={self.leader}", {"round": 2})   # setUp published round 1
        self.attach_diagram("--question", "q-2")
        self.open_questions_round()   # round 3
        box = self.pictures_of("q-2")
        self.wait(f"!!{box} && !!{box}.querySelector('.drawing svg')")
        self.assertEqual(self.page(f"{box}.querySelector('.mark').textContent"), "New")

    def test_an_invited_person_sees_the_diagram_but_has_no_show_me_button(self):
        self.open_questions_round()
        self.attach_diagram("--question", "q-1")
        self.open_review(self.invite_link("Ana"))
        box = self.pictures_of("q-1")
        self.wait(f"!!{box} && !!{box}.querySelector('.drawing svg')")
        self.assertEqual(self.page("document.querySelectorAll('#doc .show-me').length"), 0)
        self.open_review(f"{self.base}/?t={self.leader}")
        self.wait("!!block('q-1')")
        self.assertEqual(self.page("document.querySelectorAll('#doc .show-me').length"), 3)


    # Mockups: the screenshot shows under the card as a plain image; Open live runs the mockup in a locked frame.

    @staticmethod
    def png(width=48, height=30):
        """A real PNG image, grey, as Claude's screenshot."""
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        rows = b"".join(b"\x00" + b"\x80" * width for _ in range(height))
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))

    def publish_mockups(self, target, *mockups):
        """Claude publishes mockups with the show-me command: (title, html, screenshot?) for each."""
        folder = tempfile.mkdtemp(dir=self.home)
        entries = []
        for n, (title, html, screenshot) in enumerate(mockups):
            with open(os.path.join(folder, f"m{n}.html"), "w", encoding="utf-8") as f:
                f.write(html)
            entry = {"title": title, "caption": f"{title}, as a phone shows it.", "html": f"m{n}.html"}
            if screenshot:
                with open(os.path.join(folder, f"m{n}.png"), "wb") as f:
                    f.write(self.png())
                entry["screenshot"] = f"m{n}.png"
            entries.append(entry)
        file = os.path.join(folder, "mockups.json")
        with open(file, "w", encoding="utf-8") as f:
            json.dump({"mockups": entries}, f)
        run("show-me", "--review", self.review, *target, "--file", file, env=self.env)

    def show_me_request(self, question_id, choice):
        self.post(f"/api/show-me?t={self.leader}", {"question": question_id, "choice": choice})
        return self.show_me_requests()[-1]["id"]

    SHOTS = "Array.from(block('{0}').querySelectorAll('.mockup'))"

    def test_three_mockup_screenshots_show_under_the_card_side_by_side_and_stack_on_a_phone(self):
        self.size(1440)
        self.open_questions_round()
        request = self.show_me_request("q-1", "options")
        self.publish_mockups(["--request", request], *[(f"Option {x}", f"<p>Option {x}</p>", True) for x in "ABC"])
        shots = self.SHOTS.format("q-1")
        self.wait(f"{shots}.length === 3 && {shots}.every(function (m) {{ var i = m.querySelector('img');"
                  " return i && i.complete && i.naturalWidth === 48; })")
        seen = self.page(f"{shots}.map(function (m) {{ var i = m.querySelector('img'), r = m.getBoundingClientRect();"
                         " return [m.querySelector('.mockup-title').textContent, i.getAttribute('alt'),"
                         " /^\\/r\\/csv-export\\/mockups\\/[0-9a-f]{32}\\.png$/.test(i.getAttribute('src')), r.top, r.left,"
                         " m.textContent.indexOf('Open live') >= 0]; })")
        self.assertEqual([s[0] for s in seen], ["Option A", "Option B", "Option C"])
        self.assertEqual([s[1] for s in seen], ["Screenshot of Option A", "Screenshot of Option B", "Screenshot of Option C"])
        self.assertEqual([s[2] for s in seen], [True, True, True])
        self.assertEqual([s[5] for s in seen], [True, True, True])
        self.assertEqual(len({round(s[3]) for s in seen}), 1)   # one row on a wide screen
        self.assertTrue(seen[0][4] < seen[1][4] < seen[2][4])
        box = self.pictures_of("q-1")
        self.assertIn("Claude shows three mockup options", self.page(f"{box}.textContent"))
        self.assertEqual(self.page(f"{box}.querySelector('.mark').textContent"), "New")
        self.assertEqual(self.page("document.querySelectorAll('iframe').length"), 0)   # nothing runs until Open live
        self.size(390, 844)
        tops = self.page(f"{shots}.map(function (m) {{ return m.getBoundingClientRect().top; }})")
        self.assertTrue(tops[0] < tops[1] < tops[2], tops)   # stacked on a phone
        self.assertFalse(self.page("document.documentElement.scrollWidth > window.innerWidth"))

    def test_open_live_runs_the_mockup_in_a_sandboxed_frame_that_cannot_read_the_parent_page(self):
        self.size(1440)
        self.open_questions_round()
        # A hostile mockup: it knows the leader's link and tries every way out of its frame.
        probe = ("<!doctype html><title>Probe</title><p>Probe</p><script>"
                 "var r = {};"
                 "function t(name, f) { try { r[name] = 'read: ' + String(f()).slice(0, 60); } catch (e) { r[name] = 'blocked'; } }"
                 "t('parent_document', function () { return parent.document.title; });"
                 "t('parent_url', function () { return parent.location.href; });"
                 "t('top_url', function () { return top.location.href; });"
                 "t('cookie', function () { return document.cookie; });"
                 "t('storage', function () { return localStorage.length; });"
                 "r.referrer = document.referrer; r.origin = self.origin;"
                 f"fetch('/r/csv-export/api/state?t={self.leader}').then(function (x) {{ return x.text(); }})"
                 ".then(function (x) { r.fetch = 'read: ' + x.slice(0, 60); }, function () { r.fetch = 'blocked'; })"
                 ".then(function () { parent.postMessage(r, '*'); });"
                 "</script>")
        self.publish_mockups(["--question", "q-2"], ("The probe", probe, False))
        shots = self.SHOTS.format("q-2")
        self.wait(f"{shots}.length === 1")
        self.page("window.probe = null; window.addEventListener('message', function (e) {"
                  " window.probe = { origin: e.origin, data: e.data }; }); true")
        self.page(f"{shots}[0].querySelector('button').click(); true")
        frame = self.wait("document.querySelector('dialog[open] iframe') && {"
                          " sandbox: document.querySelector('dialog[open] iframe').getAttribute('sandbox'),"
                          " src: document.querySelector('dialog[open] iframe').getAttribute('src'),"
                          " title: document.querySelector('dialog[open] iframe').getAttribute('title') }")
        self.assertEqual(frame["sandbox"], "allow-scripts")
        self.assertRegex(frame["src"], r"^/r/csv-export/mockups/[0-9a-f]{32}$")   # its own route in its review, with no link
        self.assertEqual(frame["title"], "The probe")
        probe_seen = self.wait("window.probe")
        self.assertEqual(probe_seen["origin"], "null")   # an opaque origin, not the page's
        self.assertEqual(probe_seen["data"], {"parent_document": "blocked", "parent_url": "blocked", "top_url": "blocked",
                                              "cookie": "blocked", "storage": "blocked", "referrer": "", "origin": "null",
                                              "fetch": "blocked"})
        self.page("document.querySelector('dialog[open] .close-live').click(); true")
        self.wait("!document.querySelector('dialog[open]') && document.querySelectorAll('iframe').length === 0")

    def test_a_mockup_without_a_screenshot_shows_open_live_only(self):
        self.open_questions_round()
        self.publish_mockups(["--question", "q-3"], ("Rail on the left", "<p>Rail</p>", False))
        shots = self.SHOTS.format("q-3")
        self.wait(f"{shots}.length === 1")
        seen = self.page(f"[{shots}[0].querySelectorAll('img').length, {shots}[0].querySelector('button').textContent,"
                         f" {shots}[0].querySelector('.mockup-title').textContent]")
        self.assertEqual(seen, [0, "Open live", "Rail on the left"])
        self.assertIn("Claude added a mockup", self.page(f"{self.pictures_of('q-3')}.textContent"))

    def test_the_leader_dismisses_a_waiting_request_and_an_invited_person_cannot(self):
        self.open_questions_round()
        self.show_me_request("q-1", "mockup")
        box = self.pictures_of("q-1")
        self.wait(f"!!{box} && {box}.textContent.indexOf('Waiting for Claude') >= 0")
        self.open_review(self.invite_link("Ana"))
        self.wait(f"!!{box} && {box}.textContent.indexOf('Waiting for Claude') >= 0")
        self.assertEqual(self.page(f"{box}.querySelectorAll('button').length"), 0)
        self.open_review(f"{self.base}/?t={self.leader}")
        self.wait(f"!!{box} && !!{box}.querySelector('button')")
        self.assertEqual(self.page(f"{box}.querySelector('button').textContent"), "Dismiss")
        self.page(f"{box}.querySelector('button').click(); true")
        self.wait(f"!{box}")
        self.assertEqual(self.show_me_requests(), [])

    # The picture box comes before a card's options; Open live is a button; a screenshot opens full size.

    def test_the_picture_box_shows_above_the_options_on_every_question_card(self):
        self.size(1440)
        self.open_questions_round()
        self.attach_diagram("--question", "q-1")
        self.show_me_request("q-2", "mockup")
        self.publish_mockups(["--question", "q-3"], ("Rail on the left", "<p>Rail</p>", True))
        for question in ["q-1", "q-2", "q-3"]:
            box = self.pictures_of(question)
            self.wait(f"!!{box}")
            seen = self.page(f"(function () {{ var b = {box}, body = block('{question}').querySelector(':scope > .body');"
                             " var o = body.querySelector('.options');"
                             " return [body.contains(b), !!(b.compareDocumentPosition(o) & Node.DOCUMENT_POSITION_FOLLOWING),"
                             " b.getBoundingClientRect().bottom <= o.getBoundingClientRect().top + 0.5]; })()")
            self.assertEqual(seen, [True, True, True], question)

    def test_open_live_is_a_button_in_the_page_button_style_with_an_accessible_name(self):
        self.size(1440)
        self.open_questions_round()
        self.publish_mockups(["--question", "q-3"], ("Rail on the left", "<p>Rail</p>", True))
        shots = self.SHOTS.format("q-3")
        self.wait(f"{shots}.length === 1")
        for scheme in ["dark", "light"]:
            self.theme(scheme)
            # The page's button: the same background and border as a plain button on this page.
            seen = self.page(f"(function () {{ var b = Array.from({shots}[0].querySelectorAll('button')).find(function (n) {{"
                             " return n.textContent === 'Open live'; }), plain = document.createElement('button');"
                             " document.body.appendChild(plain); var s = getComputedStyle(b), p = getComputedStyle(plain);"
                             " var same = [s.backgroundColor === p.backgroundColor, s.borderTopColor === p.borderTopColor,"
                             " s.borderTopWidth === p.borderTopWidth, s.borderTopStyle]; plain.remove();"
                             " return [b.type, b.getAttribute('aria-label')].concat(same); })()")
            self.assertEqual(seen, ["button", "Open live: Rail on the left", True, True, True, "solid"], scheme)

    def test_a_screenshot_click_opens_it_full_size_in_a_dialog_that_esc_and_a_click_outside_close(self):
        self.size(1440)
        self.open_questions_round()
        folder = tempfile.mkdtemp(dir=self.home)
        with open(os.path.join(folder, "m.html"), "w", encoding="utf-8") as f:
            f.write("<p>Wide</p>")
        with open(os.path.join(folder, "m.png"), "wb") as f:
            f.write(self.png(1200, 700))
        with open(os.path.join(folder, "mockups.json"), "w", encoding="utf-8") as f:
            json.dump({"mockups": [{"title": "A wide page", "html": "m.html", "screenshot": "m.png"}]}, f)
        run("show-me", "--review", self.review, "--question", "q-1", "--file", os.path.join(folder, "mockups.json"), env=self.env)
        shots = self.SHOTS.format("q-1")
        self.wait(f"{shots}.length === 1 && {shots}[0].querySelector('img').complete")
        opener = f"{shots}[0].querySelector('img').closest('button')"
        self.assertEqual(self.page(f"{opener}.getAttribute('aria-label')"), "Show the screenshot of A wide page full size")
        self.assertLess(self.page(f"{shots}[0].querySelector('img').getBoundingClientRect().width"), 1200)
        view = "document.querySelector('dialog[open] img')"
        for close in ["Escape", "outside"]:
            self.page(f"{opener}.click(); true")
            self.wait(f"!!{view} && {view}.complete")
            seen = self.page(f"(function () {{ var i = {view}, r = i.getBoundingClientRect();"
                             f" return [i.getAttribute('src') === {shots}[0].querySelector('img').getAttribute('src'),"
                             " i.getAttribute('alt'), i.clientWidth, i.clientHeight,"
                             " document.activeElement.closest('dialog') === i.closest('dialog')]; })()")
            self.assertEqual(seen, [True, "Screenshot of A wide page", 1200, 700, True], close)
            # A click on the screenshot itself keeps the view open.
            # A real click hits the layout the browser last drew; wait until the open dialog is drawn.
            middle = self.page(f"new Promise(function (done) {{ requestAnimationFrame(function () {{"
                               f" requestAnimationFrame(function () {{ var r = {view}.getBoundingClientRect();"
                               " done([r.left + r.width / 2, r.top + r.height / 2]); }); }); })")
            self.browser.click_at(*middle)
            self.assertTrue(self.page(f"!!{view}"))
            if close == "Escape":
                self.browser.key("Escape")
            else:
                self.browser.click_at(4, 4)   # on the shade around the dialog
            self.wait("!document.querySelector('dialog[open]')")



if __name__ == "__main__":
    unittest.main()
