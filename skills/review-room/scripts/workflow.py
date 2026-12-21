#!/usr/bin/env python3
"""review-room workflow: the steps of the mattpocock-skills flow, and what the page shows of them.

Python 3, standard library only. Claude's commands set the current step and the checklist for the next
step; the leader asks Claude to prepare the next step; Claude says which command the leader types. The
page never runs a command: the commands of the flow are user-only, so the page shows them with Copy.
"""
import diagrams

# The flow, in order: id, name, the command the leader types to start the step, and what the step does.
STEPS = (
    ("grill", "Grill & PRD", "/grill-with-docs",
     "Claude asks questions until the design is clear. The review page shows the living document, "
     "a PRD that grows each round."),
    ("spec", "Spec issue", "/to-spec",
     "Claude writes the finished document as one spec issue on GitHub, in the same session."),
    ("tickets", "Tickets", "/to-tickets <spec issue>",
     "Claude splits the spec into small tickets. Each ticket works end to end."),
    ("build", "Build", "/work-on <ticket>",
     "Claude claims one ticket, makes its branch and worktree, and builds it test-first."),
    ("review", "Review & merge", "/push",
     "Claude opens the pull request. A person approves it, and then it is merged."),
)
STEP_IDS = tuple(step[0] for step in STEPS)
MAX_CHECKLIST = 20      # lines in the checklist for the next step
MAX_LINE = 300          # characters in one checklist line, a note, or a command


def start():
    """The workflow of a new review: the first step, no checklist, nothing prepared."""
    return {"step": STEP_IDS[0], "checklist": [], "preparing": False, "ready": None}


def next_step(step):
    """The id of the step after this one, or None after the last step."""
    at = STEP_IDS.index(step) + 1
    return STEP_IDS[at] if at < len(STEP_IDS) else None


def name(step):
    return next(s[1] for s in STEPS if s[0] == step)


def one_line(value, limit=MAX_LINE):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit and value.strip().isprintable()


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


def flow_source(step):
    """The flow as a Mermaid flowchart: the steps before the current one are done, the current one is marked."""
    here = STEP_IDS.index(step)
    roles = ["service" if i < here else "accent" if i == here else "box" for i in range(len(STEPS))]
    boxes = [f"{s[0]}[{s[1]}]:::{role}" for s, role in zip(STEPS, roles)]
    return "flowchart LR\n  " + " --> ".join(boxes)


def view(workflow):
    """What every reader of the page receives: the steps, where the work is, and the drawing of the flow."""
    step = workflow["step"]
    drawing, _ = diagrams.drawing({"mermaid": flow_source(step)}, "wf-")
    following = next_step(step)
    return {"steps": [{"id": s[0], "name": s[1], "command": s[2], "does": s[3]} for s in STEPS],
            "step": step, "name": name(step), "next": following, "next_name": following and name(following),
            "checklist": workflow["checklist"], "preparing": workflow["preparing"], "ready": workflow["ready"],
            "drawing": drawing}
