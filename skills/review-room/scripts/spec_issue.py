#!/usr/bin/env python3
"""review-room spec issue: the end of a review writes its result as one spec issue on GitHub, with `gh`.

Python 3, standard library only. Claude's finish command runs this, not the server, so no request of the
page waits for GitHub. The body is Claude's spec, then one line that links the review page without its
secret link. Everything `gh` prints is untrusted text: only the link of the new issue is kept, and only
when it names the same repository.
"""
import re
import shutil
import subprocess

import tickets
import workflow

GH_TIMEOUT_S = 60        # one `gh issue create`; Claude's command waits for it, the server never does
ISSUE_LINK = re.compile(r"https://github\.com/([^/\s]+/[^/\s]+)/issues/([0-9]+)")


def problem(repo, title, body):
    """Why the spec issue cannot be written as given, or None. Checked before `gh` runs."""
    if not tickets.repo_ok(repo):
        return "--repo must be a GitHub repository as owner/name, for example lcguid/agent-skills."
    if not workflow.one_line(title):
        return f"--title must be one line of text, at most {workflow.MAX_LINE} characters."
    if not body.strip():
        return "The body file is empty. Write the spec in it first, in the /to-spec layout."
    return None


def with_page_link(body, topic, page_url):
    """The spec, then where it comes from: the review page, without any secret link."""
    return (f"{body.rstrip()}\n\n---\n\nThis spec is the result of the review \"{topic}\". "
            f"Review page: {page_url} — it runs on the leader's machine, and each person opens it "
            "with their own link.\n")


def create(repo, title, body, timeout=GH_TIMEOUT_S):
    """Write the issue: (its number, None), or (None, why it failed)."""
    gh = shutil.which("gh")
    if gh is None:
        return None, "The gh command is not installed. Install it and sign in with: gh auth login"
    try:
        out = subprocess.run([gh, "issue", "create", f"--repo={repo}", f"--title={title}", "--body-file", "-"],
                             input=body, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, f"gh did not answer in {timeout:g} seconds. Check on GitHub whether the issue exists."
    except OSError as e:
        return None, "gh did not start: " + tickets.clean(e.strerror or e, tickets.MAX_ERROR)
    if out.returncode != 0:
        lines = [line for line in out.stderr.splitlines() if line.strip()]
        return None, "gh failed: " + (tickets.clean(lines[0], tickets.MAX_ERROR) if lines
                                      else f"exit code {out.returncode}")
    found = ISSUE_LINK.fullmatch(out.stdout.strip().splitlines()[-1].strip()) if out.stdout.strip() else None
    if not found or found.group(1).lower() != repo.lower() or not tickets.spec_ok(int(found.group(2))):
        return None, ("gh did not print the link of a new issue in " + repo + ": "
                      + tickets.clean(out.stdout, tickets.MAX_ERROR) + ". Check on GitHub whether the issue exists.")
    return int(found.group(2)), None
