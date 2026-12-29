"""review-room: which browser the page tests use (tests/review_room/browser.py, issue #37).

The page tests use Chromium when it can load a page from 127.0.0.1. Otherwise they
use headless Firefox through geckodriver. CI uses Chromium only. These are small
tests: no browser starts; the lookup and the page check are stand-ins.
"""
import unittest

import browser

CHROMIUM, FIREFOX, GECKODRIVER = "/bin/chromium", "/bin/firefox", "/bin/geckodriver"


def lookup(*found, geckodriver_env=None):
    paths = {"chromium": CHROMIUM, "firefox": FIREFOX, "geckodriver": GECKODRIVER}
    env = {"GECKODRIVER": geckodriver_env} if geckodriver_env else {}
    return dict(which=lambda name: paths[name] if name in found else None, env=env)


class BrowserChoice(unittest.TestCase):
    def choose(self, *found, chromium_loads=True, ci=False, geckodriver_env=None):
        self.checked = []

        def loads(choice):
            self.checked.append(choice.name)
            return chromium_loads
        return browser.choose(loads=loads, ci=ci, **lookup(*found, geckodriver_env=geckodriver_env))

    def test_chromium_that_loads_a_local_page_is_chosen(self):
        choice = self.choose("chromium", "firefox", "geckodriver")
        self.assertEqual((choice.name, choice.path), ("chromium", CHROMIUM))
        self.assertEqual(self.checked, ["chromium"])

    def test_firefox_is_chosen_when_chromium_cannot_load_a_local_page(self):
        choice = self.choose("chromium", "firefox", "geckodriver", chromium_loads=False)
        self.assertEqual((choice.name, choice.path, choice.driver), ("firefox", FIREFOX, GECKODRIVER))

    def test_firefox_is_chosen_when_no_chromium_is_found(self):
        choice = self.choose("firefox", "geckodriver")
        self.assertEqual(choice.name, "firefox")
        self.assertEqual(self.checked, [])

    def test_the_geckodriver_variable_names_geckodriver_when_it_is_not_on_the_path(self):
        choice = self.choose("firefox", geckodriver_env="/opt/geckodriver")
        self.assertEqual((choice.name, choice.driver), ("firefox", "/opt/geckodriver"))

    def test_firefox_without_geckodriver_is_not_chosen(self):
        self.assertIsNone(self.choose("firefox"))

    def test_chromium_stays_chosen_when_it_cannot_load_a_page_and_no_firefox_is_ready(self):
        # The page tests then fail and say what is wrong; a broken browser is never a skip.
        choice = self.choose("chromium", "firefox", chromium_loads=False)
        self.assertEqual(choice.name, "chromium")

    def test_no_browser_found_locally_means_no_choice(self):
        self.assertIsNone(self.choose())

    def test_ci_uses_chromium_and_never_falls_back_to_firefox(self):
        choice = self.choose("chromium", "firefox", "geckodriver", chromium_loads=False, ci=True)
        self.assertEqual(choice.name, "chromium")

    def test_ci_without_chromium_is_an_error(self):
        with self.assertRaisesRegex(RuntimeError, "no Chromium found in CI"):
            self.choose("firefox", "geckodriver", ci=True)

    def test_the_choice_says_which_browser_it_is(self):
        self.assertEqual(str(self.choose("chromium")), f"chromium ({CHROMIUM})")
        self.assertEqual(str(self.choose("firefox", "geckodriver")),
                         f"firefox ({FIREFOX}, through {GECKODRIVER})")


if __name__ == "__main__":
    unittest.main()
