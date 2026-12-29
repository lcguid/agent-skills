---
status: accepted
date: 2026-12-28
---

# The review room: one server and one Home link per project

Until #90, each review ran its own server on its own port. Two pieces of work at once meant two servers, two SSH tunnels and two links, and the leader's to-dos were split between them. Now one server process serves every review of a project on one port. The Home is at `/`. Each review is under `/r/<review folder>/`, for example `/r/csv-export/`. The project is the folder under `REVIEW_ROOM_HOME` that `new` already made; a review is each subfolder of it that holds a `state.json`.

This changes who can open what, so it is a security boundary. Each layer below holds on its own:

1. **Each review keeps its own links and data.** A review checks a token only against the people in its own `state.json`, with `secrets.compare_digest`, as before. A link of review A gets 403 in review B. The server keeps the presence of a page per review, so a link id such as `i1` in one review never shows as present in another.
2. **The Home has its own secret.** The server makes a project leader token on its first start, in `project.json` in the project folder, created with `O_EXCL` and mode 0600, like the review state. It is compared in constant time too. The permission table has one row for it, `read_home`, for the role `home`. Only the Home link has that role, so no review link opens the Home, and the Home link is not a link into any review. The Home gives the leader each review's own leader link.
3. **A route names only a review of this project.** The name in `/r/<name>/` must be what `slug()` makes (lowercase letters, digits, single hyphens), and that folder must hold a `state.json`. So a route never holds `/`, `.` or `%`, never reaches outside the project folder, and never reaches another project.
4. **A review link at `/` goes to its own review.** A link from before the Home, `<server>/?t=<token>`, is sent on (303) to `/r/<its review>/?t=<token>`. An invited link goes only to its own review; a revoked or unknown link gets 403.
5. **Mockups stay in their review.** A mockup route is `/r/<review>/mockups/<name>`, read from that review's folder only (ADR-0008 still holds for the frame).

The commands find the server: `serve` writes the project's `server.json`, and a second `serve` for any review of the project finds the running server with the Home link and starts no second one. Every other command reads that file and talks to `/r/<review folder>` there.

**Existing reviews.** A server of the older version may still serve one review at the root of its own port, for example 8792. While it answers that review's own Claude link with the review's topic, it alone writes that review: the project's server refuses the review with 409 and the server's address, the Home links to the old server, the ticket tracker skips the review, and the commands still go to the old server. When it stops, the project's server takes the review over within a few seconds, with the same data and tokens. So two processes never write one `state.json`. A server that takes the connection but does not answer within 2 seconds counts as still running: a wrong "it stopped" is the costly mistake.

The check sends the review's Claude link to the address in the review's old `server.json`. If that server stopped and another local process took its port, that process receives the link. This is the same trust the commands already gave that file; it stays on 127.0.0.1, and the file goes stale only when the old server stops without cleanup.

## Considered Options

- **Keep one server per review.** Rejected: one tunnel and one link per topic, and no place for a Home that covers every topic.
- **One server for every project on the machine.** Rejected: the Home of one project would sit next to the reviews of another, and one leak would open all of them. A project is the unit the leader works in.
- **Accept the Home link inside each review as the leader.** Rejected: a review would then trust a secret that is not in its own state, and a leaked Home link would act in every review directly. The Home gives each review's own leader link instead, so each review still checks only its own people.
- **Move the reviews into a new layout on disk.** Rejected: the existing folders already sit in one project folder. Discovery reads them where they are, and nothing moves.
- **Take a review over at once, even while its old server runs.** Rejected: two processes would load and save the same `state.json`, and one would lose the other's writes.
- **A review id in a query or a header instead of the path.** Rejected: the page's own requests and the mockup frame use plain paths; a path prefix keeps every request of a review under one place that the server checks once.

## Consequences

- A new project-level page or action gets a row in `PERMISSIONS` with the role `home`; it never reads a review's people to decide.
- The page builds every request and mockup address from its own path (`/r/<review>`), so the review data is never at the root.
- `serve` prints `ready`, `leader` and `home` lines. Two projects need two ports.
- Each review keeps its own ticket tracker thread in the one process.
