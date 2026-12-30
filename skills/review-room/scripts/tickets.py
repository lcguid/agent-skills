#!/usr/bin/env python3
"""review-room tickets: the spec issue's tickets (its sub-issues) and their state, read from GitHub with `gh`.

Python 3, standard library only. The server runs fetch() on a timer, off the request path, and keeps the
last good list. Everything `gh` prints is untrusted text: this module keeps only the fields it checks,
and builds every link itself from the checked repository and number.
"""
import datetime
import json
import re
import shutil
import subprocess

GH_TIMEOUT_S = 30        # one `gh` call; the server never waits for it in a request
MAX_TICKETS = 100        # sub-issues read from one spec issue
MAX_TITLE = 300          # characters of a ticket title that the page shows
MAX_ERROR = 200          # characters of a `gh` error that the page shows
# The open pull requests of one ticket whose head commit and checks the refresh reads. Their own connection keeps
# the query cheap: GitHub counts the checks once for each pull request that the query can return.
MAX_OPEN_PRS = 2
MAX_CHECKS = 50          # checks of one pull request's head commit
MAX_CHECK_NAME = 100     # characters of a check's name that the page shows
COMMIT_RE = re.compile(r"[0-9a-f]{40}")   # a commit as GitHub names it: 40 lowercase hex digits
# The state of one check, from GitHub's answer: a check run (status, then conclusion) or a commit status (state).
GREEN_CONCLUSIONS = {"SUCCESS", "NEUTRAL", "SKIPPED"}
RUNNING_STATES = {"PENDING", "EXPECTED"}
# The checks of a pull request as one word: "green" (every check passed), "running" (none failed, some still
# run), "red" (one failed), or "none" (no check has reported yet, for example right after a push).
# owner/name, as GitHub allows them. An owner never starts with "-" or "@", so no value reads as an option or a file.
REPO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}")
IN_PROGRESS_LABEL = "in-progress"   # the label that ship-it puts on a claimed ticket
# The state of a ticket, and what the page calls it. The first rule that holds decides (see state_of).
STATES = {"open": "Open", "in_progress": "In progress", "pr_open": "PR open", "merged": "Merged",
          "closed": "Closed"}
DONE_STATES = {"merged", "closed"}   # a ticket in one of these states is done
# A time as GitHub sends it, in UTC. A time in any other form is dropped. The server writes its own times so too.
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
TIME_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
# The review decisions of an open pull request that leave it waiting for the leader. "CHANGES_REQUESTED"
# waits for its author; "APPROVED" waits for nobody. None: the repository asks for no review.
WAITS_FOR_LEADER = {None, "REVIEW_REQUIRED"}
QUERY = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      state
      subIssues(first: %d) {
        nodes {
          number title state closedAt
          repository { nameWithOwner }
          labels(first: 30) { nodes { name } }
          timelineItems(itemTypes: [LABELED_EVENT], last: 20) { nodes { ... on LabeledEvent { createdAt label { name } } } }
          closedByPullRequestsReferences(first: 10, includeClosedPrs: true) {
            nodes { number state isDraft reviewDecision mergedAt repository { nameWithOwner } }
          }
          openPullRequests: closedByPullRequestsReferences(first: %d) {
            nodes {
              number title headRefOid
              statusCheckRollup {
                contexts(first: %d) {
                  nodes {
                    __typename
                    ... on CheckRun { name status conclusion }
                    ... on StatusContext { context state }
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}""" % (MAX_TICKETS, MAX_OPEN_PRS, MAX_CHECKS)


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


def pull_url(repo, number):
    return f"https://github.com/{repo}/pull/{number}"


def time_ok(value):
    return isinstance(value, str) and TIME_RE.fullmatch(value) is not None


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


def nodes_of(node, field):
    """The objects in a list field of GitHub's answer; anything else counts as none."""
    box = node.get(field)
    nodes = box.get("nodes") if isinstance(box, dict) else None
    return [n for n in nodes if isinstance(n, dict)] if isinstance(nodes, list) else []


def state_of(node):
    states = {pr.get("state") for pr in nodes_of(node, "closedByPullRequestsReferences")}
    labels = {label.get("name") for label in nodes_of(node, "labels")}
    if "MERGED" in states:
        return "merged"
    if node.get("state") == "CLOSED":
        return "closed"
    if "OPEN" in states:
        return "pr_open"
    if IN_PROGRESS_LABEL in labels:
        return "in_progress"
    return "open"


def started_at(node):
    """When the ticket last got the in-progress label, or None."""
    times = [e.get("createdAt") for e in nodes_of(node, "timelineItems")
             if isinstance(e.get("label"), dict) and e["label"].get("name") == IN_PROGRESS_LABEL
             and time_ok(e.get("createdAt"))]
    return max(times, default=None)


def done_at(node, state):
    """When the ticket was done: its pull request merged, or else the issue closed. None while it is not done."""
    if state == "merged":
        return max((pr.get("mergedAt") for pr in nodes_of(node, "closedByPullRequestsReferences")
                    if pr.get("state") == "MERGED" and time_ok(pr.get("mergedAt"))), default=None)
    if state == "closed" and time_ok(node.get("closedAt")):
        return node["closedAt"]
    return None


def commit_ok(value):
    return isinstance(value, str) and COMMIT_RE.fullmatch(value) is not None


def check_state(check):
    """One check as "green", "running" or "red"; a check run that completed with any other conclusion is red."""
    if check.get("__typename") == "StatusContext":
        state = check.get("state")
        return "green" if state == "SUCCESS" else "running" if state in RUNNING_STATES else "red"
    if check.get("status") != "COMPLETED":
        return "running"
    return "green" if check.get("conclusion") in GREEN_CONCLUSIONS else "red"


def checks_of(pr):
    """The checks of a pull request's head commit, each {"name", "state"}, in GitHub's order."""
    rollup = pr.get("statusCheckRollup")
    found = nodes_of(rollup, "contexts") if isinstance(rollup, dict) else []
    return [{"name": clean(c.get("name") or c.get("context") or "A check", MAX_CHECK_NAME), "state": check_state(c)}
            for c in found[:MAX_CHECKS]]


def checks_state(checks):
    """All the checks as one word (see the comment at GREEN_CONCLUSIONS)."""
    states = {c["state"] for c in checks}
    if not states:
        return "none"
    return "red" if "red" in states else "running" if "running" in states else "green"


def head_of(node, number):
    """The title, head commit and checks of one open pull request of a ticket. A commit that is not in GitHub's
    form is None: then nobody can sign off the pull request."""
    pr = next((p for p in nodes_of(node, "openPullRequests") if p.get("number") == number), {})
    commit = pr.get("headRefOid") if commit_ok(pr.get("headRefOid")) else None
    checks = checks_of(pr)
    return {"title": clean(pr.get("title") or "", MAX_TITLE), "commit": commit, "checks": checks,
            "checks_state": checks_state(checks)}


def needs_approval(node, state):
    """The open pull request that waits for the leader's sign-off (not a draft, not approved on GitHub), with its
    head commit and checks; or None. This is the sign-off request of the ticket."""
    if state != "pr_open":
        return None
    for pr in nodes_of(node, "closedByPullRequestsReferences"):
        repo = (pr.get("repository") or {}).get("nameWithOwner")
        if (pr.get("state") == "OPEN" and pr.get("isDraft") is False and pr.get("reviewDecision") in WAITS_FOR_LEADER
                and spec_ok(pr.get("number")) and repo_ok(repo)):
            return {"number": pr["number"], "repo": repo, "url": pull_url(repo, pr["number"]),
                    **head_of(node, pr["number"])}
    return None


def pull_key(repo, number):
    return f"{repo}#{number}"


def pulls_of(nodes):
    """Every pull request of the tickets, as {"owner/name#61": {"state": "OPEN", "commit": sha or None}}: what the
    server needs to void or end a sign-off. The commit is known only for an open pull request."""
    found = {}
    for node in nodes:
        if not isinstance(node, dict):
            continue
        heads = {p.get("number"): p.get("headRefOid") for p in nodes_of(node, "openPullRequests")}
        for pr in nodes_of(node, "closedByPullRequestsReferences"):
            repo = (pr.get("repository") or {}).get("nameWithOwner")
            if spec_ok(pr.get("number")) and repo_ok(repo) and pr.get("state") in ("OPEN", "CLOSED", "MERGED"):
                head = heads.get(pr["number"])
                found[pull_key(repo, pr["number"])] = {"state": pr["state"], "commit": head if commit_ok(head) else None}
    return found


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
            "state_name": STATES[state], "url": issue_url(repo, number), "started": started_at(node),
            "done": done_at(node, state), "needs_approval": needs_approval(node, state)}


def parse(text):
    """The spec issue in `gh`'s answer: {"list": its tickets, "spec_closed": True when the issue is closed,
    "pulls": the state and head commit of each pull request (see pulls_of)}.
    Raise ValueError with what is wrong."""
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
    return {"list": [t for t in map(ticket, nodes) if t is not None], "spec_closed": issue.get("state") == "CLOSED",
            "pulls": pulls_of(nodes)}


def run_gh(args, timeout):
    """Run `gh` with an argument list, never a shell line, and no input: (what it printed, None) on success, or
    (None, why it failed) as one short line. The server calls it only off the request path."""
    gh = shutil.which("gh")
    if gh is None:
        return None, "The gh command is not installed on the leader's machine."
    try:
        out = subprocess.run([gh, *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, f"gh did not answer in {timeout:g} seconds."
    except OSError as e:
        return None, "gh did not start: " + clean(e.strerror or e, MAX_ERROR)
    if out.returncode != 0:
        lines = [line for line in out.stderr.splitlines() if line.strip()]
        why = clean(lines[0], MAX_ERROR) if lines else f"exit code {out.returncode}"
        return None, "gh failed: " + why
    return out.stdout, None


def fetch(repo, spec, timeout=GH_TIMEOUT_S):
    """Read the spec issue and its tickets: (what parse() returns, None) on success, (None, why) on a failure."""
    printed, error = run_gh(command(repo, spec), timeout)
    if error:
        return None, error
    try:
        return parse(printed), None
    except ValueError as e:
        return None, str(e)


def link(tracker, repo, spec):
    """Point the tracker at a spec issue. A new spec issue starts with no list; the same one keeps its list."""
    if tracker and (tracker.get("repo"), tracker.get("spec")) == (repo, spec):
        return tracker
    return {"repo": repo, "spec": spec, "list": None, "spec_closed": False, "pulls": {}, "updated": None,
            "error": None, "failed": None}


def record(tracker, result, at):
    """Keep the result of one refresh. A failure keeps the last list and says when it failed."""
    found, error = result
    if error is None:
        tracker.update(list=found["list"], spec_closed=found["spec_closed"], pulls=found["pulls"], updated=at,
                       error=None, failed=None)
    else:
        tracker.update(error=error, failed=at)


def facts(tracker):
    """What GitHub showed at the last refresh that worked, as {fact: the sentence that says it}. The facts are
    "spec_closed" (the spec issue is closed), "all_done" (every ticket is merged or closed) and "pr_merged" (a
    ticket has a merged pull request). None hold before the first refresh that worked."""
    if not tracker or tracker.get("list") is None:
        return {}
    spec, found = f"{tracker['repo']}#{tracker['spec']}", {}
    if tracker.get("spec_closed"):
        found["spec_closed"] = f"The spec issue {spec} is closed"
    listed = tracker["list"]
    if listed and all(t["state"] in DONE_STATES for t in listed):
        found["all_done"] = (f"The only ticket of {spec} is done" if len(listed) == 1
                             else f"All {len(listed)} tickets of {spec} are done")
    merged = next((t for t in listed if t["state"] == "merged"), None)
    if merged:
        name = f"#{merged['number']}" if merged["repo"] == tracker["repo"] else f"{merged['repo']}#{merged['number']}"
        found["pr_merged"] = f"Ticket {name} of {spec} has a merged pull request"
    return found


def estimate_key(repo, number):
    return f"{repo}#{number}"


def estimate_problem(payload):
    """Why Claude's estimate for a ticket is not usable, or None. "at" is a time with its zone, or null to clear."""
    if not repo_ok(payload.get("repo")):
        return "\"repo\" must be the GitHub repository of the ticket, as owner/name."
    if not spec_ok(payload.get("ticket")):
        return "\"ticket\" must be the number of the ticket, for example 54."
    if payload.get("at") is not None and utc(payload["at"]) is None:
        return ("\"at\" must be a time with its zone, for example \"2026-12-27T15:30:00Z\" or "
                "\"2026-12-27T16:30:00+01:00\", or null to clear the estimate.")
    return None


def utc(text):
    """An ISO 8601 time with its zone, as a UTC time in GitHub's form; None when it is not one."""
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        at = datetime.datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
        if at.tzinfo is None:
            return None
        return at.astimezone(datetime.timezone.utc).strftime(TIME_FORMAT)
    except (ValueError, OverflowError):   # not a time, or a time that leaves the calendar in UTC
        return None


def with_times(ticket, estimates, now):
    """A ticket with Claude's estimate, and "late" when the estimate is past and the ticket is not done."""
    estimate = (estimates or {}).get(estimate_key(ticket["repo"], ticket["number"]))
    late = bool(estimate) and ticket["state"] not in DONE_STATES and estimate < now
    return {"started": None, "done": None, "needs_approval": None, **ticket, "estimate": estimate, "late": late}


def view(tracker, estimates, now):
    """What every reader of the Workflow tab receives. now is the time in GitHub's form, for "late"."""
    if not tracker:
        return {"linked": False}
    shown = tracker["list"] if tracker["list"] is None else [with_times(t, estimates, now) for t in tracker["list"]]
    return {"linked": True, "repo": tracker["repo"], "spec": tracker["spec"],
            "spec_url": issue_url(tracker["repo"], tracker["spec"]),
            "list": shown, "updated": tracker["updated"],
            "error": tracker["error"], "failed": tracker["failed"]}
