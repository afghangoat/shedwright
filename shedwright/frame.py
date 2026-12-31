"""Turns a spec into every physical piece of the shed.

World axes: x runs along the front wall, y from front to back, z up. The front wall's
outer framing face is y = 0 and the ground is z = 0.
"""
import math
from collections import defaultdict
from types import SimpleNamespace

from .geom import Member, clip, components, rect, region, split, subtract
from .spec import LADDER, SpecError, section

STEPS = ["Slabs and bearers", "Floor frame", "Floor deck", "Wall frames", "Roof frame",
         "Wall sheathing", "Roof deck and covering", "Battens", "Cladding", "Door, window and trim"]

PREFIX = {
    "slab": "SL", "bearer": "B", "rim joist": "RJ", "joist": "J", "floor deck": "FD",
    "bottom plate": "BP", "top plate": "TP", "stud": "S", "king stud": "K", "jack stud": "JS",
    "cripple": "C", "header": "H", "sill": "SI", "noggin": "N", "rafter": "R", "ridge": "RB",
    "tie": "T", "blocking": "BL", "sheathing": "SH", "roof deck": "RD", "covering": "RC", "flashing": "FL",
    "batten": "BT", "cladding": "CL", "fascia": "F", "barge": "BG", "trim": "TR", "lining": "L",
    "door board": "DB", "door ledge": "DL", "door brace": "DR", "window frame": "WF", "glass": "GL",
}

SLAB = 60           # concrete slab thickness
STOCK_MAX = 6000    # longest timber the cut list will buy
CLAD_MAX = 5400
PANEL = (2500, 1250)
BATTEN, BOARD, COVER = 20, 20, 135


def courses(total, step, least=150):
    """Sheet row widths covering `total`, never ending in a strip too narrow to fix."""
    out = [step] * int(total // step)
    rest = total - sum(out)
    if rest > 1:
        out.append(rest)
        if rest < least and len(out) > 1:
            out[-2:] = [step - (least - rest), least]
    return out


class Shed:
    def __init__(self, spec):
        self.spec = spec
        self.members = []
        self.walls = {}
        self._levels()
        self._floor()
        self._walls()
        self._roof()
        self._skin()
        self._openings()
        self._mark()

    def add(self, role, step, axis, parts, lo, hi, sec, **kw):
        m = Member(role, step, axis, parts, lo, hi, sec, **kw).finish()
        self.members.append(m)
        return m

    def role(self, *names):
        return [m for m in self.members if m.role in names]

    # --- levels and the roof line ---------------------------------------------------------
    def _levels(self):
        s = self.spec
        self.W, self.D = s["size"]["width"], s["size"]["depth"]
        self.t = section(s["walls"]["stud"])[1]
        self.bearer_b, self.bearer_h = section(s["floor"]["bearer"])
        self.z_bearer = SLAB
        self.z_joist = SLAB + self.bearer_h
        self.z_deck = self.z_joist + section(s["floor"]["joist"])[1]
        self.z0 = self.z_deck + s["floor"]["deck"]
        self.mono = s["roof"]["type"] == "mono"
        self.p = math.radians(s["roof"]["pitch"])
        self.tan, self.cos, self.sin = math.tan(self.p), math.cos(self.p), math.sin(self.p)
        self.rd = section(s["roof"]["rafter"])[1]
        self.ov = s["roof"]["overhang"]
        # Seat of the birdsmouth: full plate width unless that would cut away a third of the rafter.
        self.seat = min(self.t, math.floor(self.rd / 3 / self.sin / 5) * 5)
        self.z_back = self.z0 + s["size"]["wall_height"]
        self.z_front = self.z_back + (self.D - self.t) * self.tan if self.mono else self.z_back

    def under(self, y):
        """Height of the rafters' underside at depth y."""
        if self.mono:
            return self.z_front - (y - (self.t - self.seat)) * self.tan
        return self.z_back + (min(y, self.D - y) - self.seat) * self.tan

    def over(self, y):
        """Height of the rafters' top face, where the roof deck lies."""
        return self.under(y) + self.rd / self.cos

    def _centres(self, u0, u1, spacing, origin=0.0):
        inner = []
        c = origin + spacing
        while c < u1 - 75:
            if c > u0 + 75:
                inner.append(c)
            c += spacing
        return [u0 + 22.5] + inner + [u1 - 22.5]

    # --- floor ------------------------------------------------------------------------------
    def _floor(self):
        f, W, D = self.spec["floor"], self.W, self.D
        n = math.ceil((W - 400) / f["paver_spacing"]) + 1
        self.slab_x = [200 + i * (W - 400) / (n - 1) for i in range(n)]
        k = f["bearers"]
        if (D - self.bearer_b) / (k - 1) < 400:
            raise SpecError(f"floor.bearers is {k}, so their 400 mm slabs would overlap; "
                            f"this depth has room for {int((D - self.bearer_b) // 400) + 1}")
        self.bearer_y = [self.bearer_b / 2 + i * (D - self.bearer_b) / (k - 1) for i in range(k)]
        for y in self.bearer_y:
            for x in self.slab_x:
                self.add("slab", 1, "z", [rect(x - 200, y - 200, x + 200, y + 200)], 0, SLAB,
                         "400x400x60", material="concrete")
            for a, b in split(0, W, STOCK_MAX, self.slab_x):
                h = self.bearer_b / 2
                self.add("bearer", 1, "x", [rect(y - h, self.z_bearer, y + h, self.z_joist)], a, b,
                         f["bearer"], along=True, material="treated")
        self.joist_x = self._centres(0, W, f["spacing"])
        for y in (0, D - 45):
            for a, b in split(0, W, STOCK_MAX, self.joist_x):
                self.add("rim joist", 2, "x", [rect(y, self.z_joist, y + 45, self.z_deck)], a, b,
                         f["joist"], along=True)
        for x in self.joist_x:
            self.add("joist", 2, "y", [rect(x - 22.5, self.z_joist, x + 22.5, self.z_deck)], 45, D - 45,
                     f["joist"], along=True)
        y = 0
        for row, depth in enumerate(courses(D, PANEL[1])):
            y1 = y + depth
            for a, b in split(0, W, PANEL[0], self.joist_x, first=PANEL[1] + 10 if row % 2 else None):
                self.add("floor deck", 3, "z", [rect(a, y, b, y1)], self.z_deck, self.z0,
                         f"OSB {f['deck']}", material="osb")
            y = y1

    # --- wall frames ------------------------------------------------------------------------
    def _walls(self):
        W, D, t = self.W, self.D, self.t

        def outward(name):
            return {"front": lambda a, b: (-b, -a), "back": lambda a, b: (D + a, D + b),
                    "left": lambda a, b: (-b, -a), "right": lambda a, b: (W + a, W + b)}[name]

        for name in ("back", "left", "right", "front"):
            side = name in ("left", "right")
            w = SimpleNamespace(name=name, side=side, axis="x" if side else "y", layer=outward(name))
            w.u0, w.u1 = (t, D - t) if side else (0, W)
            w.breaks = (D / 2,) if side and not self.mono else ()
            if side:
                w.top, w.plate = self.under, 45 / self.cos
            else:
                height = self.z_front if name == "front" else self.z_back
                w.top, w.plate = (lambda u, h=height: h), 45
            w.openings = [SimpleNamespace(a=o["at"], b=o["at"] + o["width"], lo=self.z0 + o["sill"],
                                          hi=self.z0 + o["sill"] + o["height"], type=o["type"])
                          for o in self.spec["openings"] if o["wall"] == name]
            w.holes = [(o.a, o.b, o.lo, o.hi) for o in w.openings]
            self.walls[name] = w
            self._frame_wall(w)

    def _timber(self, w, role, parts, k0=None, k1=0.0, sec=None, angle=math.pi / 2, step=4):
        lo, hi = w.layer(-self.t if k0 is None else k0, k1)
        return self.add(role, step, w.axis, parts, lo, hi, sec or self.spec["walls"]["stud"],
                        angle=angle, wall=w.name)

    def _frame_wall(self, w):
        z0, stud = self.z0, self.spec["walls"]["stud"]
        head = section(self.spec["walls"]["header"])[1]
        under_plate = lambda u: w.top(u) - w.plate

        def vertical(role, a, b, lo, hi=None):
            if hi is None:
                parts = region(a, b, lo, 1e5, under_plate, breaks=w.breaks)
            else:
                parts = [rect(a, lo, b, hi)]
            return self._timber(w, role, parts)

        w.centres = self._centres(w.u0, w.u1, self.spec["walls"]["spacing"])
        if w.breaks:
            w.centres = [c for c in w.centres if abs(c - self.D / 2) >= 60] + [self.D / 2]
        w.centres.sort()

        plate = [(w.u0, w.u1)]
        for o in w.openings:
            if o.type == "door":
                plate = subtract(plate, o.a, o.b)
        for a, b in plate:
            for c, d in split(a, b, STOCK_MAX, w.centres):
                self._timber(w, "bottom plate", [rect(c, z0, d, z0 + 45)], angle=0)
        edges = [w.u0, *w.breaks, w.u1]
        for a, b in zip(edges, edges[1:]):
            for c, d in split(a, b, STOCK_MAX, w.centres):
                quad = [(c, w.top(c) - w.plate), (d, w.top(d) - w.plate), (d, w.top(d)), (c, w.top(c))]
                self._timber(w, "top plate", [quad], angle=math.atan2(w.top(d) - w.top(c), d - c))

        w.studs, w.backing = [], []
        for c in w.centres:
            a, b = c - 22.5, c + 22.5
            hit = next((o for o in w.openings if a < o.b + 90 - 0.01 and b > o.a - 90 + 0.01), None)
            if hit is None:
                vertical("stud", a, b, z0 + 45)
                w.studs.append(c)
                w.backing.append(c)
            elif a >= hit.a - 0.01 and b <= hit.b + 0.01:
                clear = hit.type == "door" or (a > hit.a + 45 and b < hit.b - 45)
                self._cripples(w, hit, a, b, head, vertical, under_plate, below=clear)
                if clear:
                    w.backing.append(c)
        for o in w.openings:
            low = min(under_plate(o.a - 45), under_plate(o.b + 45))
            if o.hi + head > low - 0.01:
                raise SpecError(
                    f"the {o.type} in the {w.name} wall needs its header top at {o.hi + head - z0:.0f} mm above the "
                    f"floor, but the wall plate is at {low - z0:.0f} mm; raise size.wall_height, lower the opening, "
                    f"or use a shallower walls.header")
            for a, b in ((o.a - 90, o.a - 45), (o.b + 45, o.b + 90)):
                vertical("king stud", a, b, z0 + 45)
            for a, b in ((o.a - 45, o.a), (o.b, o.b + 45)):
                vertical("jack stud", a, b, z0 + 45, o.hi)
                w.backing.append((a + b) / 2)
            for k in (0, 45):
                self._timber(w, "header", [rect(o.a - 45, o.hi, o.b + 45, o.hi + head)], -k - 45, -k,
                             self.spec["walls"]["header"], angle=0)
            for a in (o.a - 45, o.b):
                if low - (o.hi + head) > 20:
                    vertical("cripple", a, a + 45, o.hi + head)
            if o.type == "window":
                self._timber(w, "sill", [rect(o.a, o.lo - 45, o.b, o.lo)], angle=0)
                for a in (o.a, o.b - 45):
                    vertical("cripple", a, a + 45, z0 + 45, o.lo - 45)
        w.backing.sort()

        # Walls taller than one sheet get a row of noggins behind each horizontal joint.
        w.joints, z = [], self.z_joist + PANEL[0]
        tallest = max(w.top(u) for u in (w.u0, w.u1, *w.breaks)) + self.rd / self.cos
        i = 0 if w.axis == "y" else 1
        while z < tallest:
            w.joints.append(z)
            gaps = [(w.u0, w.u1)]
            for m in self.members:
                if m.wall == w.name and m.role in ("stud", "king stud", "jack stud", "cripple", "header") \
                        and m.box[0][2] < z + 22.5 and m.box[1][2] > z - 22.5:
                    gaps = subtract(gaps, m.box[0][i], m.box[1][i])
            for a, b in gaps:
                if b - a > 60 and min(under_plate(a), under_plate(b)) > z + 23 and not any(
                        a < o.b and b > o.a and o.lo - 45 < z + 22.5 and o.hi > z - 22.5 for o in w.openings):
                    self._timber(w, "noggin", [rect(a, z - 22.5, b, z + 22.5)], angle=0)
            z += PANEL[0]
    def _cripples(self, w, o, a, b, head, vertical, under_plate, below):
        if min(under_plate(a), under_plate(b)) - (o.hi + head) > 20:
            vertical("cripple", a, b, o.hi + head)
        if o.type == "window" and below:
            vertical("cripple", a, b, self.z0 + 45, o.lo - 45)

    # --- roof -------------------------------------------------------------------------------
    def _roof(self):
        roof, W, D, t, ov, s = self.spec["roof"], self.W, self.D, self.t, self.ov, self.seat
        self.rafter_x = self._centres(0, W, roof["spacing"])
        if not self.mono:
            # Leave room for the last tie between its rafter and the end wall.
            self.rafter_x = sorted({min(x, W - t - 67.5) for x in self.rafter_x[:-1]}) + [W - 22.5]

        def slices(cuts, seats):
            parts = []
            for a, b in zip(cuts, cuts[1:]):
                seat = next((z for lo, hi, z in seats if a >= lo - 0.01 and b <= hi + 0.01), None)
                lo_a, lo_b = (seat, seat) if seat is not None else (self.under(a), self.under(b))
                parts.append([(a, lo_a), (b, lo_b), (b, self.over(b)), (a, self.over(a))])
            return parts

        back_seat = (D - s, D, self.z_back)
        if self.mono:
            front_seat = (t - s, t, self.z_front)
            shapes = [(slices([-ov, t - s, t, D - s, D, D + ov], [front_seat, back_seat]), -self.p)]
        else:
            front_seat = (0, s, self.z_back)
            shapes = [(slices([-ov, 0, s, D / 2 - 22.5], [front_seat]), self.p),
                      (slices([D / 2 + 22.5, D - s, D, D + ov], [back_seat]), -self.p)]
        for x in self.rafter_x:
            for parts, angle in shapes:
                self.add("rafter", 5, "x", parts, x - 22.5, x + 22.5, roof["rafter"], angle=angle)

        self.tie_x = []
        if not self.mono:
            lo, hi = self.under(D / 2), self.over(D / 2 - 22.5)
            sec = next((x for x in LADDER if section(x)[1] >= hi - lo), None)
            if sec is None:
                raise SpecError("the ridge board would be deeper than 220 mm; use a shallower roof.rafter")
            for a, b in split(0, W, STOCK_MAX, self.rafter_x):
                self.add("ridge", 5, "x", [rect(D / 2 - 22.5, lo, D / 2 + 22.5, hi)], a, b, sec, along=True)
            depth = section(roof["tie"])[1]
            for x in self.rafter_x[1:-1]:
                self.tie_x.append(x)
                parts = region(0, D, self.z_back, self.z_back + depth, lambda y: self.over(y) - 2, breaks=(D / 2,))
                self.add("tie", 5, "x", parts, x + 22.5, x + 67.5, roof["tie"])

        # Blocking closes the eaves between rafters and leaves a 20 mm vent under the deck.
        for y0, y1, z in ((0, 45, self.z_front), (D - 45, D, self.z_back)):
            top = min(self.over(y0) - 20, self.over(y1) - 20, z + self.rd)
            for a, b in zip(self.rafter_x, self.rafter_x[1:]):
                a = a + 22.5 + (45 if a in self.tie_x else 0)
                if b - 22.5 - a > 20:
                    self.add("blocking", 5, "x", [rect(y0, z, y1, top)], a, b - 22.5, roof["rafter"], along=True)

    # --- sheathing, roof covering, battens and cladding ------------------------------------
    def _skin(self):
        W, D, ov = self.W, self.D, self.ov
        sh = self.spec["walls"]["sheathing"]
        self.k1, self.k2, self.k3 = sh, sh + BATTEN, sh + BATTEN + BOARD
        self.k4 = self.k3 + BOARD
        z_low = self.z_joist

        for w in self.walls.values():
            def skin_top(k0, k1, w=w):
                if w.side:
                    return lambda u: self.over(u) - 0.5
                ys = w.layer(k0, k1)
                h = min(w.top(0), *(self.under(y) for y in ys))
                return lambda u: h

            a0, a1 = (-sh, D + sh) if w.side else (0, W)
            top = skin_top(0, sh)
            tallest = max(top(u) for u in (a0, a1, *w.breaks))
            levels = [z_low, *(z for z in w.joints if z < tallest - 1), tallest]
            rows = list(zip(levels, levels[1:]))
            lo, hi = w.layer(0, sh)
            for a, b in split(a0, a1, PANEL[1], w.backing):
                for z, z1 in rows:
                    for piece in components(region(a, b, z, z1, top, w.holes, w.breaks)):
                        self.add("sheathing", 6, w.axis, piece, lo, hi, f"OSB {sh}", material="osb",
                                 wall=w.name, angle=math.pi / 2)

            lo, hi = w.layer(self.k1, self.k2)
            top = skin_top(self.k1, self.k2)
            spots = [c - 22.5 for c in w.backing if w.u0 + 80 < c < w.u1 - 80]
            ends = (-sh, D + sh - 45) if w.side else (-sh, W + sh - 45)
            for a in [ends[0], *spots, ends[1]]:
                for piece in components(region(a, a + 45, z_low, 1e5, top, w.holes, w.breaks)):
                    if max(p[1] for q in piece for p in q) - min(p[1] for q in piece for p in q) > 60:
                        self.add("batten", 8, w.axis, piece, lo, hi, "20x45", wall=w.name, angle=math.pi / 2)

            lo, hi = w.layer(self.k2, self.k3)
            top = skin_top(self.k2, self.k3)
            a0, a1 = (-self.k2, D + self.k2) if w.side else (-self.k3, W + self.k3)
            tallest = max(top(u) for u in (a0, a1, *w.breaks))
            z, row = z_low, 0
            while z < tallest - 20:
                runs = split(a0, a1, CLAD_MAX, w.backing, first=CLAD_MAX / 2 if row % 2 and a1 - a0 > CLAD_MAX else None)
                for a, b in runs:
                    for piece in components(region(a, b, z, min(z + COVER, tallest), top, w.holes, w.breaks)):
                        ys = [p[1] for q in piece for p in q]
                        if max(ys) - min(ys) > 20:
                            self.add("cladding", 9, w.axis, piece, lo, hi, "20x145", material="cladding", wall=w.name)
                z, row = z + COVER, row + 1

        # Roof deck: long edges across the rafters, rows starting at the eaves, joints staggered.
        thick = self.spec["roof"]["deck"] / self.cos
        side = self.k4 + 3
        lo, hi = -ov - 25, D + ov + 25
        run = (PANEL[1] - self.spec["roof"]["deck"] * self.tan) * self.cos
        slopes = [(hi, lo, -1)] if self.mono else [(lo, D / 2, 1), (hi, D / 2, -1)]
        for start, stop, d in slopes:
            y = start
            for row, depth in enumerate(courses(abs(stop - start), run)):
                y1 = y + d * depth
                a, b = min(y, y1), max(y, y1)
                quad = [(a, self.over(a)), (b, self.over(b)), (b, self.over(b) + thick), (a, self.over(a) + thick)]
                for c, e in split(-side, W + side, PANEL[0], self.rafter_x, first=PANEL[1] if row % 2 else None):
                    self.add("roof deck", 7, "x", [quad], c, e, f"OSB {self.spec['roof']['deck']}",
                             material="osb", along=True, angle=-d * self.p if self.mono else d * self.p)
                y = y1
            a, b = min(start, stop), max(start, stop)
            a, b = a - (10 if a == lo else 0), b + (10 if b == hi else 0)
            base = lambda y: self.over(y) + thick
            quad = [(a, base(a)), (b, base(b)), (b, base(b) + 5), (a, base(a) + 5)]
            n = math.ceil((W + 2 * side + 20) / 520)
            step = (W + 2 * side + 20) / n
            for i in range(n):
                x = -side - 10 + i * step
                self.add("covering", 7, "x", [quad], x, x + step, "steel sheet", material="steel",
                         angle=math.atan2(quad[1][1] - quad[0][1], quad[1][0] - quad[0][0]))

        # Folded steel edging hides the deck edge under the sheets' overhang.
        for x0, x1 in ((-side - 2, -side), (W + side, W + side + 2)):
            for start, stop, _ in slopes:
                a, b = min(start, stop), max(start, stop)
                quad = [(a, self.over(a) - 8), (b, self.over(b) - 8), (b, self.over(b) + thick), (a, self.over(a) + thick)]
                self.add("flashing", 7, "x", [quad], x0, x1, "steel edge", material="steel",
                         angle=math.atan2(self.over(b) - self.over(a), b - a))
        for y0, y1 in ((lo - 2, lo), (hi, hi + 2)):
            z = min(self.over(y0), self.over(y1))
            self.add("flashing", 7, "x", [rect(y0, z - 8, y1, z + thick - 0.5)], -side, W + side, "steel edge",
                     material="steel", along=True)

        # Fascia across the rafter tails, barge boards down the sides, trims on the corners.
        deep = "20x145" if self.rd <= 145 else "20x195"
        fd = section(deep)[1]
        for y0, y1 in ((-ov - 20, -ov), (D + ov, D + ov + 20)):
            top = min(self.over(y0), self.over(y1))
            for a, b in split(-self.k3, W + self.k3, STOCK_MAX, self.rafter_x):
                self.add("fascia", 10, "x", [rect(y0, top - fd, y1, top)], a, b, deep, along=True, material="trim")
        drop = 145 / self.cos
        ends = [-ov - 20, D + ov + 20] if self.mono else [-ov - 20, D / 2, D + ov + 20]
        for x0, x1 in ((-self.k4, -self.k3), (W + self.k3, W + self.k4)):
            for a, b in zip(ends, ends[1:]):
                top = lambda y: self.over(y)
                quad = [(a, top(a) - drop), (b, top(b) - drop), (b, top(b)), (a, top(a))]
                self.add("barge", 10, "x", [quad], x0, x1, "20x145", material="trim",
                         angle=math.atan2(top(b) - top(a), b - a))
        for w in self.walls.values():
            lo, hi = w.layer(self.k3, self.k4)
            spans = ((-self.k3, 18), (D - 18, D + self.k3)) if w.side else ((-self.k4, -2), (W + 2, W + self.k4))
            for a, b in spans:
                ys = (a, b) if w.side else (lo, hi)
                top = min(self.over(y) - drop for y in ys)
                self.add("trim", 10, w.axis, [rect(a, z_low, b, top)], lo, hi, "20x70", material="trim",
                         angle=math.pi / 2, wall=w.name)

    # --- doors and windows --------------------------------------------------------------------
    def _openings(self):
        for w in self.walls.values():
            for o in w.openings:
                self._opening(w, o)

    def _opening(self, w, o):
        def put(role, parts, k0, k1, sec, angle=0.0, material="trim"):
            lo, hi = w.layer(k0, k1)
            return self.add(role, 10, w.axis, parts, lo, hi, sec, angle=angle, material=material, wall=w.name)

        up, a, b, lo, hi = math.pi / 2, o.a, o.b, o.lo, o.hi
        window = o.type == "window"
        inner = lo + 20 if window else lo
        reach = self.k3 - 145
        put("lining", [rect(a, hi - 20, b, hi)], reach, self.k3, "20x145")
        if window:
            put("lining", [rect(a, lo, b, lo + 20)], reach, self.k3, "20x145")
        for x in (a, b - 20):
            put("lining", [rect(x, inner, x + 20, hi - 20)], reach, self.k3, "20x145", up)
        for x in (a - 70, b):
            put("trim", [rect(x, lo, x + 70, hi)], self.k3, self.k4, "20x70", up)
        put("trim", [rect(a - 70, hi, b + 70, hi + 70)], self.k3, self.k4, "20x70")
        a, b, hi = a + 20, b - 20, hi - 20
        if window:
            put("trim", [rect(o.a - 70, lo - 70, o.b + 70, lo)], self.k3, self.k4, "20x70")
            lo = inner
            f = 45
            for z in (lo, hi - f):
                put("window frame", [rect(a, z, b, z + f)], 0, 45, "45x45", material="window")
            mid = (a + b) / 2
            for x in (a, mid - f / 2, b - f):
                put("window frame", [rect(x, lo + f, x + f, hi - f)], 0, 45, "45x45", up, "window")
            for x0, x1 in ((a + f, mid - f / 2), (mid + f / 2, b - f)):
                put("glass", [rect(x0, lo + f, x1, hi - f)], 18, 26, "glass", material="glass")
            return
        lo, b, hi = lo + 8, b - 4, hi - 4
        n = math.ceil((b - a) / COVER)
        each = (b - a) / n
        for i in range(n):
            put("door board", [rect(a + i * each, lo, a + (i + 1) * each, hi)], self.k2, self.k3, "20x145", up, "door")
        levels = [lo + 150, (lo + hi) / 2 - 47.5, hi - 245]
        for z in levels:
            put("door ledge", [rect(a, z, b, z + 95)], self.k1, self.k2, "20x95", material="door")
        for z, z1 in ((levels[0] + 95, levels[1]), (levels[1] + 95, levels[2])):
            # A 95 mm brace rising away from the hinges, trimmed to the ledges.
            angle = math.atan2(z1 - z, b - a)
            for _ in range(20):
                angle = math.atan2(z1 - z, b - a - 95 / math.sin(angle))
            half = 95 / math.sin(angle)
            quad = clip(clip([(a, z), (a + half, z), (b, z1), (b - half, z1)], b, 0, 1, 0), a, 0, -1, 0)
            put("door brace", [quad], self.k1, self.k2, "20x95", angle, "door")

    # --- marks --------------------------------------------------------------------------------
    def _mark(self):
        groups, serial = {}, defaultdict(int)
        for m in self.members:
            pts = [p for q in m.parts for p in q]
            a, b = min(p[0] for p in pts), min(p[1] for p in pts)
            shape = tuple(sorted(tuple(sorted((round(p[0] - a), round(p[1] - b)) for p in q)) for q in m.parts))
            key = (m.role, m.section, round(m.hi - m.lo), shape)
            if key not in groups:
                serial[m.role] += 1
                groups[key] = [f"{PREFIX[m.role]}{serial[m.role]}", 0]
            groups[key][1] += 1
            m.mark = groups[key][0]
            m.id = f"{m.mark}.{groups[key][1]}"


def build(spec):
    return Shed(spec)
