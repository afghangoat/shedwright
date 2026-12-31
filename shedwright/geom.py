"""Solid geometry for framing members.

Every member is one or more convex polygons drawn in a plane and extruded along a
world axis. That is enough for studs, birdsmouthed rafters and panels with cut-outs,
and it keeps clash and contact tests exact.
"""
import math
from dataclasses import dataclass, field

PLANES = {"x": (1, 2), "y": (0, 2), "z": (0, 1)}
AXIS = {"x": 0, "y": 1, "z": 2}


@dataclass
class Member:
    role: str
    step: int
    axis: str
    parts: list
    lo: float
    hi: float
    section: str
    material: str = "timber"
    angle: float = 0.0        # direction of the long axis inside the drawing plane, radians
    along: bool = False       # True when the long axis is the extrusion axis
    wall: str = ""
    note: str = ""
    id: str = ""
    mark: str = ""
    length: float = 0.0
    width: float = 0.0
    box: tuple = field(default=None, repr=False)
    solids: list = field(default=None, repr=False)

    def finish(self):
        ia, ib = PLANES[self.axis]
        ic = AXIS[self.axis]
        pts = [p for part in self.parts for p in part]
        lo, hi = [0.0] * 3, [0.0] * 3
        lo[ia], hi[ia] = min(p[0] for p in pts), max(p[0] for p in pts)
        lo[ib], hi[ib] = min(p[1] for p in pts), max(p[1] for p in pts)
        lo[ic], hi[ic] = self.lo, self.hi
        self.box = (tuple(lo), tuple(hi))
        c, s = math.cos(self.angle), math.sin(self.angle)
        us = [p[0] * c + p[1] * s for p in pts]
        vs = [-p[0] * s + p[1] * c for p in pts]
        du, dv, dw = max(us) - min(us), max(vs) - min(vs), self.hi - self.lo
        if self.along:
            self.length, self.width, self.thick = dw, max(du, dv), min(du, dv)
        else:
            self.length, self.width, self.thick = du, max(dv, dw), min(dv, dw)
        self.solids = [Solid(self.axis, part, self.lo, self.hi) for part in self.parts]
        return self

    @property
    def volume(self):
        return sum(abs(area(p)) for p in self.parts) * (self.hi - self.lo)

    @property
    def centroid(self):
        total, ca, cb = 0.0, 0.0, 0.0
        for part in self.parts:
            a0 = abs(area(part))
            x, y = centroid(part)
            total, ca, cb = total + a0, ca + a0 * x, cb + a0 * y
        out = [0.0] * 3
        ia, ib = PLANES[self.axis]
        out[ia], out[ib], out[AXIS[self.axis]] = ca / total, cb / total, (self.lo + self.hi) / 2
        return tuple(out)

    def outline(self):
        """Part edges that are on the real outside of the member, not internal seams."""
        edges = [(p[i], p[(i + 1) % len(p)], k) for k, p in enumerate(map(ccw, self.parts)) for i in range(len(p))]
        out = []
        for a, b, k in edges:
            dx, dy = b[0] - a[0], b[1] - a[1]
            n = math.hypot(dx, dy)
            if n < 0.01:
                continue
            dx, dy = dx / n, dy / n
            spans = [(0.0, n)]
            for c, d, j in edges:
                if j == k:
                    continue
                if any(abs((q[0] - a[0]) * dy - (q[1] - a[1]) * dx) > 0.05 for q in (c, d)):
                    continue
                t = sorted((q[0] - a[0]) * dx + (q[1] - a[1]) * dy for q in (c, d))
                spans = subtract(spans, t[0], t[1])
            out += [((a[0] + dx * s, a[1] + dy * s), (a[0] + dx * e, a[1] + dy * e)) for s, e in spans if e - s > 0.5]
        return out


def subtract(spans, lo, hi):
    out = []
    for s, e in spans:
        if hi <= s or lo >= e:
            out.append((s, e))
            continue
        if lo > s:
            out.append((s, lo))
        if hi < e:
            out.append((hi, e))
    return out


def area(p):
    return 0.5 * sum(p[i][0] * p[(i + 1) % len(p)][1] - p[(i + 1) % len(p)][0] * p[i][1] for i in range(len(p)))


def centroid(p):
    a = area(p)
    cx = cy = 0.0
    for i in range(len(p)):
        x0, y0 = p[i]
        x1, y1 = p[(i + 1) % len(p)]
        k = x0 * y1 - x1 * y0
        cx, cy = cx + (x0 + x1) * k, cy + (y0 + y1) * k
    return cx / (6 * a), cy / (6 * a)


def clip(poly, px, py, nx, ny):
    """Keep the part of a convex polygon where (p - (px,py)) . (nx,ny) <= 0."""
    out = []
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        da = (a[0] - px) * nx + (a[1] - py) * ny
        db = (b[0] - px) * nx + (b[1] - py) * ny
        if da <= 1e-9:
            out.append(a)
        if (da < -1e-9 and db > 1e-9) or (da > 1e-9 and db < -1e-9):
            t = da / (da - db)
            out.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
    return out


def ccw(p):
    return p if area(p) > 0 else p[::-1]


def intersect(p, q):
    q = ccw(q)
    for i in range(len(q)):
        a, b = q[i], q[(i + 1) % len(q)]
        p = clip(p, a[0], a[1], b[1] - a[1], a[0] - b[0])
        if len(p) < 3:
            return []
    return p


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def unit(a):
    n = math.sqrt(dot(a, a))
    return (a[0] / n, a[1] / n, a[2] / n) if n > 1e-9 else None


class Solid:
    """One convex prism with its corners, face polygons and separating axes."""

    def __init__(self, axis, part, lo, hi):
        ia, ib = PLANES[axis]
        ic = AXIS[axis]
        part = ccw(part)

        def at(p, c):
            v = [0.0] * 3
            v[ia], v[ib], v[ic] = p[0], p[1], c
            return tuple(v)

        base, top = [at(p, lo) for p in part], [at(p, hi) for p in part]
        self.points = base + top
        self.box = tuple(tuple(f(p[i] for p in self.points) for i in range(3)) for f in (min, max))
        ext = [0.0] * 3
        ext[ic] = 1.0
        ext = tuple(ext)
        self.faces = [((-ext[0], -ext[1], -ext[2]), base), (ext, top)]
        self.edges = [ext]
        for i in range(len(part)):
            j = (i + 1) % len(part)
            dx, dy = part[j][0] - part[i][0], part[j][1] - part[i][1]
            n = math.hypot(dx, dy)
            if n < 1e-6:
                continue
            self.faces.append((at((dy / n, -dx / n), 0.0), [base[i], base[j], top[j], top[i]]))
            self.edges.append(at((dx / n, dy / n), 0.0))


def boxes_touch(a, b, gap):
    return all(a[0][i] - gap <= b[1][i] and b[0][i] - gap <= a[1][i] for i in range(3))


def penetration(a, b):
    """Smallest overlap of two convex solids over all separating axes; <= 0 when apart."""
    best = float("inf")
    axes = [f[0] for f in a.faces] + [f[0] for f in b.faces]
    axes += [u for u in (unit(cross(e, f)) for e in a.edges for f in b.edges) if u]
    for n in axes:
        pa, pb = [dot(p, n) for p in a.points], [dot(p, n) for p in b.points]
        best = min(best, min(max(pa), max(pb)) - max(min(pa), min(pb)))
        if best <= 0:
            return best
    return best


def clash(m, n, tol=1.0):
    """Depth in mm by which two members occupy the same space, or 0."""
    worst = 0.0
    for a in m.solids:
        for b in n.solids:
            if boxes_touch(a.box, b.box, -tol):
                d = penetration(a, b)
                if d > tol:
                    worst = max(worst, d)
    return worst


def contacts(m, n, gap=1.0):
    """Face-to-face contact patches as (normal from m towards n, area, 3D polygon)."""
    out = []
    for a in m.solids:
        for b in n.solids:
            if not boxes_touch(a.box, b.box, gap):
                continue
            for na, fa in a.faces:
                for nb, fb in b.faces:
                    if dot(na, nb) > -0.9999 or abs(dot(na, fa[0]) - dot(na, fb[0])) > gap:
                        continue
                    u = unit(cross(na, (0, 0, 1) if abs(na[2]) < 0.9 else (1, 0, 0)))
                    v = cross(na, u)
                    patch = intersect([(dot(p, u), dot(p, v)) for p in fa], [(dot(p, u), dot(p, v)) for p in fb])
                    if len(patch) < 3 or abs(area(patch)) < 50:
                        continue
                    d = dot(na, fa[0])
                    out.append((na, abs(area(patch)),
                                [tuple(u[i] * s + v[i] * t + na[i] * d for i in range(3)) for s, t in patch]))
    return out


def hull(points):
    pts = sorted(set((round(x, 3), round(y, 3)) for x, y in points))
    if len(pts) < 3:
        return pts

    def half(seq):
        out = []
        for p in seq:
            while len(out) > 1 and (out[-1][0] - out[-2][0]) * (p[1] - out[-2][1]) - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0]) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]

    return half(pts) + half(pts[::-1])


def inside(p, poly, tol=0.5):
    if len(poly) < 3:
        return False
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        n = math.hypot(b[0] - a[0], b[1] - a[1])
        if n > 1e-6 and ((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) / n < -tol:
            return False
    return True


# --- building blocks used by the framer -------------------------------------------------

def rect(a0, b0, a1, b1):
    return [(a0, b0), (a1, b0), (a1, b1), (a0, b1)]


def region(u0, u1, z0, z1, top=None, holes=(), breaks=()):
    """The rectangle u0..u1 x z0..z1, minus holes, below the line top(u), as convex parts.

    top must be straight between consecutive breaks.
    """
    cuts = {u0, u1}
    for a, b, _, _ in holes:
        cuts |= {a, b}
    cuts |= set(breaks)
    cuts = sorted(c for c in cuts if u0 <= c <= u1)
    parts = []
    for a, b in zip(cuts, cuts[1:]):
        if b - a < 0.01:
            continue
        spans = [(z0, z1)]
        for ha, hb, lo, hi in holes:
            if ha < b - 0.005 and hb > a + 0.005:
                spans = subtract(spans, lo, hi)
        for lo, hi in spans:
            p = rect(a, lo, b, hi)
            if top:
                ta, tb = top(a), top(b)
                p = clip(p, a, ta, -(tb - ta), b - a)
            if len(p) >= 3 and abs(area(p)) > 50:
                parts.append(p)
    return parts


def components(parts):
    """Group parts that share an edge: each group is one physical piece."""
    groups = []
    for p in parts:
        touching = [g for g in groups if any(_joined(p, q) for q in g)]
        for g in touching:
            groups.remove(g)
        groups.append([p] + [q for g in touching for q in g])
    return groups


def _joined(p, q):
    for i in range(len(p)):
        a, b = p[i], p[(i + 1) % len(p)]
        n = math.hypot(b[0] - a[0], b[1] - a[1])
        if n < 1:
            continue
        dx, dy = (b[0] - a[0]) / n, (b[1] - a[1]) / n
        for j in range(len(q)):
            c, d = q[j], q[(j + 1) % len(q)]
            if any(abs((r[0] - a[0]) * dy - (r[1] - a[1]) * dx) > 0.05 for r in (c, d)):
                continue
            t = sorted((r[0] - a[0]) * dx + (r[1] - a[1]) * dy for r in (c, d))
            if min(n, t[1]) - max(0, t[0]) > 1:
                return True
    return False


def split(u0, u1, longest, supports, first=None):
    """Break u0..u1 into runs no longer than `longest`, with every joint on a support."""
    out, a, limit = [], u0, first or longest
    while u1 - a > limit + 0.01:
        options = [s for s in supports if a + 100 < s <= a + limit + 0.01 and s < u1 - 100]
        if options:
            out.append((a, max(options)))
            a, limit = max(options), longest
        elif limit < longest:
            limit = longest
        else:
            raise ValueError(f"no support within {longest} mm of {a:.0f} to join pieces on")
    return out + [(a, u1)]
