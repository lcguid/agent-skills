---
status: accepted
date: 2026-12-27
---

# The review room: a mockup runs only in a locked frame

A mockup is HTML that Claude writes, and its scripts run in the leader's browser. The review page holds the leader's secret link in its address, and that link can do everything the leader can do: pick, submit, invite, read every comment. So a mockup must never run with access to the page, its data or the link. This is a security boundary, and a later change must not weaken it.

The boundary has two layers. Each one holds alone if the other fails:

1. **The server.** It stores each mockup under a random name of 32 hex digits and serves it only on `/mockups/<name>` (and `<name>.png` for the screenshot). That route takes no link and no query, sets no cookie, and sends only the stored file. It sends the HTML with the response policy `Content-Security-Policy: sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; media-src data: blob:; connect-src 'none'; frame-src 'none'; worker-src 'none'; form-action 'none'; base-uri 'none'`, and `Referrer-Policy: no-referrer`. Scripts run, but in an opaque origin, with no network, no forms, no popups, no modals and no top navigation. The server accepts a screenshot only when it is a PNG (signature, IHDR first, IEND last) of at most 2000000 bytes, and an HTML file of at most 500000 bytes. Only Claude publishes a mockup.
2. **The page.** It shows the screenshot as a plain `<img>`, which runs nothing. "Open live" opens the mockup only in an `<iframe sandbox="allow-scripts">`, without `allow-same-origin`, and removes the frame when the leader closes it. The page sends no referrer, so the frame cannot learn the link from `document.referrer`. The page's own policy, `default-src 'self'`, also covers the frame: if a mockup tries to navigate its frame to another site, the browser blocks it.

A page test loads a hostile mockup that knows the leader's link. It tries `parent.document`, `parent.location`, `top.location`, `document.cookie`, `localStorage` and `fetch('/api/state?t=<link>')`. Every one must fail, and the frame's origin must be `null`. Server tests check the headers, the route and the size limits.

## Considered Options

- **Sanitize the mockup HTML, as the SVG allowlist does for diagrams.** Rejected: a mockup needs scripts to show a flow, and an allowlist for HTML with scripts is not safe. The SVG allowlist stays for diagrams, which need no scripts.
- **Serve mockups from a second port, as a separate origin.** Rejected for now: a second listener to start, find and stop, for the same isolation that the sandbox gives. The opaque origin already separates the mockup from the page.
- **Add `allow-same-origin` so that mockups can use `localStorage`.** Rejected: with `allow-scripts`, it lets the mockup remove its own sandbox and read the page.
- **Render the screenshot on the server with a headless browser.** Rejected: the review server stays Python standard library only. Claude makes screenshots with its own browser tool; without one, the page shows "Open live" only.

## Consequences

- Never add `allow-same-origin`, `allow-forms`, `allow-popups`, `allow-top-navigation` or `allow-modals`, in the page or in the policy, without a new decision.
- Never serve review data, a link or a cookie on the mockup route, and never make it accept a link.
- A mockup cannot load a CDN, a font file or an API. Claude writes it self-contained. This is the price of the boundary.
- The random name is not a secret link: everyone on the page reads the names. It only keeps the route from serving any file that the server did not store.
