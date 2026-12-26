#!/usr/bin/env python3
"""review-room diagrams: check a hand-drawn SVG against an allowlist, and draw a Mermaid flowchart.

Python 3, standard library only. Both kinds give the page a drawing as plain data, not markup:
a tree {"tag": ..., "attrs": {...}, "children": [...]}, where a child is a tree or a text.
The page builds SVG elements from it with createElementNS, setAttribute and text nodes, so the
browser never parses markup from a round.

Colours come from the page, by role: a shape names its role in its class (for example "store"),
and the page's styles give each role its colours in the light and the dark theme. So a diagram
holds no colour of its own, and the page's styles (CSP: default-src 'self') need no inline style.
"""
import functools
import math
import re
import xml.etree.ElementTree as ET

SVG_NS = "http://www.w3.org/2000/svg"
MAX_NODES = 3000          # elements in one hand-drawn SVG
MAX_DEPTH = 40            # elements inside each other; the check walks the tree with recursion
MAX_BOXES = 200           # boxes in one Mermaid diagram

# The allowlist. Nothing that runs code, loads a file, or holds a style: no script, no style element or
# attribute, no foreignObject, no a, image or use, no href, no event handler, and no colour attribute.
ELEMENTS = {"svg", "g", "title", "desc", "defs", "marker", "rect", "circle", "ellipse", "line", "polyline",
            "polygon", "path", "text", "tspan"}
TEXT_ELEMENTS = {"title", "desc", "text", "tspan"}   # the elements whose words the drawing keeps
ATTRIBUTES = {
    "id", "class", "role", "aria-label", "aria-hidden",
    "viewBox", "preserveAspectRatio", "width", "height",
    "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "dx", "dy", "d", "points", "transform",
    "refX", "refY", "markerWidth", "markerHeight", "markerUnits", "orient",
    "marker-start", "marker-mid", "marker-end",
    "stroke-width", "stroke-dasharray", "stroke-linecap", "stroke-linejoin", "opacity",
    "text-anchor", "dominant-baseline", "font-size", "font-weight", "font-style",
}
MARKER_ATTRIBUTES = ("marker-start", "marker-mid", "marker-end")
# The classes a diagram may use. The page's styles give each one its look in both themes.
ROLES = ("actor", "service", "store", "external", "accent", "risk", "box")   # what a box is
CLASSES = set(ROLES) | {"line", "dashed", "thick", "arrowhead", "muted", "strong", "small", "paper"}
ID = re.compile(r"[A-Za-z][\w-]*\Z")
# The characters a number, a list of numbers, a path, a transform or a keyword needs. No quote, colon,
# backslash or semicolon, so no value can hold a URL or a CSS escape.
PLAIN_VALUE = re.compile(r"[\w\s.,#%()+-]*\Z")


class Refused(ValueError):
    """Why a diagram cannot go on the page."""


def drawing(block, prefix):
    """(tree, None) for the drawing of a diagram block, or (None, why it cannot be drawn).

    prefix goes in front of every id in the drawing, so two drawings on one page never share an id,
    and no id of a drawing is also an id of the page.
    """
    kind = "svg" if "svg" in block else "mermaid"
    return cached_drawing(kind, block[kind], prefix)


@functools.lru_cache(maxsize=256)
def cached_drawing(kind, source, prefix):
    """The page asks for every drawing on each poll; draw each source once. Nobody changes a tree."""
    try:
        return (svg_tree if kind == "svg" else mermaid_tree)(source, prefix), None
    except Refused as why:
        return None, str(why)


def diagram_problem(block):
    """Why a diagram block is not usable, or None. It has a title and exactly one of svg or mermaid."""
    where = f"diagram {block['id']!r}"
    if not filled(block.get("title")):
        return f"The {where} needs a non-empty text \"title\": it says what the drawing shows."
    if "caption" in block and not filled(block["caption"]):
        return f"The \"caption\" of the {where} must be a non-empty text, or left out."
    kinds = [kind for kind in ("svg", "mermaid") if kind in block]
    if len(kinds) != 1:
        return f"The {where} needs exactly one of \"svg\" (a hand-drawn SVG) or \"mermaid\" (a Mermaid flowchart)."
    if not filled(block[kinds[0]]):
        return f"The \"{kinds[0]}\" of the {where} must be a non-empty text."
    _, problem = drawing(block, "check-")
    return f"The {where} cannot be drawn. {problem}" if problem else None


def filled(value):
    return isinstance(value, str) and bool(value.strip())


# A hand-drawn SVG: parse it, refuse anything outside the allowlist, and keep the rest as a tree.

def local_name(name, what):
    """The name of a tag or attribute without the SVG namespace; refuse any other namespace."""
    if name.startswith("{"):
        namespace, name_ = name[1:].split("}", 1)
        if namespace != SVG_NS:
            raise Refused(f"The SVG uses the {what} {name_!r} from {namespace}. A diagram uses only SVG.")
        return name_
    return name


def svg_tree(source, prefix):
    if re.search(r"<!\s*(DOCTYPE|ENTITY)", source, re.IGNORECASE):
        raise Refused("The SVG cannot hold a DOCTYPE or an ENTITY declaration.")
    try:
        root = ET.fromstring(source)
    except ET.ParseError as e:
        raise Refused(f"The SVG is not valid XML: {e}.") from None
    if local_name(root.tag, "element") != "svg":
        raise Refused("The drawing must be one <svg> element.")
    if not root.get("viewBox"):
        raise Refused("The <svg> needs a viewBox, for example viewBox=\"0 0 640 360\", so the page can scale it.")
    ids = set()
    for element in root.iter():
        if element.get("id") is not None:
            if not ID.match(element.get("id")):
                raise Refused(f"The id {element.get('id')!r} must start with a letter and hold only letters, "
                              "digits, '-' and '_'.")
            ids.add(element.get("id"))
    count = [0]

    def build(element, depth=1):
        count[0] += 1
        if depth > MAX_DEPTH:
            raise Refused(f"The SVG nests elements more than {MAX_DEPTH} deep. Draw it flatter.")
        if count[0] > MAX_NODES:
            raise Refused(f"The SVG has more than {MAX_NODES} elements. Draw it simpler, or use Mermaid.")
        tag = local_name(element.tag, "element")
        if tag not in ELEMENTS:
            raise Refused(f"The SVG uses <{tag}>, which a diagram cannot use. "
                          f"Allowed elements: {', '.join(sorted(ELEMENTS))}.")
        attrs = {}
        for key, value in element.attrib.items():
            name = local_name(key, "attribute")
            if name not in ATTRIBUTES:
                raise Refused(f"The SVG uses the attribute {name!r} on <{tag}>, which a diagram cannot use. "
                              "Give colours with a role class, not with style, fill or stroke.")
            attrs[name] = checked_value(name, value, tag, ids, prefix)
        children = [element.text] if tag in TEXT_ELEMENTS and element.text else []
        for child in element:
            children.append(build(child, depth + 1))
            if tag in TEXT_ELEMENTS and child.tail:
                children.append(child.tail)
        return tree(tag, attrs, children)

    return build(root)


def checked_value(name, value, tag, ids, prefix):
    """The value of one allowed attribute, with ids prefixed; refuse a link to anything outside the SVG."""
    if name == "id":
        return prefix + value
    if name == "class":
        unknown = [c for c in value.split() if c not in CLASSES]
        if unknown:
            raise Refused(f"The SVG uses the class {unknown[0]!r} on <{tag}>. "
                          f"Allowed classes: {', '.join(sorted(CLASSES))}.")
        return " ".join(value.split())
    if name in MARKER_ATTRIBUTES:
        match = re.fullmatch(r"\s*url\(\s*#([A-Za-z][\w-]*)\s*\)\s*", value)
        if not match or match.group(1) not in ids:
            raise Refused(f"The {name} of <{tag}> must be url(#id) of a marker in the same SVG.")
        return f"url(#{prefix}{match.group(1)})"
    if name == "aria-label":   # words, set as an attribute value; never a link
        return value
    if not PLAIN_VALUE.match(value) or "url(" in value.lower():
        raise Refused(f"The attribute {name!r} of <{tag}> holds {value!r}. A value holds only numbers, "
                      "words and the signs . , # % ( ) + - and never a link or a URL.")
    return value


# A Mermaid flowchart: the subset that large graphs need, drawn as layered boxes and arrows.

HEADER = re.compile(r"(?:graph|flowchart)(?:\s+(TD|TB|BT|LR|RL))?\s*\Z")
NODE_ID = re.compile(r"[A-Za-z0-9_]+")
SHAPES = (("((", "))", "circle"), ("([", "])", "round"), ("[(", ")]", "round"), ("[[", "]]", "box"),
          ("{{", "}}", "diamond"), ("[", "]", "box"), ("(", ")", "round"), ("{", "}", "diamond"))
ROLE_MARK = re.compile(r":::([A-Za-z]+)")
EDGE = re.compile(r"\s*(?:(?P<open>--|-\.|==)\s+(?P<text>[^\s|][^|]*?)\s+(?P<close>-->|---|\.->|\.-|==>|===)"
                  r"|(?P<op>-\.->|-\.-|-->|---|==>|===))\s*(?:\|(?P<label>[^|]*)\|)?\s*")
CLASS_LINE = re.compile(r"class\s+([A-Za-z0-9_]+(?:\s*,\s*[A-Za-z0-9_]+)*)\s+([A-Za-z]+)\s*\Z")
UNSUPPORTED = {"subgraph": "Groups (subgraph) are not supported. Draw the groups as a hand-drawn SVG.",
               "end": "Groups (subgraph ... end) are not supported. Draw the groups as a hand-drawn SVG.",
               "classDef": "classDef is not supported: colours come from roles. Write A:::store or class A store.",
               "style": "style is not supported: colours come from roles. Write A:::store or class A store.",
               "linkStyle": "linkStyle is not supported. Use -.-> for a dashed arrow and ==> for a thick one.",
               "click": "click is not supported: a diagram on the page does not run code or open links."}


def mermaid_tree(source, prefix):
    direction, nodes, edges = parse_mermaid(source)
    return draw(direction, nodes, edges, prefix)


def parse_mermaid(source):
    """The direction, the boxes (in order of first use) and the arrows of a Mermaid flowchart."""
    statements = []
    for number, line in enumerate(source.splitlines(), 1):
        for part in line.split(";"):
            part = part.strip()
            if part and not part.startswith("%%"):
                statements.append((number, part))
    if not statements:
        raise Refused("The Mermaid diagram is empty.")
    header = HEADER.match(statements[0][1])
    if not header:
        raise Refused("A Mermaid diagram starts with \"flowchart TD\" or \"flowchart LR\" "
                      "(graph, and TB, BT and RL, work too). Other kinds of Mermaid diagram are not supported.")
    direction = header.group(1) or "TD"
    nodes, edges = {}, []
    for number, statement in statements[1:]:
        keyword = statement.split()[0]
        if keyword in UNSUPPORTED:
            raise Refused(f"Line {number}: {UNSUPPORTED[keyword]}")
        try:
            parse_statement(statement, nodes, edges)
        except Refused as why:
            raise Refused(f"Line {number} ({statement!r}): {why}") from None
    if not nodes:
        raise Refused("The Mermaid diagram has no boxes.")
    if len(nodes) > MAX_BOXES:
        raise Refused(f"The Mermaid diagram has more than {MAX_BOXES} boxes. Split it into smaller diagrams.")
    return direction, nodes, edges


def parse_statement(text, nodes, edges):
    match = CLASS_LINE.match(text)
    if match:
        role = known_role(match.group(2))
        for node_id in re.split(r"\s*,\s*", match.group(1)):
            node(nodes, node_id)["role"] = role
        return
    at, pos = parse_node(text, 0, nodes)
    while pos < len(text):
        match = EDGE.match(text, pos)
        if not match:
            raise Refused("It is not a box or an arrow. Write for example A[Label] --> B[Label].")
        op = match.group("op") or match.group("open") + match.group("close")
        label = match.group("label") if match.group("label") is not None else match.group("text")
        to, pos = parse_node(text, match.end(), nodes)
        edges.append({"from": at, "to": to, "label": (label or "").strip(),
                      "dashed": "." in op, "thick": "=" in op, "arrow": op.endswith(">")})
        at = to


def known_role(role):
    if role not in ROLES:
        raise Refused(f"The role {role!r} is not known. Roles: {', '.join(ROLES)}.")
    return role


def node(nodes, node_id):
    return nodes.setdefault(node_id, {"id": node_id, "label": node_id, "shape": "box", "role": "box"})


def parse_node(text, pos, nodes):
    """One box: an id, an optional shape with its label, and an optional :::role. Return (id, next pos)."""
    match = NODE_ID.match(text, pos)
    if not match:
        raise Refused("A box needs an id of letters, digits and '_', for example A or step_1.")
    node_id, pos = match.group(), match.end()
    label = shape = None
    for opener, closer, kind in SHAPES:
        if text.startswith(opener, pos):
            start = pos + len(opener)
            if text.startswith('"', start):
                end_quote = text.find('"', start + 1)
                if end_quote < 0 or not text.startswith(closer, end_quote + 1):
                    raise Refused(f"The label of box {node_id!r} has no closing \" and {closer}.")
                label, pos = text[start + 1:end_quote], end_quote + 1 + len(closer)
            else:
                end = text.find(closer, start)
                if end < 0:
                    raise Refused(f"The label of box {node_id!r} has no closing {closer}.")
                label, pos = text[start:end].strip(), end + len(closer)
            shape = kind
            break
    role = None
    match = ROLE_MARK.match(text, pos)
    if match:
        role, pos = known_role(match.group(1)), match.end()
    box = node(nodes, node_id)
    if label is not None:
        box["label"], box["shape"] = label, shape
    if role:
        box["role"] = role
    return node_id, pos


# The layout: boxes in layers along the direction of the arrows, the longest path deciding the layer.

CHAR_W, LINE_H, PAD_X, PAD_Y = 7.6, 18, 16, 10
GAP_ALONG, GAP_ACROSS, MARGIN = 64, 28, 12


def lines_of(label):
    return [line.strip() for line in re.split(r"<br\s*/?>|\n", label)] or [""]


def measure(box):
    lines = lines_of(box["label"])
    text_w = max(len(line) for line in lines) * CHAR_W
    text_h = len(lines) * LINE_H
    if box["shape"] == "diamond":
        return text_w * 1.4 + 40, text_h * 1.6 + 28
    if box["shape"] == "circle":
        return text_w + 40, text_h + 28
    return max(48, text_w + 2 * PAD_X), text_h + 2 * PAD_Y


def layers(nodes, edges):
    """The boxes of each layer, in order. An arrow that closes a loop does not push its target down."""
    order = list(nodes)
    after = {n: [] for n in order}
    for e in edges:
        after[e["from"]].append(e["to"])
    back, state = set(), {}
    for start in order:   # depth first, without recursion: an arrow to a box on the path closes a loop
        if start in state:
            continue
        stack = [(start, iter(after[start]))]
        state[start] = "open"
        while stack:
            at, nexts = stack[-1]
            to = next(nexts, None)
            if to is None:
                state[at] = "done"
                stack.pop()
            elif state.get(to) == "open":
                back.add((at, to))
            elif to not in state:
                state[to] = "open"
                stack.append((to, iter(after[to])))
    forward = [(e["from"], e["to"]) for e in edges if (e["from"], e["to"]) not in back and e["from"] != e["to"]]
    rank = {n: 0 for n in order}
    waiting = {n: 0 for n in order}
    for _, b in forward:
        waiting[b] += 1
    ready = [n for n in order if waiting[n] == 0]
    while ready:
        a = ready.pop(0)
        for x, b in forward:
            if x == a:
                rank[b] = max(rank[b], rank[a] + 1)
                waiting[b] -= 1
                if waiting[b] == 0:
                    ready.append(b)
    rows = [[] for _ in range(max(rank.values()) + 1)]
    for n in order:
        rows[rank[n]].append(n)
    before = {n: [a for a, b in forward if b == n] for n in order}
    for i in range(1, len(rows)):   # put each box near the boxes that point at it
        place = {n: k for k, n in enumerate(rows[i - 1])}
        key = {}
        for k, n in enumerate(rows[i]):
            near = [place[a] for a in before[n] if a in place]
            key[n] = sum(near) / len(near) if near else k
        rows[i].sort(key=key.get)
    return rows


def draw(direction, nodes, edges, prefix):
    sizes = {n: measure(nodes[n]) for n in nodes}
    rows = layers(nodes, edges)
    across_lr = direction in ("LR", "RL")
    along = (lambda n: sizes[n][0]) if across_lr else (lambda n: sizes[n][1])
    across = (lambda n: sizes[n][1]) if across_lr else (lambda n: sizes[n][0])
    widths = [sum(across(n) for n in row) + GAP_ACROSS * (len(row) - 1) for row in rows]
    widest = max(widths)
    centre = {}
    main = 0.0
    for row, width in zip(rows, widths):
        depth = max(along(n) for n in row)
        cross = (widest - width) / 2
        for n in row:
            centre[n] = [main + depth / 2, cross + across(n) / 2]
            cross += across(n) + GAP_ACROSS
        main += depth + GAP_ALONG
    total = main - GAP_ALONG
    if direction in ("BT", "RL"):
        for n in centre:
            centre[n][0] = total - centre[n][0]
    point = {n: ((c[0], c[1]) if across_lr else (c[1], c[0])) for n, c in centre.items()}
    width, height = (total, widest) if across_lr else (widest, total)
    arrow = prefix + "arrow"
    defs = tree("defs", {}, [tree("marker", {"id": arrow, "viewBox": "0 0 10 10", "refX": "9", "refY": "5",
                                             "markerWidth": "7", "markerHeight": "7", "orient": "auto-start-reverse"},
                                  [tree("path", {"d": "M0 0L10 5L0 10z", "class": "arrowhead"})])])
    lines, labels = [], []
    for e in edges:
        lines.append(edge_line(e, point, sizes, nodes, arrow))
        if e["label"]:
            labels.append(edge_label(e, point))
    boxes = [box_shape(nodes[n], point[n], sizes[n]) for n in nodes]
    view = f"{-MARGIN:g} {-MARGIN:g} {width + 2 * MARGIN:.0f} {height + 2 * MARGIN:.0f}"
    return tree("svg", {"viewBox": view, "width": f"{width + 2 * MARGIN:.0f}", "height": f"{height + 2 * MARGIN:.0f}"},
                [defs, tree("g", {}, lines), tree("g", {}, labels), tree("g", {}, boxes)])


def tree(tag, attrs, children=()):
    return {"tag": tag, "attrs": attrs, "children": list(children)}


def num(value):
    return f"{value:.1f}".rstrip("0").rstrip(".")


def edge_to_border(box, centre, size, dx, dy):
    """How far along (dx, dy) the border of the box is, from its centre (a fraction of the vector)."""
    half_w, half_h = size[0] / 2, size[1] / 2
    if box["shape"] == "diamond":
        return 1 / (abs(dx) / half_w + abs(dy) / half_h)
    if box["shape"] == "circle":
        return 1 / math.hypot(dx / half_w, dy / half_h)
    return min(half_w / abs(dx) if dx else math.inf, half_h / abs(dy) if dy else math.inf)


def edge_line(e, point, sizes, nodes, arrow):
    style = "line" + (" dashed" if e["dashed"] else "") + (" thick" if e["thick"] else "")
    attrs = {"class": style}
    if e["arrow"]:
        attrs["marker-end"] = f"url(#{arrow})"
    (ax, ay), (bx, by) = point[e["from"]], point[e["to"]]
    if e["from"] == e["to"]:   # a loop on one box: a small arc on its right side
        right = ax + sizes[e["from"]][0] / 2
        attrs["d"] = (f"M{num(right)} {num(ay - 6)} C{num(right + 36)} {num(ay - 32)} "
                      f"{num(right + 36)} {num(ay + 32)} {num(right)} {num(ay + 6)}")
        return tree("path", attrs, [])
    dx, dy = bx - ax, by - ay
    start = edge_to_border(nodes[e["from"]], (ax, ay), sizes[e["from"]], dx, dy)
    end = 1 - edge_to_border(nodes[e["to"]], (bx, by), sizes[e["to"]], dx, dy)
    attrs.update({"x1": num(ax + dx * start), "y1": num(ay + dy * start),
                  "x2": num(ax + dx * end), "y2": num(ay + dy * end)})
    return tree("line", attrs, [])


def edge_label(e, point):
    (ax, ay), (bx, by) = point[e["from"]], point[e["to"]]
    x, y = (ax + bx) / 2, (ay + by) / 2
    width = len(e["label"]) * CHAR_W * 0.9 + 10
    return tree("g", {}, [
        tree("rect", {"class": "paper", "x": num(x - width / 2), "y": num(y - 10), "width": num(width),
                      "height": "20", "rx": "4"}, []),
        tree("text", {"class": "small muted", "x": num(x), "y": num(y), "text-anchor": "middle",
                      "dominant-baseline": "central"}, [e["label"]])])


def box_shape(box, centre, size):
    (x, y), (w, h) = centre, size
    role = box["role"]
    if box["shape"] == "diamond":
        shape = tree("polygon", {"class": role, "points": f"{num(x)},{num(y - h / 2)} {num(x + w / 2)},{num(y)} "
                                                          f"{num(x)},{num(y + h / 2)} {num(x - w / 2)},{num(y)}"}, [])
    elif box["shape"] == "circle":
        shape = tree("ellipse", {"class": role, "cx": num(x), "cy": num(y), "rx": num(w / 2), "ry": num(h / 2)}, [])
    else:
        shape = tree("rect", {"class": role, "x": num(x - w / 2), "y": num(y - h / 2), "width": num(w),
                              "height": num(h), "rx": "14" if box["shape"] == "round" else "6"}, [])
    lines = lines_of(box["label"])
    first = y - (len(lines) - 1) * LINE_H / 2
    texts = [tree("text", {"x": num(x), "y": num(first + i * LINE_H), "text-anchor": "middle",
                           "dominant-baseline": "central"}, [line]) for i, line in enumerate(lines)]
    return tree("g", {}, [shape, *texts])
