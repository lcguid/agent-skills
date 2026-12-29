"""review-room: the Home in a headless browser (seam 2, issue #90).

The Home is the project's page at /. It lists every review of the project, and its links open each review
on the same server. Locally a missing browser is a skip; in CI it is a failure (see browser.py).
"""
import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_page import BROWSER, CLI, FAKE_GH, ROUND, run


def read_line(stream, timeout=10):
    ready, _, _ = select.select([stream], [], [], timeout)
    return stream.readline().decode() if ready else ""


@unittest.skipIf(BROWSER is None, "no browser found")
class HomePage(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="review-room-test-")
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.env = dict(os.environ, REVIEW_ROOM_HOME=self.home, PATH=FAKE_GH + os.pathsep + os.environ["PATH"])
        self.csv = json.loads(run("new", "--topic", "CSV export", "--project", "demo", env=self.env))
        self.pdf = json.loads(run("new", "--topic", "PDF export", "--project", "demo", env=self.env))
        round_file = os.path.join(self.home, "round.json")
        with open(round_file, "w") as f:
            json.dump(ROUND, f)
        server = subprocess.Popen([sys.executable, "-I", CLI, "serve", "--project", "demo", "--port", "0"],
                                  env=self.env, stdout=subprocess.PIPE, bufsize=0)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait, timeout=10)
        self.addCleanup(server.terminate)
        self.lines = dict(read_line(server.stdout).split() for _ in range(3))
        run("publish", "--review", self.pdf["review"], "--file", round_file, env=self.env)
        self.browser = BROWSER.start()
        self.addCleanup(self.browser.close)

    def test_the_home_lists_each_review_and_its_link_opens_that_review(self):
        self.browser.open(self.lines["home"])
        shown = self.browser.wait_for("document.querySelectorAll('#reviews li').length === 2 && "
                                      "Array.from(document.querySelectorAll('#reviews li')).map(function (li) {"
                                      " return li.textContent; }).join(' | ')")
        self.assertIn("CSV export", shown)
        self.assertIn("No round yet", shown)
        self.assertIn("PDF export", shown)
        self.assertIn("Round 1", shown)
        self.assertEqual(self.browser.js("document.title"), "Home · demo")
        href = self.browser.js("document.querySelector('[data-review=\"pdf-export\"] a').getAttribute('href')")
        self.assertTrue(href.startswith("/r/pdf-export/?t="), href)
        self.browser.open(self.lines["ready"] + href)   # what a click on the link opens
        self.browser.wait_for("document.querySelector('[data-block=\"us-1\"]') !== null")


if __name__ == "__main__":
    unittest.main()
