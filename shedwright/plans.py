"""Printable A3 plan set as one HTML file with inline SVG. All drawing coordinates are paper mm."""
import base64
import math
from html import escape
from pathlib import Path

from .frame import STEPS
from .geom import PLANES

INK, MUTED, RULE = "#211d18", "#776f64", "#cfc7ba"
FILL = {"timber": "#ecd3a8", "treated": "#c3cfa6", "concrete": "#d9d7d2", "osb": "#f0e2c0", "trim": "#ddd3c4",
        "cladding": "#e2bf92", "steel": "#c6cdd2", "door": "#e2bf92", "window": "#fff", "glass": "#dcebf0"}
DARK = {"header": "#d99f5b", "king stud": "#e3b673", "jack stud": "#e3b673", "rafter": "#e0ae69", "ridge": "#d99f5b"}

CSS = """
@page { size: A3 landscape; margin: 0 }
* { box-sizing: border-box }
body { margin: 0; background: #8d877d; font: 3.4mm/1.45 "Segoe UI", system-ui, sans-serif; color: #211d18 }
.sheet { width: 420mm; height: 296.5mm; background: #fff; margin: 8mm auto; padding: 12mm 14mm 24mm; position: relative;
  page-break-after: always; overflow: hidden }
@media print { body { background: #fff } .sheet { margin: 0 } }
h1 { font-size: 15mm; line-height: 1.05; margin: 0 0 4mm; font-weight: 650; letter-spacing: -.02em }
h2 { font-size: 6mm; margin: 0 0 4mm; font-weight: 650 }
h3 { font-size: 4mm; margin: 0 0 2mm; font-weight: 650 }
.foot { position: absolute; left: 14mm; right: 14mm; bottom: 8mm; border-top: .35mm solid #211d18; padding-top: 2mm;
  display: flex; justify-content: space-between; font-size: 3mm; color: #776f64 }
.foot b { color: #211d18 }
table { border-collapse: collapse; width: 100%; font-size: 3mm; break-inside: avoid }
td, th { text-align: left; padding: .75mm 2mm .75mm 0; border-bottom: .15mm solid #cfc7ba; vertical-align: top }
th { font-weight: 600; color: #776f64 }
.n { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap }
.cols { column-gap: 9mm; column-fill: auto; height: 240mm }
.grid { display: grid; gap: 8mm }
.pass { color: #2f6b3c } .fail { color: #b3261e; font-weight: 650 } .warn { color: #8a5a00; font-weight: 600 }
svg { display: block; font-family: "Segoe UI", system-ui, sans-serif }
"""


def f(x):
    return f"{x:.2f}".rstrip("0").rstrip(".")


class View:
    """An SVG window onto the model: world mm in, paper mm out."""

    def __init__(self, w, h, box, pad=(16, 10, 10, 16)):
        self.w, self.h, self.out = w, h, []
        (x0, y0), (x1, y1) = box
        left, top, right, bottom = pad
        self.k = min((w - left - right) / (x1 - x0), (h - top - bottom) / (y1 - y0))
        self.ox = left + (w - left - right - self.k * (x1 - x0)) / 2 - x0 * self.k
        self.oy = top + (h - top - bottom - self.k * (y1 - y0)) / 2 + y1 * self.k

    def at(self, x, y):
        return self.ox + x * self.k, self.oy - y * self.k

    def poly(self, pts, fill, stroke=INK, width=.18, extra=""):
        d = " ".join(f"{f(a)},{f(b)}" for a, b in (self.at(*p) for p in pts))
        self.out.append(f'<polygon points="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{width}" {extra}/>')

    def line(self, x0, y0, x1, y1, width=.18, stroke=INK, dash=""):
        self.out.append(f'<line x1="{f(x0)}" y1="{f(y0)}" x2="{f(x1)}" y2="{f(y1)}" stroke="{stroke}" '
                        f'stroke-width="{width}"{f" stroke-dasharray={chr(34)}{dash}{chr(34)}" if dash else ""}/>')

    def text(self, x, y, s, size=2.6, anchor="middle", turn=0, fill=INK, halo=False):
        spin = f' transform="rotate({turn} {f(x)} {f(y)})"' if turn else ""
        edge = ' paint-order="stroke" stroke="#fff" stroke-width=".9"' if halo else ""
        self.out.append(f'<text x="{f(x)}" y="{f(y)}" font-size="{size}" text-anchor="{anchor}" fill="{fill}"{edge}{spin}>{escape(str(s))}</text>')

    def member(self, m, plane):
        """Draw a member seen square-on along `plane`'s normal axis."""
        fill = DARK.get(m.role, FILL.get(m.material, "#eee"))
        if m.axis == plane:
            if len(m.parts) > 1:
                for p in m.parts:
                    self.poly(p, fill, fill, .05)
                for a, b in m.outline():
                    self.line(*self.at(*a), *self.at(*b))
            else:
                self.poly(m.parts[0], fill)
        else:
            ia, ib = PLANES[plane]
            (a0, a1), (b0, b1) = ((m.box[0][i], m.box[1][i]) for i in (ia, ib))
            self.poly([(a0, b0), (a1, b0), (a1, b1), (a0, b1)], fill)

    def label(self, m, plane, size=2.3):
        ia, ib = PLANES[plane]
        a, b = (m.box[0][ia] + m.box[1][ia]) / 2, (m.box[0][ib] + m.box[1][ib]) / 2
        tall = m.box[1][ib] - m.box[0][ib] > m.box[1][ia] - m.box[0][ia]
        x, y = self.at(a, b)
        self.text(x + (size * .35 if tall else 0), y + (0 if tall else size * .35), m.mark, size, turn=-90 if tall else 0, halo=True)

    def run(self, marks, level, off, vertical=False):
        """A dimension string through world positions `marks`, `off` paper mm away from world `level`."""
        pts = sorted(set(round(m, 1) for m in marks))
        for a, b in zip(pts, pts[1:]):
            if vertical:
                x, ya = self.at(level, a)
                yb = self.at(level, b)[1]
                x += off
                self.line(x, ya, x, yb, .13)
                for y in (ya, yb):
                    self.line(x - 1, y + 1, x + 1, y - 1, .25)
                if abs(ya - yb) > 5:
                    self.text(x - .9, (ya + yb) / 2, f"{b - a:.0f}", 2.4, turn=-90)
            else:
                xa, y = self.at(a, level)
                xb = self.at(b, level)[0]
                y += off
                self.line(xa, y, xb, y, .13)
                for x in (xa, xb):
                    self.line(x - 1, y + 1, x + 1, y - 1, .25)
                if xb - xa > 5:
                    self.text((xa + xb) / 2, y - .9, f"{b - a:.0f}", 2.4)

    def svg(self):
        return f'<svg width="{self.w}mm" height="{self.h}mm" viewBox="0 0 {self.w} {self.h}">{"".join(self.out)}</svg>'


def bounds(ms, plane, grow=0):
    ia, ib = PLANES[plane]
    return ((min(m.box[0][ia] for m in ms) - grow, min(m.box[0][ib] for m in ms) - grow),
            (max(m.box[1][ia] for m in ms) + grow, max(m.box[1][ib] for m in ms) + grow))


def floor_plan(shed, w, h):
    ms = shed.role("slab", "bearer", "rim joist", "joist")
    v = View(w, h, bounds(ms, "z"), (22, 8, 10, 24))
    for m in ms:
        v.member(m, "z")
    for m in shed.role("bearer", "rim joist", "joist"):
        v.label(m, "z")
    low = -155
    v.run([0, *shed.joist_x, shed.W], low, 6)
    v.run([200, *shed.slab_x], low, 12)
    v.run([0, shed.W], low, 18)
    v.run([0, *shed.bearer_y, shed.D], -155, -5, True)
    v.run([0, shed.D], -155, -12, True)
    return v.svg()


def wall_frame(shed, name, w, h):
    wall = shed.walls[name]
    ms = [m for m in shed.members if m.wall == name and m.step == 4]
    v = View(w, h, bounds(ms, wall.axis), (24, 6, 12, 20))
    order = {"header": 2, "king stud": 1, "jack stud": 1}
    for m in sorted(ms, key=lambda m: order.get(m.role, 0)):
        v.member(m, wall.axis)
    seen = set()
    for m in ms:
        key = (m.mark, round(m.box[0][0]), round(m.box[0][1]) if wall.side else 0, round(m.box[0][2]))
        if key not in seen and not (m.role == "header" and m.box[0][1 if not wall.side else 0] != min(
                n.box[0][1 if not wall.side else 0] for n in ms if n.role == "header")):
            seen.add(key)
            v.label(m, wall.axis, 2.1)
    z0 = shed.z0
    v.run([wall.u0, *wall.studs, *[x for o in wall.openings for x in (o.a, o.b)], wall.u1], z0, 6)
    v.run([wall.u0, wall.u1], z0, 12)
    v.run([z0, wall.top(wall.u0)], wall.u0, -5, True)
    for o in wall.openings:
        v.run([z0, o.lo, o.hi], o.a + (o.b - o.a) * 0.3, 0, True)
    if wall.side:
        v.run([z0, wall.top(wall.u1)], wall.u1, 8, True)
    return v.svg()


def roof_plan(shed, w, h):
    ms = shed.role("rafter", "ridge", "blocking", "tie")
    v = View(w, h, bounds(ms, "z"), (22, 6, 10, 20))
    for m in sorted(ms, key=lambda m: m.role != "tie"):
        v.member(m, "z")
    for m in shed.role("rafter", "ridge", "tie"):
        v.label(m, "z")
    v.run([0, *shed.rafter_x, shed.W], -shed.ov, 6)
    v.run([0, shed.W], -shed.ov, 12)
    v.run([-shed.ov, 0, shed.D, shed.D + shed.ov], 0, -6, True)
    return v.svg()


def rafter_detail(shed, w, h):
    m = shed.role("rafter")[0]
    v = View(w, h, bounds([m], "x"), (12, 12, 12, 16))
    v.member(m, "x")
    low = m.box[0][2]
    seats = [shed.t - shed.seat, shed.t, shed.D - shed.seat, shed.D] if shed.mono else [0, shed.seat]
    v.run([m.box[0][1], *seats, m.box[1][1]], low, 7)
    v.run([m.box[0][1], m.box[1][1]], low, 13)
    x, y = v.at((m.box[0][1] + m.box[1][1]) / 2, m.box[1][2])
    cut = shed.seat * shed.tan
    v.text(x, 5, f"{m.mark}: {m.section}, cut from {m.length:.0f} mm. Pitch {shed.spec['roof']['pitch']} deg. "
                 f"Birdsmouth: {shed.seat:.0f} mm level seat, {cut:.0f} mm plumb heel.", 3)
    return v.svg()


def bar_chart(cuts, w=188):
    """Cutting diagrams, with identical bars drawn once."""
    out = []
    for name, bars in cuts.bars.items():
        kinds = {}
        for b in bars:
            key = (b["stock"], tuple((round(s), m) for s, m in b["cuts"]))
            kinds[key] = kinds.get(key, 0) + 1
        rows = []
        for (stock, items), n in sorted(kinds.items(), key=lambda k: -k[0][0]):
            k, x, svg = (w - 24) / 6000, 0, []
            for size, mark in items:
                svg.append(f'<rect x="{f(x * k)}" y=".4" width="{f(size * k)}" height="4.2" fill="#ecd3a8" stroke="{INK}" stroke-width=".15"/>')
                if size * k > 6:
                    text = f"{mark} {size}" if size * k > 15 else mark
                    svg.append(f'<text x="{f((x + size / 2) * k)}" y="3.4" font-size="2.2" text-anchor="middle">{text}</text>')
                x += size + 4
            svg.append(f'<rect x="0" y=".4" width="{f(stock * k)}" height="4.2" fill="none" stroke="{INK}" stroke-width=".25"/>')
            svg.append(f'<text x="{w - 22}" y="3.6" font-size="2.5" fill="{MUTED}">{n} x {stock / 1000:.1f} m</text>')
            rows.append(f'<svg width="{w}mm" height="5.2mm" viewBox="0 0 {w} 5.2">{"".join(svg)}</svg>')
        out.append((f"<h3>{name}</h3>", rows))
    return out


def sheet_chart(cuts, w=62):
    out = []
    for name, sheets in cuts.sheets.items():
        for i, s in enumerate(sheets):
            k, svg = w / 2500, []
            for x, y, a, b, mark in s["cuts"]:
                svg.append(f'<rect x="{f(x * k)}" y="{f(y * k)}" width="{f(a * k)}" height="{f(b * k)}" fill="#f0e2c0" stroke="{INK}" stroke-width=".15"/>')
                if min(a, b) * k > 3:
                    label = f"{mark} {a:.0f}x{b:.0f}" if a * k > 22 else mark
                    svg.append(f'<text x="{f((x + a / 2) * k)}" y="{f((y + b / 2) * k + .8)}" font-size="2.2" text-anchor="middle">{label}</text>')
            svg.append(f'<rect x=".1" y=".1" width="{w - .2}" height="{f(1250 * k - .2)}" fill="none" stroke="{INK}" stroke-width=".25"/>')
            out.append(f'<div><div style="font-size:2.6mm;color:{MUTED}">{name} mm, sheet {i + 1}</div>'
                       f'<svg width="{w}mm" height="{f(1250 * k)}mm" viewBox="0 0 {w} {f(1250 * k)}">{"".join(svg)}</svg></div>')
    return out


def table(head, rows, numeric=()):
    cls = lambda i: ' class="n"' if i in numeric else ""
    return ("<table><tr>" + "".join(f"<th{cls(i)}>{h}</th>" for i, h in enumerate(head)) + "</tr>"
            + "".join("<tr>" + "".join(f"<td{cls(i)}>{c}</td>" for i, c in enumerate(r)) + "</tr>" for r in rows) + "</table>")


def paginate(blocks, limit):
    """Split (height, html) blocks into pages of at most `limit` mm."""
    pages, used = [[]], 0
    for height, html in blocks:
        if used + height > limit and pages[-1]:
            pages.append([])
            used = 0
        pages[-1].append(html)
        used += height
    return pages


def make_plans(shed, checks, cuts, hero=None):
    spec, s = shed.spec, cuts.summary()
    pages = []
    add = lambda title, body: pages.append((title, body))
    top = max(m.box[1][2] for m in shed.role("covering"))
    fails = len(checks.failed)
    verdict = f'<span class="fail">{fails} checks fail: do not build this version</span>' if fails else \
        f'<span class="pass">All {sum(r["status"] == "pass" for r in checks.results)} buildability checks pass</span>'
    picture = ""
    if hero and Path(hero).exists():
        data = base64.b64encode(Path(hero).read_bytes()).decode()
        picture = f'<img alt="" src="data:image/png;base64,{data}" style="width:212mm;border-radius:2mm">'
    facts = [("Footprint", f"{shed.W / 1000:g} x {shed.D / 1000:g} m"), ("Height", f"{top / 1000:.2f} m"),
             ("Roof", f"{'Mono-pitch' if shed.mono else 'Gable'}, {spec['roof']['pitch']} deg"),
             ("Timber to buy", f"{s['timber_m']:.0f} m, {s['timber_waste'] * 100:.0f}% offcuts"),
             ("Sheets to buy", f"{s['sheets']}"), ("Weight", f"{sum(checks.weight.values()) * 1000 / 9.81 - checks.weight[1] * 1000 / 9.81:,.0f} kg above the bearers"),
             ("Materials", f"about {s['total']:,.0f} {s['currency']} at example prices")]
    quote = f'<p style="font-size:4.4mm;color:{MUTED};margin:0 0 8mm">"{escape(spec["prompt"])}"</p>' if spec["prompt"] else ""
    steps = []
    for i, title in enumerate(STEPS, 1):
        marks = {}
        for m in shed.members:
            if m.step == i:
                marks[m.role] = marks.get(m.role, 0) + 1
        steps.append((f"<b>{i}</b>", f"<b>{title}</b>", ", ".join(f"{n} {r}{'s' if n > 1 and not r.endswith('ing') and r != 'glass' else ''}" for r, n in marks.items())))
    loads = next(r for r in checks.results if r["id"] == "loads")
    if loads["status"] == "warn":
        verdict += f'<br><span class="warn">Not confirmed: {loads["detail"]}</span>'
    add("Overview", f'<div class="grid" style="grid-template-columns:1fr 212mm;align-items:start"><div><h1>{escape(spec["name"])}</h1>{quote}'
        f'<p style="font-size:4.2mm">{verdict}</p>{table(("", ""), facts)}'
        f'<p style="color:{MUTED};margin-top:6mm">Structural figures are a simplified pre-check for C24 timber. Have them reviewed, '
        f'and check your local rules on size, height and distance to boundaries before you build.</p></div><div>{picture}</div></div>'
        f'<h2 style="margin-top:8mm">Assembly order</h2>{table(("Step", "What", "Pieces"), steps)}')
    add("Foundation and floor frame", floor_plan(shed, 392, 245))
    for a, b, view in (("front", "back", "seen from the front"), ("left", "right", "front of the shed on the left")):
        add(f"{a.capitalize()} and {b} wall frames, {view}",
            f'<h3>{a.capitalize()} wall</h3>{wall_frame(shed, a, 392, 112)}<h3>{b.capitalize()} wall</h3>{wall_frame(shed, b, 392, 112)}')
    add("Roof frame", f'{roof_plan(shed, 392, 165)}{rafter_detail(shed, 392, 75)}')

    blocks, group = [], None
    rows = sorted(cuts.rows, key=lambda r: (r["stock"].startswith("OSB"), r["stock"], r["role"], -r["length"]))
    chunks = [rows[i:i + 40] for i in range(0, len(rows), 40)]
    tables = [table(("Mark", "Piece", "Stock", "Qty", "Length", "Width", "Note"),
                    [(f"<b>{r['mark']}</b>", r["role"], r["stock"], r["qty"], r["length"], r["width"], r["note"]) for r in c],
                    (3, 4, 5)) for c in chunks]
    for i in range(0, len(tables), 2):
        add("Cut list", f'<div class="grid" style="grid-template-columns:1fr 1fr">{"".join(f"<div>{t}</div>" for t in tables[i:i + 2])}</div>')
    blocks = []
    for title, rows in bar_chart(cuts):
        blocks.append((7 + 5.3, title + rows[0]))
        blocks += [(5.3, r) for r in rows[1:]]
    columns = paginate(blocks, 240)
    for i in range(0, len(columns), 2):
        add("Cutting diagrams: timber", '<div class="grid" style="grid-template-columns:1fr 1fr">'
            + "".join(f"<div>{''.join(c)}</div>" for c in columns[i:i + 2]) + "</div>")
    charts = sheet_chart(cuts)
    for i in range(0, len(charts), 36):
        add("Cutting diagrams: sheets", f'<div style="display:grid;grid-template-columns:repeat(6,62mm);gap:4mm 3.6mm">{"".join(charts[i:i + 36])}</div>')

    shop = table(("Item", "Qty", "", "Each", "Total"),
                 [(r["item"], r["qty"], r["unit"], f"{r['price']:.2f}", f"{r['total']:,.2f}") for r in cuts.shop]
                 + [("<b>Total</b>", "", "", "", f"<b>{s['total']:,.2f} {s['currency']}</b>")], (1, 3, 4))
    word = {"pass": "Pass", "fail": "FAIL", "warn": "Confirm"}
    done = table(("Check", "Result", ""), [(r["title"], f'<span class="{r["status"]}">{word[r["status"]]}</span>', r["detail"]) for r in checks.results])
    add("Shopping list and checks", f'<div class="grid" style="grid-template-columns:150mm 1fr"><div><h2>Shopping list</h2>{shop}'
        f'<p style="color:{MUTED}">{escape(cuts.prices["note"])}</p></div><div><h2>Checks</h2>{done}</div></div>')

    body = "".join(f'<section class="sheet">{html}<div class="foot"><span><b>{escape(spec["name"])}</b></span><span>{title}</span>'
                   f'<span>Dimensions in mm</span><span>Sheet {i} of {len(pages)}</span></div></section>'
                   for i, (title, html) in enumerate(pages, 1))
    return f'<!doctype html><html lang="en"><meta charset="utf-8"><title>{escape(spec["name"])}: plans</title><style>{CSS}</style>{body}</html>'
