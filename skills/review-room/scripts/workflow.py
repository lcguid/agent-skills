#!/usr/bin/env python3
"""review-room workflow: the steps of the mattpocock-skills flow, and what the page shows of them.

Python 3, standard library only. Claude's commands set the current step and the checklist for the next
step; the leader asks Claude to prepare the next step; Claude says which command the leader types. The
page never runs a command: the commands of the flow are user-only, so the page shows them with Copy.
"""
import collections
import re
from xml.sax.saxutils import escape

import diagrams

# The flow, in order: id, name, the command the leader types to start the step, and what the step does.
Step = collections.namedtuple("Step", "id name command does")
STEPS = tuple(Step(*step) for step in (
    ("grill", "Grill with docs", "/grill-with-docs",
     "Claude asks questions until the design is clear. The review page shows the living document, "
     "a spec draft that grows each round."),
    ("spec", "Spec issue", "/to-spec",
     "Claude writes the finished document as one spec issue on GitHub, in the same session. "
     "On a review page, Claude does this when the leader finishes the review."),
    ("tickets", "Tickets", "/to-tickets <spec issue>",
     "Claude splits the spec into small tickets. Each ticket works end to end."),
    ("build", "Build", "/work-on <ticket>",
     "Claude claims one ticket, makes its branch and worktree, and builds it test-first."),
    ("review", "Review & merge", "/push",
     "Claude opens the pull request. A person approves it, and then it is merged."),
))
STEP_IDS = tuple(step.id for step in STEPS)
MAX_CHECKLIST = 20      # lines in the checklist for the next step
MAX_LINE = 300          # characters in one checklist line, a note, or a command


def start():
    """The workflow of a new review: the first step, no checklist, nothing prepared."""
    return {"step": STEP_IDS[0], "checklist": [], "preparing": False, "ready": None}


def next_step(step):
    """The id of the step after this one, or None after the last step."""
    at = STEP_IDS.index(step) + 1
    return STEP_IDS[at] if at < len(STEP_IDS) else None


def move(flow, step):
    """Make step the current step. A new step starts with no checklist, and ends the working state and the
    command of the step before; the same step keeps them."""
    if step != flow["step"]:
        flow.update(step=step, checklist=[], preparing=False, ready=None)


def name(step):
    return next(s.name for s in STEPS if s.id == step)


def one_line(value, limit=MAX_LINE):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit and value.strip().isprintable()


# Claude's status in the top bar: what Claude waits for from the leader, or what Claude is doing.
STATUS_KINDS = ("waiting", "working")
MAX_LINK = 500           # characters in the link of a "Waiting for you" status
LINK_RE = re.compile(r"https://[^\s/?#]+(?:[/?#]\S*)?")


def link_ok(link):
    """True for one printable https:// address of at most MAX_LINK characters."""
    return isinstance(link, str) and len(link) <= MAX_LINK and LINK_RE.fullmatch(link) is not None and link.isprintable()


def status_problem(payload):
    """Why Claude's status is not usable, or None. "kind" null clears the status."""
    kind = payload.get("kind")
    if kind is None and "kind" in payload:
        return None
    if kind not in STATUS_KINDS:
        return "\"kind\" must be \"waiting\" (Waiting for you), \"working\", or null to clear the status."
    if not one_line(payload.get("text")):
        return f"\"text\" must be one line of text, at most {MAX_LINE} characters: the reason, or what you are doing."
    if "link" in payload:
        if kind != "waiting":
            return "Only a \"waiting\" status has a link: the page where the leader acts."
        if not link_ok(payload["link"]):
            return f"\"link\" must be one https:// address, at most {MAX_LINK} characters."
    return None


def status(payload, at):
    """The status as the server keeps it, or None to clear it."""
    if payload.get("kind") is None:
        return None
    kept = {"kind": payload["kind"], "text": payload["text"].strip(), "at": at}
    if "link" in payload:
        kept["link"] = payload["link"]
    return kept


def set_problem(payload):
    """Why Claude's change of the step and its checklist is not usable, or None."""
    if payload.get("step") not in STEP_IDS:
        return f"\"step\" must be one of: {', '.join(STEP_IDS)}."
    checklist = payload.get("checklist", [])
    if not isinstance(checklist, list) or len(checklist) > MAX_CHECKLIST:
        return f"\"checklist\" must be a list of at most {MAX_CHECKLIST} lines."
    for line in checklist:
        if not isinstance(line, dict) or not one_line(line.get("text")) or not isinstance(line.get("done"), bool):
            return ("Each checklist line must be an object with a one-line \"text\" and \"done\" (true or false), "
                    "for example {\"text\": \"Every question has an answer.\", \"done\": false}.")
    return None


def ready_problem(payload):
    """Why Claude's "the next step is ready" is not usable, or None."""
    if not one_line(payload.get("command")) or not payload["command"].strip().startswith("/"):
        return ("\"command\" must be the one-line command that the leader types, starting with \"/\", "
                "for example \"/to-spec\".")
    if "note" in payload and not one_line(payload["note"]):
        return f"\"note\" must be one line of text, at most {MAX_LINE} characters, or left out."
    return None


# The diagram roles (see diagrams.ROLES) that show where a step is, and the legend that names them. The page's
# styles give each role its colour, so the legend and the colours change together, here and in page.css.
DONE, CURRENT, LATER = "service", "accent", "box"
LEGEND = "Green: a closed stage. Blue, with a thick border: the current step. Grey: open."


# The hand-drawn flow: one row of boxes, left to right, on a grid. See references/diagrams.md for the style.
BOX_W, BOX_H, GAP, MARGIN, TOP = 120, 48, 40, 10, 30
ARROW = ('<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
         'orient="auto"><path class="arrowhead" d="M0 0L10 5L0 10z"/></marker></defs>')


def flow_svg(step, closed=()):
    """The flow as a hand-drawn SVG, which the diagrams module checks and draws like any diagram on the page.

    Each step is a box with the class of its role: a step whose stage is closed is done, wherever it is in the
    flow; the current step is the accent, and "You are here" stands under it; every other step is still open.
    When the current step's stage is closed too, no step is current. The page gives each role its colours,
    in the light and the dark theme.
    """
    here = None if step in closed else STEP_IDS.index(step)
    width = 2 * MARGIN + len(STEPS) * BOX_W + (len(STEPS) - 1) * GAP
    middle = TOP + BOX_H // 2
    title = "The workflow. Every stage is closed." if here is None else f"The workflow. The current step is {name(step)}."
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {TOP + BOX_H + 40}">',
             f"<title>{escape(title)}</title>", ARROW]
    for i, s in enumerate(STEPS):
        x = MARGIN + i * (BOX_W + GAP)
        centre = x + BOX_W // 2
        role = DONE if s.id in closed else CURRENT if i == here else LATER
        parts.append(f'<text class="small muted" x="{centre}" y="{TOP - 12}" text-anchor="middle" '
                     f'dominant-baseline="central">Step {i + 1}</text>')
        parts.append(f'<g><rect class="{role}" x="{x}" y="{TOP}" width="{BOX_W}" height="{BOX_H}" rx="6"/>'
                     f'<text x="{centre}" y="{middle}" text-anchor="middle" dominant-baseline="central">'
                     f'{escape(s.name)}</text></g>')
        if i == here:
            parts.append(f'<text class="small strong" x="{centre}" y="{TOP + BOX_H + 20}" text-anchor="middle" '
                         'dominant-baseline="central">You are here</text>')
        if i + 1 < len(STEPS):
            parts.append(f'<line class="line" x1="{x + BOX_W}" y1="{middle}" x2="{x + BOX_W + GAP}" y2="{middle}" '
                         'marker-end="url(#arrow)"/>')
    return "".join(parts) + "</svg>"


def view(workflow, closed=()):
    """What every reader of the page receives: the steps, where the work is, and the drawing of the flow.
    closed holds the steps whose stage is closed."""
    step = workflow["step"]
    drawing, _ = diagrams.drawing({"svg": flow_svg(step, closed)}, "wf-")
    following = next_step(step)
    return {"steps": [s._asdict() for s in STEPS],
            "step": step, "name": name(step), "next": following, "next_name": following and name(following),
            "checklist": workflow["checklist"], "preparing": workflow["preparing"], "ready": workflow["ready"],
            "drawing": drawing, "legend": LEGEND}


def finish(flow, spec):
    """The review is finished, and its spec issue exists: the next step is the tickets of that issue."""
    flow.update(step="spec", checklist=[], preparing=False,
                ready={"step": "tickets", "command": f"/to-tickets {spec}",
                       "note": f"The review is finished. Its result is spec issue #{spec}."})


def last_step_problem(flow):
    """Why the current step has no next step to prepare or make ready, or None."""
    if next_step(flow["step"]) is None:
        return f"{name(flow['step'])} is the last step. There is no next step."
    return None


def stale_problem(flow, step):
    """Why the step that the leader read is not the current step, or None. A 409 problem."""
    if step != flow["step"]:
        return f"The work is now at the step {name(flow['step'])}. Reload the page and read it first."
    return None
