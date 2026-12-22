"""Generate the animated README header (light and dark SVG).

    uv run python docs/assets/make_header.py

The word is printed twice: orange is the legacy output, blue the dbt output. One letter is
still off after the first diff, goes round the repair loop, and the word turns solid when
the second diff is clean. Without animation, the SVG shows that finished state.
"""

from pathlib import Path

Point = tuple[float, float]
Keyframe = tuple[float, str]  # (seconds, css declarations)

LOOP = 14.0  # seconds
FIRST_DIFF, REPAIRED, RESET = 3.9, 8.1, 13.4
WIDTH, HEIGHT = 720, 316

THEMES = {
    "light": {
        "ink": "#1f2328",
        "muted": "#59636e",
        "line": "#c4ccd4",
        "bg": "#ffffff",
        "legacy": "#f26b21",
        "target": "#2a6fdb",
        "ok": "#1a7f37",
        "bad": "#d1242f",
        "blend": "multiply",
    },
    "dark": {
        "ink": "#f0f6fc",
        "muted": "#9198a1",
        "line": "#3d444d",
        "bg": "#0d1117",
        "legacy": "#ff8a3d",
        "target": "#4db8ff",
        "ok": "#3fb950",
        "bad": "#f85149",
        "blend": "screen",
    },
}

# letter, outline, width, gap to the next letter
LETTERS = [
    ("p", "M0 0H37a26 26 0 0 1 0 52H15V84H0ZM15 14V38H36a12 12 0 0 0 0-24Z", 63, 14),
    ("a", "M0 84 29 0H47L76 84H59.5L53.5 66H22.5L16.5 84ZM27.5 51H48.5L38 19.5Z", 76, 22),
    (
        "r",
        "M0 0H37a26 26 0 0 1 12 49L66 84H49L33 52H15V84H0ZM15 14V38H36a12 12 0 0 0 0-24Z",
        66,
        25,
    ),
    ("i", "M0 0H15V84H0Z", 15, 23),
    ("t", "M0 0H64V14H39.5V84H24.5V14H0Z", 64, 15),
    ("y", "M0 0H17L35 34 53 0H70L42.5 50V84H27.5V50Z", 70, 0),
]
ODD_LETTER = "r"  # the one the first attempt gets wrong

START, SERVER, CLAUDE = (62, 206), (322, 168), (214, 244)
DUCKDB, DIFF, DONE = (410, 244), (548, 206), (650, 206)

# Each route is a list of cubic segments; straight lines are cubics too.
Segment = tuple[Point, Point, Point, Point]


def _line(a: Point, b: Point) -> Segment:
    return (a, a, b, b)


def _bend(a: Point, b: Point) -> Segment:
    mid = (a[0] + b[0]) / 2
    return (a, (mid, a[1]), (mid, b[1]), b)


LEGACY_ROUTE = [_bend(START, (150, 168)), _line((150, 168), (460, 168)), _bend((460, 168), DIFF)]
DRAFT_ROUTE = [_bend(START, (150, 244)), _line((150, 244), CLAUDE)]
TARGET_ROUTE = [_line(CLAUDE, (460, 244)), _bend((460, 244), DIFF)]
REPAIR_ROUTE = [
    _line(DIFF, (548, 270)),
    ((548, 270), (548, 281), (543, 286), (532, 286)),
    _line((532, 286), (230, 286)),
    ((230, 286), (219, 286), (214, 281), (214, 270)),
    _line((214, 270), CLAUDE),
]
DONE_ROUTE = [_line(DIFF, DONE)]


def path_d(route: list[Segment]) -> str:
    """SVG path data for a route."""
    parts = [f"M{route[0][0][0]:g} {route[0][0][1]:g}"]
    parts += ["C" + " ".join(f"{x:g} {y:g}" for x, y in seg[1:]) for seg in route]
    return "".join(parts)


def _cubic(seg: Segment, t: float) -> Point:
    u = 1 - t
    w = (u**3, 3 * u * u * t, 3 * u * t * t, t**3)
    x = sum(k * p[0] for k, p in zip(w, seg, strict=True))
    y = sum(k * p[1] for k, p in zip(w, seg, strict=True))
    return x, y


def travel(route: list[Segment], begin: float, end: float, steps: int = 24) -> list[Keyframe]:
    """Keyframes moving a dot along a route by distance, easing in and out."""
    pts = [_cubic(seg, i / 40) for seg in route for i in range(41)]
    dist = [0.0]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:], strict=False):
        dist.append(dist[-1] + ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5)
    frames = []
    for i in range(steps + 1):
        t = i / steps
        goal = dist[-1] * t * t * (3 - 2 * t)
        x, y = pts[min(range(len(pts)), key=lambda k: abs(dist[k] - goal))]
        frames.append((begin + t * (end - begin), f"transform:translate({x:.1f}px,{y:.1f}px)"))
    return frames


def keyframes(name: str, frames: list[Keyframe]) -> str:
    body = "".join(f"{100 * t / LOOP:.2f}%{{{css}}}" for t, css in frames)
    return f"@keyframes {name}{{{body}}}"


def visible(name: str, on: float, off: float, fade: float = 0.25) -> str:
    """Opacity 0, then 1 between `on` and `off`."""
    return keyframes(
        name,
        [
            (0, "opacity:0"),
            (on, "opacity:0"),
            (on + fade, "opacity:1"),
            (off, "opacity:1"),
            (min(off + fade, LOOP), "opacity:0"),
            (LOOP, "opacity:0"),
        ],
    )


def slide(name: str, lock: float, near: str) -> str:
    """The dbt copy of a letter: off register, then onto the legacy copy at `lock`."""
    off, on = "transform:translate(9px,-7px)", "transform:translate(0,0)"
    ease = ";animation-timing-function:cubic-bezier(.2,.9,.25,1)"
    frames = [(0, off), (FIRST_DIFF, off + ease)]
    if near:
        frames += [(FIRST_DIFF + 0.5, near), (lock, near + ease)]
    frames += [(lock + 0.5, on), (RESET, on), (LOOP, off)]
    return keyframes(name, frames)


def styles(c: dict[str, str]) -> str:
    static = f"""
text{{font:600 15px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
fill:{c["muted"]};text-anchor:middle}}
.wire{{fill:none;stroke:{c["line"]};stroke-width:2}}
.node{{fill:{c["bg"]};stroke:{c["muted"]};stroke-width:2}}
.print{{isolation:isolate}}
.legacy{{fill:{c["legacy"]}}}
.target{{fill:{c["target"]};mix-blend-mode:{c["blend"]}}}
.ink{{fill:{c["ink"]}}}
.dot,.miss{{opacity:0}}
.miss{{fill:{c["bg"]};stroke:{c["bad"]};stroke-width:3}}
.ok{{fill:{c["ok"]}}}
.tick{{fill:none;stroke:{c["bg"]};stroke-width:2.5;stroke-linecap:round;stroke-linejoin:round}}"""
    blue = [
        (0, f"transform:translate({START[0]}px,{START[1]}px)"),
        *travel(DRAFT_ROUTE, 0.5, 1.4),
        *travel(TARGET_ROUTE, 1.9, FIRST_DIFF),
        *travel(REPAIR_ROUTE, 4.8, 6.1),
        *travel(TARGET_ROUTE, 6.5, REPAIRED),
        (LOOP, f"transform:translate({DIFF[0]}px,{DIFF[1]}px)"),
    ]
    orange = [
        (0, f"transform:translate({START[0]}px,{START[1]}px)"),
        *travel(LEGACY_ROUTE, 0.5, 2.8),
        (LOOP, f"transform:translate({DIFF[0]}px,{DIFF[1]}px)"),
    ]
    green = [
        (0, f"transform:translate({DIFF[0]}px,{DIFF[1]}px)"),
        *travel(DONE_ROUTE, REPAIRED + 0.3, REPAIRED + 0.9),
        (LOOP, f"transform:translate({DONE[0]}px,{DONE[1]}px)"),
    ]
    frames = [
        slide("reg", FIRST_DIFF, ""),
        slide("reg-odd", REPAIRED, "transform:translate(5px,6px)"),
        visible("ink", FIRST_DIFF + 0.45, RESET),
        visible("ink-odd", REPAIRED + 0.45, RESET),
        keyframes("blue", blue),
        keyframes("orange", orange),
        keyframes("green", green),
        visible("blue-on", 0.1, REPAIRED + 0.1, 0.2),
        visible("orange-on", 0.1, REPAIRED + 0.1, 0.2),
        visible("green-on", REPAIRED + 0.1, REPAIRED + 0.9, 0.2),
        visible("miss", FIRST_DIFF, 4.9, 0.15),
        visible("done", REPAIRED + 0.85, RESET),
    ]

    def run(selector: str, *names: str, easing: str = "linear") -> str:
        value = ",".join(f"{n} {LOOP:g}s {easing} infinite" for n in names)
        return f"{selector}{{animation:{value}}}"

    rules = [
        run(".target", "reg"),
        run(".target.odd", "reg-odd"),
        run(".ink", "ink"),
        run(".ink.odd", "ink-odd"),
        run(".dot.b", "blue", "blue-on"),
        run(".dot.o", "orange", "orange-on"),
        run(".dot.g", "green", "green-on"),
        run(".miss", "miss"),
        run(".done", "done"),
    ]
    motion = "\n".join(rules)
    return (
        static
        + "\n"
        + "\n".join(frames)
        + f"\n@media (prefers-reduced-motion:no-preference){{\n{motion}\n}}\n"
    )


def wordmark() -> str:
    total = sum(width + gap for _, _, width, gap in LETTERS)
    x = (WIDTH - total) / 2
    out = []
    for name, d, width, gap in LETTERS:
        odd = " odd" if name == ODD_LETTER else ""
        copies = "".join(
            f'<path class="{layer}{odd}" fill-rule="evenodd" d="{d}"/>'
            for layer in ("legacy", "target", "ink")
        )
        out.append(f'<g class="print" transform="translate({x:g} 22)">{copies}</g>')
        x += width + gap
    return "\n".join(out)


def _arrow(x: float, y: float, turn: int = 0) -> str:
    return (
        f'<path class="wire" d="M-4-5 2 0-4 5" transform="translate({x:g} {y:g}) rotate({turn})"/>'
    )


def pipeline(c: dict[str, str]) -> str:
    wires = [LEGACY_ROUTE, DRAFT_ROUTE, TARGET_ROUTE, DONE_ROUTE]
    out = [f'<path class="wire" d="{path_d(r)}"/>' for r in wires]
    out.append(f'<path class="wire" stroke-dasharray="3 5" d="{path_d(REPAIR_ROUTE)}"/>')
    out += [_arrow(240, 168), _arrow(318, 244), _arrow(604, 206), _arrow(380, 286, 180)]
    nodes = [START, SERVER, CLAUDE, DUCKDB, DIFF]
    out += [f'<circle class="node" cx="{x}" cy="{y}" r="8"/>' for x, y in nodes]
    out.append(f'<circle class="node" cx="{DONE[0]}" cy="{DONE[1]}" r="11"/>')
    labels = [
        (START, -20, "T-SQL"),
        (SERVER, -18, "SQL Server"),
        (CLAUDE, -18, "Claude"),
        (DUCKDB, -18, "dbt + DuckDB"),
        (DIFF, -20, "diff"),
        ((380, 286), 22, "repair"),
    ]
    out += [f'<text x="{p[0]}" y="{p[1] + dy}">{t}</text>' for p, dy, t in labels]
    x, y = DONE
    out.append(f'<text x="{x}" y="{y - 20}">VERIFIED</text>')
    out.append(f'<circle class="miss" cx="{DIFF[0]}" cy="{DIFF[1]}" r="11"/>')
    for cls, colour in (("o", "legacy"), ("b", "target"), ("g", "ok")):
        out.append(f'<circle class="dot {cls}" r="6" fill="{c[colour]}"/>')
    out.append(
        f'<g class="done"><circle class="ok" cx="{x}" cy="{y}" r="12"/>'
        f'<path class="tick" d="M{x - 5} {y}l3.5 4 6.5-7.5"/>'
        f'<text x="{x}" y="{y - 20}" style="fill:{c["ok"]}">VERIFIED</text></g>'
    )
    return "\n".join(out)


def render(theme: str) -> str:
    c = THEMES[theme]
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" '
        f'aria-label="Parity">\n<style>{styles(c)}</style>\n{wordmark()}\n{pipeline(c)}\n</svg>\n'
    )


if __name__ == "__main__":
    for theme in THEMES:
        out = Path(__file__).with_name(f"header-{theme}.svg")
        out.write_text(render(theme))
        print(out.name, out.stat().st_size, "bytes")
