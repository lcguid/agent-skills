"""The browsers for the page tests (seam 2). Standard library only.

The page tests choose their browser (issue #37):
- Chromium, when it is found and can load a page from 127.0.0.1.
- Otherwise headless Firefox through geckodriver (WebDriver), when both are found.
  geckodriver comes from the PATH, or from the GECKODRIVER environment variable.
- In CI only Chromium is used, so CI fails when Chromium cannot load the page.

Chromium is driven by the DevTools protocol over --remote-debugging-pipe: Chromium
reads commands on file descriptor 3 and writes answers on 4, one JSON message per
NUL-terminated chunk. Firefox is driven by WebDriver over HTTP to geckodriver.
So no WebSocket client and no extra package is needed.

As a command:  browser.py dom URL --until EXPRESSION
prints the page's HTML after EXPRESSION is true (or after 10 s), in the chosen browser.
"""
import argparse
import fcntl
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

CHROMIUMS = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable")
FIREFOXES = ("firefox",)
# The keys key() can press: the WebDriver key value and the Windows key code DevTools needs.
KEYS = {"Escape": ("\ue00c", 27)}


class Choice:
    """The browser the page tests use: its name, its path, and for Firefox the geckodriver path."""

    def __init__(self, name, path, driver=None):
        self.name, self.path, self.driver = name, path, driver

    def start(self):
        return Chromium(self.path) if self.name == "chromium" else Firefox(self.path, self.driver)

    def __str__(self):
        return f"{self.name} ({self.path}, through {self.driver})" if self.driver else f"{self.name} ({self.path})"


def choose(which=shutil.which, env=os.environ, ci=None, loads=None):
    """Return the Choice for this machine, or None when no browser is found (a skip, locally only)."""
    ci = bool(env.get("CI")) if ci is None else ci
    loads = loads or loads_local_page
    chromium = next((Choice("chromium", path) for path in map(which, CHROMIUMS) if path), None)
    if chromium and (ci or loads(chromium)):
        return chromium
    if ci:
        raise RuntimeError("no Chromium found in CI")
    firefox = next((path for path in map(which, FIREFOXES) if path), None)
    geckodriver = env.get("GECKODRIVER") or which("geckodriver")
    if firefox and geckodriver:
        return Choice("firefox", firefox, geckodriver)
    # A Chromium that cannot load a page is still chosen: the page tests then fail and say so.
    return chromium


class _TinyPage(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"<!doctype html><title>loaded</title>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def loads_local_page(choice, timeout=10):
    """True when the browser loads a tiny page served from 127.0.0.1."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _TinyPage)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        running = choice.start()
        try:
            running.open(f"http://127.0.0.1:{server.server_address[1]}/")
            # An error page also completes; its title is not "loaded".
            title = running.wait_for("document.readyState === 'complete' && location.href !== 'about:blank'"
                                     " && (document.title || '-')", timeout=timeout)
            return title == "loaded"
        except (AssertionError, RuntimeError, OSError):
            return False
        finally:
            running.close()
    finally:
        server.shutdown()
        server.server_close()


class Chromium:
    def __init__(self, executable):
        self.profile = tempfile.mkdtemp(prefix="review-room-browser-")
        to_browser_r, self._to_browser = os.pipe()
        self._from_browser, from_browser_w = os.pipe()

        def wire_pipes():   # in the child: the protocol needs exactly fds 3 and 4
            a = fcntl.fcntl(to_browser_r, fcntl.F_DUPFD, 10)
            b = fcntl.fcntl(from_browser_w, fcntl.F_DUPFD, 10)
            os.dup2(a, 3)
            os.dup2(b, 4)

        self.process = subprocess.Popen(
            # Without --disable-background-networking, headless Chrome 159 on Arch sends no scroll
            # events and does not move on a smooth scroll, so the scroll tests time out.
            [executable, "--headless=new", "--no-sandbox", "--disable-gpu", "--no-first-run",
             "--disable-background-networking",
             "--remote-debugging-pipe", f"--user-data-dir={self.profile}", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=False, preexec_fn=wire_pipes)
        os.close(to_browser_r)
        os.close(from_browser_w)
        self._buffer = b""
        self._next_id = 0
        self.session = None

    def close(self):
        self.process.terminate()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=10)
        os.close(self._to_browser)
        os.close(self._from_browser)
        shutil.rmtree(self.profile, ignore_errors=True)

    def _message(self):
        while b"\0" not in self._buffer:
            chunk = os.read(self._from_browser, 65536)
            if not chunk:
                raise RuntimeError("the browser closed the DevTools pipe")
            self._buffer += chunk
        raw, self._buffer = self._buffer.split(b"\0", 1)
        return json.loads(raw)

    def send(self, method, params=None, session=True):
        self._next_id += 1
        message = {"id": self._next_id, "method": method, "params": params or {}}
        if session and self.session:
            message["sessionId"] = self.session
        os.write(self._to_browser, json.dumps(message).encode() + b"\0")
        while True:
            answer = self._message()
            if answer.get("id") == self._next_id:
                if "error" in answer:
                    raise RuntimeError(f"{method}: {answer['error']}")
                return answer["result"]

    def open(self, url):
        target = self.send("Target.createTarget", {"url": url}, session=False)["targetId"]
        self.session = self.send("Target.attachToTarget", {"targetId": target, "flatten": True},
                                 session=False)["sessionId"]

    def js(self, expression):
        """Run JavaScript in the page and return its value (a promise is awaited)."""
        result = self.send("Runtime.evaluate", {"expression": expression, "awaitPromise": True,
                                                "returnByValue": True})
        if "exceptionDetails" in result:
            raise RuntimeError(f"page script failed: {result['exceptionDetails']}")
        return result["result"].get("value")

    def key(self, name):
        """Press and release one key as a reader does, so the browser itself acts on it
        (Escape closes a modal dialog). Only the keys in KEYS."""
        code = KEYS[name][1]
        for kind in ("rawKeyDown", "keyUp"):
            self.send("Input.dispatchKeyEvent", {"type": kind, "key": name, "code": name,
                                                 "windowsVirtualKeyCode": code})

    def click_at(self, x, y):
        """A real mouse click at a point of the viewport, in CSS pixels."""
        self.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        for kind in ("mousePressed", "mouseReleased"):
            self.send("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1})

    def wait_for(self, expression, timeout=10):
        """Wait until the expression is truthy in the page; return its value, or fail."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                value = self.js(expression)
            except RuntimeError:
                value = None
            if value:
                return value
            time.sleep(0.1)
        raise AssertionError(f"the page never made this true: {expression}")


class Firefox:
    """Headless Firefox through geckodriver (WebDriver), with the same methods as Chromium.

    The page tests send two DevTools commands through send(); this driver does the same
    with WebDriver: the colour scheme (a Firefox preference, set in the browser's own
    context, so the page keeps its state) and the window size.
    """

    def __init__(self, executable, geckodriver):
        self.profile = tempfile.mkdtemp(prefix="review-room-firefox-")
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        # System access lets _scheme change a preference while the page stays open.
        self.process = subprocess.Popen([geckodriver, "--host", "127.0.0.1", "--port", str(port)],
                                        env=dict(os.environ, MOZ_REMOTE_ALLOW_SYSTEM_ACCESS="1"),
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.base = f"http://127.0.0.1:{port}"
        self.session, self.dark = None, False
        try:
            self._wait_for_geckodriver()
            options = {"binary": executable, "args": ["-headless", "-profile", self.profile],
                       "prefs": {"layout.css.prefers-color-scheme.content-override": 1}}   # light, as Chromium
            created = self._call("POST", "/session",
                                 {"capabilities": {"alwaysMatch": {"moz:firefoxOptions": options}}})
            self.session = "/session/" + created["sessionId"]
            self._viewport(800, 600)   # the size headless Chromium starts with
        except (OSError, RuntimeError):
            self.close()
            raise

    def _wait_for_geckodriver(self):
        end = time.monotonic() + 15
        while True:
            try:
                return self._call("GET", "/status")
            except OSError:
                if time.monotonic() > end:
                    raise RuntimeError("geckodriver did not start") from None
                time.sleep(0.1)

    def _call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data=data, method=method,
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=60) as answer:
                return json.loads(answer.read())["value"]
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"{method} {path}: {error.read().decode()[:500]}") from None

    def _viewport(self, width, height):
        """Size the window so that the page itself (not the window frame) is width x height."""
        self._call("POST", self.session + "/window/rect", {"width": width, "height": height})
        inner = self.js("[window.innerWidth, window.innerHeight]")
        self._call("POST", self.session + "/window/rect",
                   {"width": 2 * width - inner[0], "height": 2 * height - inner[1]})

    def _scheme(self, scheme):
        dark = scheme == "dark"
        self._call("POST", self.session + "/moz/context", {"context": "chrome"})
        try:
            self._call("POST", self.session + "/execute/sync", {"script": (
                "Services.prefs.setIntPref('layout.css.prefers-color-scheme.content-override', arguments[0]);"),
                "args": [0 if dark else 1]})
        finally:
            self._call("POST", self.session + "/moz/context", {"context": "content"})
        # The page hears of the change a moment later; Chromium's command returns after it.
        self.wait_for(f"matchMedia('(prefers-color-scheme: dark)').matches === {str(dark).lower()}")
        self.dark = dark

    def close(self):
        try:
            if self.session:
                self._call("DELETE", self.session)
        except (OSError, RuntimeError):
            pass
        finally:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=10)
            shutil.rmtree(self.profile, ignore_errors=True)

    def open(self, url):
        """Load the url in the light scheme: Chromium opens each url in a new tab, and a new tab
        has no colour-scheme override. The window keeps its size, which some tests need."""
        if self.dark:
            self._scheme("light")
        self._call("POST", self.session + "/url", {"url": url})

    def send(self, method, params=None, session=True):
        params = params or {}
        if method == "Emulation.setEmulatedMedia":
            wanted = {f["name"]: f["value"] for f in params.get("features", [])}
            self._scheme(wanted.get("prefers-color-scheme"))
            return {}
        if method == "Emulation.setDeviceMetricsOverride":
            self._viewport(params["width"], params["height"])
            return {}
        raise RuntimeError(f"{method}: the Firefox driver does not do this DevTools command")

    def js(self, expression):
        """Run JavaScript in the page and return its value (a promise is awaited)."""
        script = ("var done = arguments[arguments.length - 1];"
                  "try { Promise.resolve((0, eval)(arguments[0])).then("
                  "function (v) { done({ok: v === undefined ? null : v}); },"
                  "function (e) { done({err: String(e)}); }); } catch (e) { done({err: String(e)}); }")
        out = self._call("POST", self.session + "/execute/async", {"script": script, "args": [expression]})
        if "err" in out:
            raise RuntimeError(f"page script failed: {out['err']}")
        return out["ok"]

    def key(self, name):
        """Press and release one key, with WebDriver actions (see Chromium.key)."""
        value = KEYS[name][0]
        self._actions({"type": "key", "id": "keyboard",
                       "actions": [{"type": "keyDown", "value": value}, {"type": "keyUp", "value": value}]})

    def click_at(self, x, y):
        """A real mouse click at a point of the viewport, in CSS pixels."""
        self._actions({"type": "pointer", "id": "mouse", "parameters": {"pointerType": "mouse"},
                       "actions": [{"type": "pointerMove", "x": round(x), "y": round(y), "origin": "viewport"},
                                   {"type": "pointerDown", "button": 0}, {"type": "pointerUp", "button": 0}]})

    def _actions(self, source):
        try:
            self._call("POST", self.session + "/actions", {"actions": [source]})
        finally:
            self._call("DELETE", self.session + "/actions")

    wait_for = Chromium.wait_for


def main(argv):
    parser = argparse.ArgumentParser(description="Print a page's HTML from the browser the page tests use.")
    parser.add_argument("command", choices=["dom"])
    parser.add_argument("url")
    parser.add_argument("--until", default="true", help="JavaScript that is true when the page is drawn")
    args = parser.parse_args(argv)
    choice = choose()
    if choice is None:
        print("no browser found", file=sys.stderr)
        return 3
    print(f"browser: {choice}", file=sys.stderr)
    running = choice.start()
    try:
        running.open(args.url)
        try:
            running.wait_for(args.until)
        except AssertionError as error:
            print(error, file=sys.stderr)
        print(running.js("document.documentElement.outerHTML"))
    finally:
        running.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
