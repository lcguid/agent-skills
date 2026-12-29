#!/usr/bin/env python3
"""review-room stages: the five stages of the work, and which of them are closed.

Python 3, standard library only. The data shape, as the server keeps it in the review state:

    "stages": {"grill": {"result": "lcguid/agent-skills#86",
                         "url": "https://github.com/lcguid/agent-skills/issues/86",
                         "focus": "The design of stages and to-dos.", "at": "2026-12-28T10:00:00Z"}}
    "closed": {"result": ..., "url": ..., "focus": ..., "at": ..., "stage": "merge" or None}

"stages" holds only the closed stages. A stage that is not in it is open (its result, url, focus and at are
null in the view); the open stage that is the workflow
step is current. "closed" is the end of the whole review, or missing while the review is open: its "stage" is
the stage whose close closed the review, or None when Claude closed the review itself.
"""
import re

import tickets
import workflow

# The stages, in order, and the workflow step that each one is. The step "review" is the stage "merge".
STAGE_IDS = ("grill", "spec", "tickets", "build", "merge")
STEP_OF = dict(zip(STAGE_IDS, workflow.STEP_IDS))
STAGE_OF = dict(zip(workflow.STEP_IDS, STAGE_IDS))
ISSUE_RE = re.compile(rf"({tickets.REPO_RE.pattern})#([1-9][0-9]{{0,8}})")


# The GitHub check. Each fact that GitHub shows (see tickets.facts) proves that the work reached a stage:
# a merged pull request means the build started; every ticket done means the build is over; a closed spec
# issue means every stage is over (None). The first fact that is ahead of the current stage is the mismatch.
REACHED = (("spec_closed", None), ("all_done", "merge"), ("pr_merged", "build"))

OPEN = {"result": None, "url": None, "focus": None, "at": None}   # what an open stage shows of a close


def stage_problem(stage):
    """Why a stage id is not usable, or None."""
    if stage not in STAGE_IDS:
        return f"\"stage\" must be one of: {', '.join(STAGE_IDS)}."
    return None


def result_url(result):
    """The link of a result: an https:// address as it is, or the issue page of owner/name#number. None when
    the result is neither."""
    if not isinstance(result, str) or not result.isprintable():
        return None
    if workflow.link_ok(result):
        return result
    match = ISSUE_RE.fullmatch(result)
    if match and tickets.repo_ok(match.group(1)):
        return tickets.issue_url(match.group(1), int(match.group(2)))
    return None


def close_problem(payload):
    """Why a close (of a stage or of the review) is not usable, or None."""
    if result_url(payload.get("result")) is None:
        return ("\"result\" must be one https:// link, or an issue as owner/name#number, "
                "for example \"lcguid/agent-skills#86\".")
    if not workflow.one_line(payload.get("focus")):
        return f"\"focus\" must be one line of text, at most {workflow.MAX_LINE} characters: what the stage was about."
    return None


def record(payload, at):
    """A close as the server keeps it."""
    return {"result": payload["result"], "url": result_url(payload["result"]), "focus": payload["focus"].strip(),
            "at": at}


def current(closed, step):
    """The current stage: the workflow step, or None when every stage is closed."""
    stage = STAGE_OF[step]
    return None if stage in closed else stage


def after_close(closed, step):
    """The workflow step after a close: the same step, or, when its stage closed, the first open stage after
    it, then the first open stage before it. When every stage is closed, the step stays."""
    stage = STAGE_OF[step]
    if stage not in closed:
        return step
    at = STAGE_IDS.index(stage)
    for later in STAGE_IDS[at + 1:] + STAGE_IDS[:at]:
        if later not in closed:
            return STEP_OF[later]
    return step


def closed_steps(closed):
    """The workflow steps whose stage is closed."""
    return {STEP_OF[stage] for stage in closed}


def all_closed(closed):
    return all(stage in closed for stage in STAGE_IDS)


def closed_step_problem(closed, step):
    """Why the workflow cannot move to this step, or None: a closed stage is never the current one."""
    stage = STAGE_OF[step]
    if stage in closed:
        return f"The stage {workflow.name(step)} is closed. Reopen it first: stage --reopen {stage}."
    return None


def view(closed, step):
    """Every stage as every reader sees it: id, name, state (open, current or closed), and the close."""
    now = current(closed, step)
    return [{"id": stage, "name": workflow.name(STEP_OF[stage]),
             "state": "closed" if stage in closed else "current" if stage == now else "open",
             **closed.get(stage, OPEN)}
            for stage in STAGE_IDS]


def mismatch(closed, step, facts):
    """The current stage when GitHub shows that the work is past it, or None. A stage ahead of GitHub is no
    mismatch: Claude can know more than GitHub. The result is {"stage", "name", "fact", "text"}."""
    now = current(closed, step)
    if now is None:
        return None
    for fact, reached in REACHED:
        if fact in facts and (reached is None or STAGE_IDS.index(now) < STAGE_IDS.index(reached)):
            name = workflow.name(step)
            return {"stage": now, "name": name, "fact": fact, "text": f"{facts[fact]}, but the stage is still {name}."}
    return None
