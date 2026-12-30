#!/usr/bin/env python3
"""review-room sign-offs: the leader's word that Claude may merge one pull request at one commit.

Python 3, standard library only. See ADR-0010 for the trust model.

A sign-off request is a ticket's pull request that waits for the leader (tickets.needs_approval), with no valid
sign-off for its head commit. The server finds the requests again on each read, from the last ticket refresh.
Only the leader link signs off, and only while every check of the head commit is green.

The data shape of a sign-off, as the server keeps it in the review state ("signoffs", oldest first):

    {"id": "so1", "repo": "lcguid/agent-skills", "pr": 61, "url": "https://github.com/lcguid/agent-skills/pull/61",
     "title": "feat(review-room): ...", "commit": "<40 hex digits>", "kind": "now", "by": "Leader",
     "at": "2026-12-30T10:00:00Z", "state": "valid", "ended": None,
     "comment": "pending", "comment_error": None}

- "kind" is "now" (every check was green). Later kinds (merge when green) add to this list.
- "state" is "valid" (Claude may merge exactly "commit"), "voided" (the pull request got a new head commit, or
  was closed without a merge) or "merged". "ended" is the time a valid sign-off stopped being valid.
- "comment" is the GitHub comment that records the sign-off: "pending", "posted" or "failed" (with
  "comment_error"). The comment is only a record; the sign-off counts without it.
"""
import tickets

KINDS = ("now",)
STATES = ("valid", "voided", "merged")
COMMENT = "Signed off in the review room by {by} for commit {commit}"


def sign_problem(payload):
    """Why the leader's sign-off request body is not usable, or None. A 400 problem."""
    if not tickets.repo_ok(payload.get("repo")):
        return "\"repo\" must be the GitHub repository of the pull request, as owner/name."
    if not tickets.spec_ok(payload.get("pr")):
        return "\"pr\" must be the number of the pull request, for example 61."
    if not tickets.commit_ok(payload.get("commit")):
        return "\"commit\" must be the head commit that you read, as 40 hex digits."
    return None


def valid_for(signoffs, repo, pr, commit):
    """The valid sign-off of this pull request at this commit, or None."""
    return next((s for s in signoffs or [] if s["state"] == "valid" and (s["repo"], s["pr"], s["commit"]) ==
                 (repo, pr, commit)), None)


def requests(ticket_list, signoffs):
    """The sign-off requests: each ticket's pull request that waits for the leader, without a valid sign-off for
    its head commit. Each is {"repo", "pr", "url", "title", "commit", "checks", "checks_state", "ticket",
    "ticket_title"}."""
    found = []
    for ticket in ticket_list or []:
        pr = ticket.get("needs_approval")
        if pr and not valid_for(signoffs, pr["repo"], pr["number"], pr["commit"]):
            found.append({"repo": pr["repo"], "pr": pr["number"], "url": pr["url"], "title": pr["title"],
                          "commit": pr["commit"], "checks": pr["checks"], "checks_state": pr["checks_state"],
                          "ticket": ticket["number"], "ticket_title": ticket["title"]})
    return found


def refusal(request, payload, signoffs):
    """Why the leader may not sign off now, or None. A 409 problem: the page shows an older state than GitHub's."""
    name = f"PR #{payload['pr']}"
    if request is None:
        if any(s["state"] == "valid" and (s["repo"], s["pr"], s["commit"]) ==
               (payload["repo"], payload["pr"], payload["commit"]) for s in signoffs or []):
            return f"You already signed off {name} at this commit. Claude merges it."
        return f"{name} does not wait for your sign-off. Reload the page."
    if request["commit"] != payload["commit"]:
        return (f"{name} has a new head commit since you read it. Reload the page, and read the new commit and "
                "its checks before you sign off.")
    if request["checks_state"] != "green":
        why = {"running": "Some checks still run.", "red": "A check failed.",
               "none": "No check has reported on this commit yet."}[request["checks_state"]]
        return f"You can sign off {name} only when every check is green. {why}"
    return None


def record(request, by, signoff_id, at):
    """A new sign-off, as the server keeps it."""
    return {"id": signoff_id, "repo": request["repo"], "pr": request["pr"], "url": request["url"],
            "title": request["title"], "commit": request["commit"], "kind": "now", "by": by, "at": at,
            "state": "valid", "ended": None, "comment": "pending", "comment_error": None}


def end(signoff, state, at):
    signoff.update(state=state, ended=at)


def settle(signoffs, pulls, at):
    """Void or end each valid sign-off after a ticket refresh: a merged pull request ends it as "merged"; a new
    head commit, or a pull request closed without a merge, voids it. A pull request that the refresh did not
    see keeps its sign-off. Return True when a sign-off changed."""
    changed = False
    for signoff in signoffs or []:
        pull = (pulls or {}).get(tickets.pull_key(signoff["repo"], signoff["pr"]))
        if signoff["state"] != "valid" or pull is None:
            continue
        if pull["state"] == "MERGED":
            end(signoff, "merged", at)
        elif pull["state"] == "CLOSED" or (pull["commit"] and pull["commit"] != signoff["commit"]):
            end(signoff, "voided", at)
        else:
            continue
        changed = True
    return changed


def comment_text(signoff):
    return COMMENT.format(by=signoff["by"], commit=signoff["commit"])


def comment_command(signoff):
    """The `gh` call that records a sign-off on GitHub, as an argument list, never a shell line. The repository and
    the number were checked when the sign-off was made; the body is one argument, whatever it holds."""
    return ["pr", "comment", str(signoff["pr"]), "--repo", signoff["repo"], "--body", comment_text(signoff)]


def post_comment(signoff, timeout):
    """Write the GitHub comment of a sign-off: None on success, or why it failed. Run it off the request path."""
    return tickets.run_gh(comment_command(signoff), timeout)[1]


def view(ticket_list, signoffs):
    """What the leader and Claude read: the open requests and every sign-off, oldest first."""
    return {"requests": requests(ticket_list, signoffs), "signoffs": list(signoffs or [])}
