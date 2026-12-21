#!/usr/bin/env python3
"""review-room tickets: the spec issue's tickets (its sub-issues) and their state, read from GitHub with `gh`.

Python 3, standard library only. The server runs fetch() on a timer, off the request path, and keeps the
last good list. Everything `gh` prints is untrusted text: this module keeps only the fields it checks,
and builds every link itself from the checked repository and number.
"""
import json
import re
import shutil
import subprocess

GH_TIMEOUT_S = 30        # one `gh` call; the server never waits for it in a request
MAX_TICKETS = 100        # sub-issues read from one spec issue
MAX_TITLE = 300          # characters of a ticket title that the page shows
MAX_ERROR = 200          # characters of a `gh` error that the page shows
# owner/name, as GitHub allows them. An owner never starts with "-" or "@", so no value reads as an option or a file.
REPO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}")
IN_PROGRESS_LABEL = "in-progress"   # the label that ship-it puts on a claimed ticket
# The state of a ticket, and what the page calls it. The first rule that holds decides (see state_of).
STATES = {"open": "Open", "in_progress": "In progress", "pr_open": "PR open", "merged": "Merged",
          "closed": "Closed"}
QUERY = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      subIssues(first: %d) {
        nodes {
          number title state
          repository { nameWithOwner }
          labels(first: 30) { nodes { name } }
          closedByPullRequestsReferences(first: 10, includeClosedPrs: true) { nodes { state } }
        }
      }
    }
  }
}""" % MAX_TICKETS


def repo_ok(repo):
    return (isinstance(repo, str) and REPO_RE.fullmatch(repo) is not None
            and repo.split("/")[1] not in (".", ".."))


def spec_ok(spec):
    return isinstance(spec, int) and not isinstance(spec, bool) and 0 < spec < 10**9


def link_problem(payload):
    """Why Claude's link to the spec issue is not usable, or None."""
    if not repo_ok(payload.get("repo")):
        return "\"repo\" must be a GitHub repository as owner/name, for example \"lcguid/agent-skills\"."
    if not spec_ok(payload.get("spec")):
        return "\"spec\" must be the number of the spec issue, for example 9."
    return None


def issue_url(repo, number):
    return f"https://github.com/{repo}/issues/{number}"


def command(repo, spec):
    """The `gh` call as an argument list, never a shell line. The owner and name go as raw strings (-f);
    only the number goes as a typed value (-F)."""
    owner, name = repo.split("/")
    return ["api", "graphql", "-f", f"query={QUERY}", "-f", f"owner={owner}", "-f", f"name={name}",
            "-F", f"number={spec}"]


def clean(text, limit):
    """Untrusted text as one printable line, cut to the limit."""
    line = "".join(c if c.isprintable() else " " for c in str(text)).strip()
    return line[:limit]


def state_of(node):
    states = {pr.get("state") for pr in (node.get("closedByPullRequestsReferences") or {}).get("nodes") or []
              if isinstance(pr, dict)}
    labels = {label.get("name") for label in (node.get("labels") or {}).get("nodes") or []
              if isinstance(label, dict)}
    if "MERGED" in states:
        return "merged"
    if node.get("state") == "CLOSED":
        return "closed"
    if "OPEN" in states:
        return "pr_open"
    if IN_PROGRESS_LABEL in labels:
        return "in_progress"
    return "open"


def ticket(node):
    """One sub-issue as the page shows it, or None if its fields are not what GitHub sends."""
    if not isinstance(node, dict):
        return None
    number, title = node.get("number"), node.get("title")
    repo = (node.get("repository") or {}).get("nameWithOwner")
    if not spec_ok(number) or not isinstance(title, str) or not repo_ok(repo):
        return None
    state = state_of(node)
    return {"number": number, "repo": repo, "title": clean(title, MAX_TITLE), "state": state,
            "state_name": STATES[state], "url": issue_url(repo, number)}


def parse(text):
    """The tickets in `gh`'s answer, or raise ValueError with what is wrong."""
    try:
        answer = json.loads(text)
    except ValueError:
        raise ValueError("GitHub sent an answer that is not JSON.") from None
    if not isinstance(answer, dict):
        raise ValueError("GitHub sent an answer that is not a JSON object.")
    errors = answer.get("errors")
    if isinstance(errors, list) and errors:
        first = errors[0].get("message") if isinstance(errors[0], dict) else errors[0]
        raise ValueError("GitHub refused the request: " + clean(first, MAX_ERROR))
    issue = ((answer.get("data") or {}).get("repository") or {}).get("issue")
    if not isinstance(issue, dict):
        raise ValueError("GitHub does not know the spec issue.")
    nodes = (issue.get("subIssues") or {}).get("nodes")
    if not isinstance(nodes, list):
        raise ValueError("GitHub sent no list of sub-issues.")
    return [t for t in map(ticket, nodes) if t is not None]


def fetch(repo, spec, timeout=GH_TIMEOUT_S):
    """Read the tickets of the spec issue: (list, None) on success, (None, why) on a failure."""
    gh = shutil.which("gh")
    if gh is None:
        return None, "The gh command is not installed on the leader's machine."
    try:
        out = subprocess.run([gh, *command(repo, spec)], stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, f"gh did not answer in {timeout:g} seconds."
    except OSError as e:
        return None, "gh did not start: " + clean(e.strerror or e, MAX_ERROR)
    if out.returncode != 0:
        lines = [line for line in out.stderr.splitlines() if line.strip()]
        why = clean(lines[0], MAX_ERROR) if lines else f"exit code {out.returncode}"
        return None, "gh failed: " + why
    try:
        return parse(out.stdout), None
    except ValueError as e:
        return None, str(e)


def link(tracker, repo, spec):
    """Point the tracker at a spec issue. A new spec issue starts with no list; the same one keeps its list."""
    if tracker and (tracker.get("repo"), tracker.get("spec")) == (repo, spec):
        return tracker
    return {"repo": repo, "spec": spec, "list": None, "updated": None, "error": None, "failed": None}


def record(tracker, result, at):
    """Keep the result of one refresh. A failure keeps the last list and says when it failed."""
    tickets_, error = result
    if error is None:
        tracker.update(list=tickets_, updated=at, error=None, failed=None)
    else:
        tracker.update(error=error, failed=at)


def view(tracker):
    """What every reader of the Workflow tab receives."""
    if not tracker:
        return {"linked": False}
    return {"linked": True, "repo": tracker["repo"], "spec": tracker["spec"],
            "spec_url": issue_url(tracker["repo"], tracker["spec"]),
            "list": tracker["list"], "updated": tracker["updated"],
            "error": tracker["error"], "failed": tracker["failed"]}
