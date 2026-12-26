# Diagrams on a review page

A diagram helps the leader understand a design at a glance. Draw it by hand as SVG first. Use Mermaid only for a graph with more than about 15 boxes, where a hand-drawn layout costs too much.

The server checks every drawing before it goes on the page. It refuses a drawing that breaks a rule below, and its message names the rule. Fix the drawing and publish again.

## The diagram block

A diagram is a block inside a section, like a paragraph. People comment on it like on any other block.

```json
{"id": "d-submit", "type": "diagram", "title": "How a submit wakes Claude",
 "caption": "The server writes one line to events.log. The wait command reads it.",
 "svg": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 560 140\">...</svg>"}
```

- `title` is required. It says what the drawing shows, and screen readers read it.
- `caption` is optional: one or two sentences under the drawing.
- Give exactly one of `svg` (a hand-drawn SVG) or `mermaid` (a Mermaid flowchart).

## Hand-drawn SVG: the style

**Colour by role.** Give each box the class of its role. The page gives each role its colours, in the light and in the dark theme. Do not give colours yourself: the server refuses `fill`, `stroke`, `style` and `<style>`.

| Class | Use it for | Example |
|---|---|---|
| `actor` | A person or a role | Leader, invited person |
| `service` | Code that we run | The review server, the page |
| `store` | Data at rest | `state.json`, `events.log`, a database |
| `external` | A system outside our control (dashed border) | GitHub, a browser |
| `accent` | The one thing the reader must see (ink blue) | The step that changed |
| `risk` | Something that can fail or do harm (red) | A time-out, today's red, a lost write |
| `box` | Anything neutral | A note, a group |

Other classes:

- `line` for an arrow or a connector, `dashed` for an optional or later step, `thick` for the main path.
- `arrowhead` for the path inside a `<marker>`.
- `paper` for a background behind a label that sits on a line.
- `muted` for secondary text, `strong` for bold text, `small` for 12 px text.

**Text uses the page's font.** Do not set `font-family`. Text is 14 px by default. Keep each label short: two to four words. Use `text-anchor="middle"` and `dominant-baseline="central"` to centre a label in a box.

**Keep all text inside the `viewBox`.** The page cuts off anything outside it, so a long label at the right edge loses its last words. A 14 px letter is about 8 px wide. For example, a 30-letter label needs about 240 px. If a label is too long, write it as two `<text>` lines, 18 px apart:

```xml
<text x="480" y="54" text-anchor="middle">Export job</text>
<text x="480" y="72" text-anchor="middle" class="muted small">times out after 30 s</text>
```

Or make the `viewBox` wider, up to 800.

**Size.** Give the `<svg>` a `viewBox`, for example `viewBox="0 0 640 360"`. The page shows it at that size, and shrinks it on a narrow screen. Keep it at most 800 wide.

**Layout.**

- Let the main flow go one way: left to right, or top to bottom.
- Line up the boxes on a grid. Leave at least 40 px between boxes.
- Make boxes of the same kind the same size.
- Use at most about 12 boxes. A larger graph is a Mermaid diagram, or two diagrams.
- One `accent` per diagram at most.
- Use `risk` only for risk. Red on this page always means risk; do not use it to make a box stand out.

**What the server allows.**

- Elements: `svg`, `g`, `title`, `desc`, `defs`, `marker`, `rect`, `circle`, `ellipse`, `line`, `polyline`, `polygon`, `path`, `text`, `tspan`.
- Attributes: geometry (`x`, `y`, `width`, `height`, `rx`, `cx`, `r`, `d`, `points`, `transform`, and the like), `viewBox`, `id`, `class`, `role`, `aria-label`, marker attributes, stroke width and dash, and text attributes (`text-anchor`, `dominant-baseline`, `font-size`, `font-weight`).
- `marker-end` (and `-start`, `-mid`) only as `url(#id)` of a marker in the same SVG.
- Not allowed: `script`, `style`, `foreignObject`, `a`, `image`, `use`, any `href`, any event handler such as `onclick`, any URL, a `DOCTYPE` or an `ENTITY`.

An example with an arrow:

```xml
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 560 120">
  <defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
    <path class="arrowhead" d="M0 0L10 5L0 10z"/></marker></defs>
  <rect class="actor" x="10" y="40" width="140" height="44" rx="6"/>
  <text x="80" y="62" text-anchor="middle" dominant-baseline="central">Leader</text>
  <line class="line thick" x1="150" y1="62" x2="210" y2="62" marker-end="url(#arrow)"/>
  <rect class="service" x="210" y="40" width="140" height="44" rx="6"/>
  <text x="280" y="62" text-anchor="middle" dominant-baseline="central">Review server</text>
  <line class="line" x1="350" y1="62" x2="410" y2="62" marker-end="url(#arrow)"/>
  <rect class="store" x="410" y="40" width="140" height="44" rx="6"/>
  <text x="480" y="62" text-anchor="middle" dominant-baseline="central">events.log</text>
</svg>
```

## Mermaid: only for large graphs

The server draws a Mermaid flowchart as SVG in the same style. It knows this part of Mermaid:

- The first line: `flowchart TD` (or `LR`, `TB`, `BT`, `RL`; `graph` works too).
- Boxes: `A[Label]`, `A(Label)`, `A([Label])`, `A[(Label)]`, `A((Label))`, `A{Label}`. A label in quotes may hold `]` or `)`: `A["List [all]"]`. `<br>` starts a new line in a label.
- Arrows: `-->`, `---`, `-.->` (dashed), `==>` (thick), with a label as `-->|label|` or `-- label -->`. One line can chain them: `A --> B --> C`.
- Roles: `A[Label]:::store`, or `class A,B store`. The roles are the classes in the table above. A box without a role is `box`.
- `%%` starts a comment. A `;` ends a statement, like a new line.

It refuses `subgraph`, `classDef`, `style`, `linkStyle`, `click` and other kinds of Mermaid diagram. Draw groups by hand as SVG.

On the page, each Mermaid diagram has an "Improve this diagram" button for the leader. It sends a chat message that names the diagram, and it wakes you. Answer it as in "Improve a diagram" in SKILL.md.

## Brief for a subagent that draws a large diagram

A large SVG is long markup. Draw it in a subagent, so the markup stays out of the main session. Give the subagent this brief, with the parts in angle brackets filled in:

> Draw one diagram as a hand-drawn SVG for a review page. Read the style rules in `<path to this file>` first and follow them exactly.
>
> - What it shows: `<one sentence>`.
> - The boxes, each with its role: `<for example: Leader (actor), Review server (service), events.log (store)>`.
> - The arrows, each with its label: `<for example: Leader -> Review server "submit">`.
> - The direction of the main flow: `<left to right | top to bottom>`.
> - `<For a redraw: the Mermaid source of the diagram, and what the leader found unclear.>`
>
> Write only the SVG to `<file path>`. Do not write anything else to it. Use only the elements, attributes and classes that the rules allow. Then reply with one line: the file path, and the number of boxes and arrows.

Then read the file and put its text in the `svg` field of the diagram block, or of a change that you propose.
