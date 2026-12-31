"""Checks that decide whether a shed can be built.

Geometry checks are exact. Structural checks are a simplified pre-check in the style of
Eurocode 5 for C24 timber: good enough to catch an undersized rafter, not a substitute for
an engineer, and not a check against any local building code.
"""
import math
from collections import defaultdict

from .geom import boxes_touch, clash, contacts, hull, inside, subtract
from .spec import LADDER, section

# C24, N/mm2
FMK, FVK, FC0K, FC90K, E_MEAN, E_05 = 24.0, 4.0, 21.0, 2.5, 11000.0, 7400.0
GAMMA_M, KCR, KDEF, KSYS = 1.3, 0.67, 0.8, 1.1
KMOD_SHORT, KMOD_MEDIUM = 0.9, 0.8
DENSITY = {"timber": 420, "treated": 480, "osb": 620, "cladding": 550, "trim": 550, "door": 550,
           "window": 500, "glass": 2500, "steel": 1000, "concrete": 2300}
SCREW_KN = 0.9          # design shear of one 5x90 structural screw, timber to timber
NAIL_KN, NAIL_MM = 0.55, 150   # design shear of a 2.8x50 ring nail in OSB, and edge spacing
GROUND_KPA = 100
G9 = 9.81 / 1000

BEARS = {"bearer", "rim joist", "joist", "floor deck", "bottom plate", "top plate", "stud", "king stud",
         "jack stud", "cripple", "header", "sill", "rafter", "tie", "blocking"}
FRAMING = BEARS | {"noggin", "ridge"}


class Checks:
    def __init__(self, shed):
        self.shed, self.spec = shed, shed.spec
        self.results = []
        self.links = defaultdict(list)
        self.weight = {step: 0.0 for step in range(1, 11)}
        for m in shed.members:
            self.weight[m.step] += m.volume * 1e-9 * DENSITY[m.material] * G9
        self.geometry()
        self.structure()
        self.site()

    # --- reporting ----------------------------------------------------------------------------
    def report(self, key, title, ok, detail, ratio=None, fix=None, marks=(), warn=False, group="geometry"):
        status = "pass" if ok else ("warn" if warn else "fail")
        self.results.append({"id": key, "group": group, "title": title, "status": status, "detail": detail,
                             "ratio": None if ratio is None else round(ratio, 3),
                             "fix": fix if not ok else None, "members": sorted(set(marks))})

    @property
    def failed(self):
        return [r for r in self.results if r["status"] == "fail"]

    # --- geometry -----------------------------------------------------------------------------
    def geometry(self):
        shed, ms = self.shed, self.shed.members
        order = sorted(ms, key=lambda m: m.box[0][0])
        hits, self.pairs = [], len(ms) * (len(ms) - 1) // 2
        for i, a in enumerate(order):
            for b in order[i + 1:]:
                if b.box[0][0] > a.box[1][0] + 1:
                    break
                if not boxes_touch(a.box, b.box, 1.0):
                    continue
                depth = clash(a, b)
                if depth:
                    hits.append((depth, a, b))
                for n, size, patch in contacts(a, b):
                    self.links[a.id].append((b, n, size, patch))
                    self.links[b.id].append((a, (-n[0], -n[1], -n[2]), size, patch))
        hits.sort(key=lambda h: -h[0])
        self.report("clash", "No two pieces occupy the same space", not hits,
                    f"{self.pairs:,} pairs tested" if not hits else
                    "; ".join(f"{a.id} ({a.role}) and {b.id} ({b.role}) overlap by {d:.0f} mm" for d, a, b in hits[:5]),
                    marks=[m.mark for h in hits for m in h[1:]])

        loose = self._unsupported()
        self.report("support", "Every piece has a load path to the ground", not loose,
                    f"{len(ms)} pieces traced down to the slabs" if not loose else
                    f"{len(loose)} unsupported: " + ", ".join(f"{m.id} ({m.role})" for m in loose[:6]),
                    marks=[m.mark for m in loose])

        odd = []
        for m in ms:
            if m.section.startswith("OSB"):
                ok = min(m.length, m.width) <= 1250.5 and max(m.length, m.width) <= 2500.5
            elif m.section[0].isdigit() and m.role != "slab":
                b, h = section(m.section)
                ok = m.thick <= b + 0.6 and m.width <= h + 0.6 and m.length <= 6000.5
            else:
                ok = True
            if not ok:
                odd.append(m)
        self.report("stock", "Every piece can be cut from standard stock", not odd,
                    "all lengths, widths and sheets fit" if not odd else
                    ", ".join(f"{m.id} ({m.role}, {m.length:.0f}x{m.width:.0f} from {m.section})" for m in odd[:5]),
                    marks=[m.mark for m in odd])

        bad = self._floating_joints()
        self.report("joints", "Sheet joints land on framing", not bad,
                    "every sheet edge has timber behind it" if not bad else
                    "; ".join(f"{m.id} ({m.role}) edge at {u:.0f} mm" for m, u in bad[:5]),
                    marks=[m.mark for m, _ in bad])

        cut, limit = shed.seat * shed.sin, shed.rd / 3
        self.report("birdsmouth", "Birdsmouth leaves enough rafter", cut <= limit + 0.1 and shed.seat >= 35,
                    f"notch {cut:.0f} mm deep (limit {limit:.0f}), seat {shed.seat:.0f} mm (minimum 35)",
                    ratio=cut / limit, marks=[m.mark for m in shed.role("rafter")])
        clear = shed.z_joist
        self.report("clearance", "Timber walls stay clear of splashing rain", clear >= 150,
                    f"cladding starts {clear} mm above ground (minimum 150)", warn=True,
                    fix={"path": "floor.bearer", "value": "90x90", "why": "lifts the floor to 150 mm"})
        for o in self.spec["openings"]:
            if o["type"] == "door":
                height = o["height"] - 24
                self.report("headroom", f"Door headroom, {o['wall']} wall", height >= 1850,
                            f"{height} mm clear", warn=True)

    def _unsupported(self):
        ms = self.shed.members
        ok = {m.id for m in ms if m.role == "slab"}
        gable = not self.shed.mono
        pending = [m for m in ms if m.id not in ok]
        ridge_ok = False
        while True:
            if gable and not ridge_ok:
                # Opposed rafters prop each other through the ridge board, so they stand as a set.
                ridge_ok = all(self._rafter_pair(m, ok) for m in self.shed.role("rafter"))
                if ridge_ok:
                    ok |= {m.id for m in self.shed.role("rafter", "ridge")}
            done = [m for m in pending if m.id in ok or self._held(m, ok)]
            if not done:
                return pending
            ok |= {m.id for m in done}
            pending = [m for m in pending if m.id not in ok]

    def _rafter_pair(self, m, ok):
        links = self.links[m.id]
        return (any(o.role == "top plate" and o.id in ok and n[2] < -0.5 for o, n, _, _ in links)
                and any(o.role == "ridge" for o, _, _, _ in links))

    def _held(self, m, ok):
        links = [(o, n, patch) for o, n, _, patch in self.links[m.id] if o.id in ok]
        if m.role in BEARS:
            if m.role == "rafter" and not self.shed.mono:
                return False
            spots = [p[:2] for o, n, patch in links if n[2] < -0.5 for p in patch]
            return inside(m.centroid[:2], hull(spots))
        need = 2 if m.role in ("noggin", "fascia") or (m.role == "cladding" and m.length > 700) else 1
        return len({o.id for o, _, _ in links}) >= need

    def _floating_joints(self):
        bad = []
        lo, hi = min(m.box[0][0] for m in self.shed.role("roof deck")), max(m.box[1][0] for m in self.shed.role("roof deck"))
        for m in self.shed.role("sheathing", "floor deck", "roof deck"):
            i = 1 if m.axis == "x" and m.role == "sheathing" else 0      # direction the joints step along
            j = 2 if m.role == "sheathing" else 1                        # direction each joint runs
            backing = [[(min(p[k] for p in patch), max(p[k] for p in patch)) for k in (i, j)]
                       for o, _, _, patch in self.links[m.id] if o.role in FRAMING]
            for u in (m.box[0][i], m.box[1][i]):
                tol = 110 if m.role == "roof deck" and min(abs(u - lo), abs(u - hi)) < 1 else 25
                if m.role == "sheathing":
                    ends = [[p[1] for p in q if abs(p[0] - u) < 1] for q in m.parts]
                    edge = [(min(e), max(e)) for e in ends if len(e) > 1]
                else:
                    edge = [(m.box[0][j], m.box[1][j])]
                bare = edge
                for (a, b), (c, d) in backing:
                    if a - tol <= u <= b + tol:
                        bare = subtract(bare, c, d)
                total = sum(b - a for a, b in edge)
                if total and sum(b - a for a, b in bare) > 0.35 * total:
                    bad.append((m, u))
        return bad
    # --- structure ----------------------------------------------------------------------------
    def beam(self, sec, span, dead, live, kmod, limit, plies=1, ksys=KSYS, notch=0.0, cantilever=0.0):
        """Worst utilisation of a simply supported beam; loads in kN/m, lengths in mm."""
        b, h = section(sec)
        b *= plies
        wd = 1.35 * dead + 1.5 * live                       # kN/m equals N/mm
        fm = kmod * ksys * FMK / GAMMA_M * min(1.3, max(1.0, (150 / h) ** 0.2))
        fv = kmod * FVK / GAMMA_M
        z, i = b * h * h / 6, b * h ** 3 / 12
        he = h - notch
        parts = {
            "bending": wd * span ** 2 / 8 / z / fm,
            "shear": 1.5 * wd * span / 2 / (KCR * b * he) / fv,
            "deflection": 5 * (dead * (1 + KDEF) + live) * span ** 4 / (384 * E_MEAN * i) / (span / limit),
        }
        if cantilever:
            parts["bending at the eaves"] = wd * cantilever ** 2 / 2 / (b * he * he / 6) / fm
        mode = max(parts, key=parts.get)
        return parts[mode], mode

    def sized(self, key, title, path, ratio, marks, detail):
        """Report a member check and, if it fails, find the smallest section that passes."""
        now = self._get(path)
        r, mode = ratio(now)
        fix = None
        if r > 1:
            better = next((s for s in LADDER if section(s)[1] > section(now)[1] and ratio(s)[0] <= 1), None)
            fix = {"path": path, "value": better, "why": f"smallest section that passes is {better}"} if better else \
                  {"path": path, "value": None, "why": "no 45 mm section passes; reduce the spacing or the span"}
        self.report(key, title, r <= 1, f"{now}, {detail}: {mode} at {r * 100:.0f}%", ratio=r, fix=fix,
                    marks=marks, group="structure")

    def _get(self, path):
        a, b = path.split(".")
        return self.spec[a][b]

    def structure(self):
        shed, spec, site = self.shed, self.spec, self.spec["site"]
        roof, walls, floor = spec["roof"], spec["walls"], spec["floor"]
        t, s, D, W = shed.t, shed.seat, shed.D, shed.W
        pitch = roof["pitch"]
        mu = 0.8 if pitch <= 30 else 0.8 * (60 - pitch) / 30
        snow = mu * site["snow"]
        sheet = roof["deck"] / 1000 * DENSITY["osb"] * G9 + 0.05

        def dead(sec):
            b, h = section(sec)
            return (sheet + b * h * 1e-3 / roof["spacing"] * DENSITY["timber"] * G9) / shed.cos

        span = D - t if shed.mono else D / 2 - 22.5 - s / 2
        sp = roof["spacing"] / 1000
        eaves = shed.ov + 25
        rafters = {m.mark for m in shed.role("rafter")}

        def rafter(sec):
            # Bending uses the plan load on the plan span; deflection acts square to the slope.
            r, mode = self.beam(sec, span, dead(sec) * sp, snow * sp, KMOD_SHORT, 200, notch=s * shed.sin, cantilever=eaves)
            b, h = section(sec)
            slope = span / shed.cos
            bend = 5 * (dead(sec) * 1.8 + snow) * sp * shed.cos ** 2 * slope ** 4 / (384 * E_MEAN * b * h ** 3 / 12) / (slope / 200)
            return (bend, "deflection") if bend > r else (r, mode)

        self.sized("rafter", "Rafters carry the snow", "roof.rafter", rafter, rafters,
                   f"{span / 1000:.2f} m span at {roof['spacing']} mm")

        g_roof = dead(roof["rafter"])
        wd = 1.35 * g_roof + 1.5 * snow                     # kN per m2 of plan
        reach = (span / 2 + eaves) / 1000 if shed.mono else (span + eaves) / 1000
        line_d, line_g, line_s = wd * reach, g_roof * reach, snow * reach   # kN per m of wall

        if not shed.mono:
            thrust = wd * sp * (span / 1000) ** 2 / (2 * span / 1000 * shed.tan)
            self.tie_screws = max(3, math.ceil(thrust / SCREW_KN))
            self.report("thrust", "Ties stop the roof spreading", self.tie_screws <= 8,
                        f"{thrust:.1f} kN per rafter pair, {self.tie_screws} screws each end (8 fit)",
                        ratio=thrust / SCREW_KN / 8, marks=[m.mark for m in shed.role("tie")], group="structure",
                        fix={"path": "roof.pitch", "value": min(45, pitch + 5), "why": "a steeper roof pushes out less"})

        bay = (shed.bearer_y[1] - shed.bearer_y[0])
        fs = floor["spacing"] / 1000
        g_floor = floor["deck"] / 1000 * DENSITY["osb"] * G9 + 0.06
        self.sized("joist", "Floor joists carry the load", "floor.joist",
                   lambda sec: self.beam(sec, bay, g_floor * fs, site["floor_live"] * fs, KMOD_MEDIUM, 250),
                   {m.mark for m in shed.role("joist")}, f"{bay / 1000:.2f} m span at {floor['spacing']} mm")

        wall_g = (self.weight[4] + self.weight[6] + self.weight[8] + self.weight[9]) / (2 * (W + D) / 1000)
        gap = shed.slab_x[1] - shed.slab_x[0]
        half = bay / 2000

        def bearers(span_mm):
            outer = self.beam(floor["bearer"], span_mm, g_floor * half + wall_g + line_g,
                              site["floor_live"] * half + line_s, KMOD_MEDIUM, 250, ksys=1.0)
            inner = self.beam(floor["bearer"], span_mm, 2 * g_floor * half, 2 * site["floor_live"] * half,
                              KMOD_MEDIUM, 250, ksys=1.0)
            return max(outer, inner)

        r, mode = bearers(gap)
        fix = None
        if r > 1:
            options = [n for n in range(3, 20) if (W - 400) / (n - 1) >= 450 and bearers((W - 400) / (n - 1))[0] <= 1]
            fix = {"path": "floor.paver_spacing", "value": math.ceil((W - 400) / (options[0] - 1)),
                   "why": "closer slabs shorten the bearer span"} if options else \
                  {"path": "floor.bearer", "value": "90x120", "why": "deeper bearers"}
        self.report("bearer", "Bearers span between slabs", r <= 1,
                    f"{floor['bearer']}, {gap / 1000:.2f} m between slabs: {mode} at {r * 100:.0f}%", ratio=r, fix=fix,
                    marks={m.mark for m in shed.role("bearer")}, group="structure")

        edge = (g_floor + site["floor_live"]) * half + wall_g + line_g + line_s
        middle = 2 * (g_floor + site["floor_live"]) * half
        press = max(edge, middle) * gap / 1000 / 0.16
        self.report("ground", "Slabs do not sink", press <= GROUND_KPA,
                    f"{press:.0f} kPa under the busiest slab (limit {GROUND_KPA} on firm soil)", ratio=press / GROUND_KPA,
                    marks={m.mark for m in shed.role("slab")}, group="structure",
                    fix={"path": "floor.paver_spacing", "value": max(500, math.floor(gap * 0.95 * GROUND_KPA / press)),
                         "why": "more slabs share the load"})

        for o in spec["openings"]:
            bearing = o["wall"] in ("front", "back")
            g, q = (line_g + 0.2, line_s) if bearing else (0.4, snow * 0.35)
            marks = {m.mark for m in shed.role("header") if m.wall == o["wall"]}
            self.sized("header", f"Header over the {o['wall']} {o['type']}", "walls.header",
                       lambda sec, g=g, q=q, o=o: self.beam(sec, o["width"] + 45, g, q, KMOD_SHORT, 250, plies=2, ksys=1.0),
                       marks, f"two plies over {o['width'] / 1000:.2f} m")

        self._posts(line_d, line_g, line_s)

        reaction = line_d * sp
        seat = reaction * 1000 / (45 * s)
        limit = 1.5 * KMOD_SHORT * FC90K / GAMMA_M
        self.report("bearing", "Rafters do not crush the wall plate", seat <= limit,
                    f"{seat:.2f} N/mm2 on a {s:.0f} mm seat (limit {limit:.2f})", ratio=seat / limit, marks=rafters,
                    group="structure", fix={"path": "roof.spacing", "value": 416, "why": "more rafters share the load"})
        self._wind(g_roof, reach, sp)

    def _posts(self, line_d, line_g, line_s):
        shed, walls, site = self.shed, self.spec["walls"], self.spec["site"]
        height = max(m.length for m in shed.role("stud", "king stud") if m.wall in ("front", "back"))
        spacing = walls["spacing"]

        def post(sec, width, b):
            h = section(sec)[1]
            slender = height / (h / math.sqrt(12)) / math.pi * math.sqrt(FC0K / E_05)
            k = 0.5 * (1 + 0.2 * (slender - 0.3) + slender ** 2)
            kc = min(1.0, 1 / (k + math.sqrt(max(0, k * k - slender ** 2))))
            fc = KMOD_SHORT * FC0K / GAMMA_M
            fm = KMOD_SHORT * FMK / GAMMA_M * min(1.3, max(1, (150 / h) ** 0.2))
            worst = 0
            for snow_f, wind_f in ((1.5, 0.9), (0.75, 1.5)):
                n = (1.35 * line_g + snow_f * line_s) * width
                m = wind_f * site["wind"] * 1.1 * width / 1000 * height ** 2 / 8
                worst = max(worst, n / (b * h) / (kc * fc) + m / (b * h * h / 6) / fm)
            return worst, "compression and wind bending"

        self.sized("stud", "Studs stand up to snow and wind", "walls.stud",
                   lambda sec: post(sec, spacing, 45), {m.mark for m in shed.role("stud")},
                   f"{height / 1000:.2f} m tall at {spacing} mm")
        wide = max((o["width"] for o in self.spec["openings"] if o["wall"] in ("front", "back")), default=0)
        if wide:
            self.sized("king", "Posts beside the openings", "walls.stud",
                       lambda sec: post(sec, wide / 2 + spacing / 2, 90),
                       {m.mark for m in shed.role("king stud", "jack stud")}, f"king and jack beside {wide} mm")

    def _wind(self, g_roof, reach, sp):
        shed, spec, qp = self.shed, self.spec, self.spec["site"]["wind"]
        W, D = shed.W / 1000, shed.D / 1000
        up = max(0.0, (1.5 * qp * 1.4 - 0.9 * g_roof) * reach * sp)
        have = spec["roof"]["uplift_tie_kN"]
        self.report("uplift", "Rafter ties resist wind uplift", up <= have,
                    f"{up:.1f} kN per rafter end, ties rated {have} kN", ratio=up / have if have else 9.99,
                    marks={m.mark for m in shed.role("rafter")}, group="structure",
                    fix={"path": "roof.uplift_tie_kN", "value": math.ceil(up * 2) / 2, "why": "use a stronger rafter tie"})

        top = max(m.box[1][2] for m in shed.role("roof deck")) / 1000
        total = sum(self.weight.values()) - self.weight[1]
        plan = (W + 0.15) * (D + 2 * shed.ov / 1000)
        lift = 1.5 * qp * 1.0 * plan
        need = 0
        for face, lever in ((W, D), (D, W)):
            push = 1.5 * qp * 1.3 * face * top
            pull = (push * top / 2 + lift * lever / 2 - 0.9 * total * lever / 2) / lever
            need = max(need, pull)
        cap, count = spec["floor"]["anchor_kN"], spec["floor"]["anchors"]
        wanted = max(4, 2 * math.ceil(max(0, need) / cap)) if cap else 99
        self.report("anchors", "Anchors hold it down in wind", count >= wanted,
                    f"{max(0, need):.1f} kN pull per side, {total:.1f} kN shed: needs {wanted} anchors of {cap} kN, has {count}",
                    ratio=wanted / count if count else 9.99, marks={m.mark for m in shed.role("bearer")}, group="structure",
                    fix={"path": "floor.anchors", "value": wanted, "why": "anchors hold the windward side down"})

        for name, w in shed.walls.items():
            height = (max(w.top(w.u0), w.top(w.u1)) - shed.z0) / 1000
            face = D if name in ("front", "back") else W
            demand = 1.5 * qp * 1.3 * face * (top - height / 2 - shed.z0 / 1000) / 2
            solid, a = [], w.u0
            for o in sorted(w.openings, key=lambda o: o.a):
                solid.append(o.a - a)
                a = o.b
            solid.append(w.u1 - a)
            grip = 0.0
            for b in (x / 1000 for x in solid):
                if b >= height / 4:
                    grip += NAIL_KN * b * 1000 / NAIL_MM * min(1.0, b / (height / 2))
            self.report("racking", f"{name.capitalize()} wall resists racking", grip >= demand,
                        f"{demand:.1f} kN push, sheathing holds {grip:.1f} kN", ratio=demand / grip if grip else 9.99,
                        marks={m.mark for m in shed.role("sheathing") if m.wall == name}, group="structure",
                        fix={"path": "openings", "value": None, "why": f"leave more unbroken wall on the {name} side"})

    def site(self):
        site = self.spec["site"]
        self.report("loads", "Loads confirmed for your site", bool(site["confirmed"]),
                    f"snow {site['snow']} kN/m2, wind {site['wind']} kN/m2, floor {site['floor_live']} kN/m2"
                    + ("" if site["confirmed"] else " are assumptions: ask for the local values"),
                    warn=True, group="site")


def run(shed):
    return Checks(shed)
