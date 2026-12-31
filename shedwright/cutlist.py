"""Cut list, stock optimisation and shopping list."""
import json
import math
from collections import defaultdict
from pathlib import Path

from .checks import FRAMING
from .spec import section

STOCK = [2400, 3000, 3600, 4200, 4800, 5400, 6000]
KERF = 4
SHEET = (2500, 1250)
BOUGHT = {"slab", "covering", "flashing", "window frame", "glass"}


def load_prices(path=None):
    return json.loads(Path(path or Path(__file__).with_name("prices.json")).read_text(encoding="utf-8-sig"))


def stock_name(m):
    if m.section.startswith("OSB"):
        return m.section
    return f"{m.section} treated" if m.material == "treated" else m.section


def _angles(m):
    """Describe non-square ends in words a person can set on a saw."""
    if m.role == "rafter":
        return f"plumb cuts at {abs(math.degrees(m.angle)):.1f} deg, birdsmouth: see roof sheet"
    if m.role in ("barge", "door brace") or (m.role == "top plate" and abs(m.angle) > 0.001):
        return f"ends cut to {abs(math.degrees(m.angle)):.1f} deg"
    if m.role in ("sheathing", "cladding", "batten", "stud", "king stud", "cripple", "tie") and (
            len(m.parts) > 1 or any(min(abs(a[0] - b[0]), abs(a[1] - b[1])) > 0.5
                                    for q in m.parts for a, b in zip(q, q[1:] + q[:1]))):
        return "shaped: mark in place" if m.role != "stud" else "top cut to the roof slope"
    if m.role == "blocking":
        return f"rip to {m.width:.0f} mm"
    if m.role == "floor deck" or not m.section[0].isdigit():
        return ""
    return f"rip to {m.width:.0f} mm" if section(m.section)[1] - m.width > 12 else ""


def pack_lengths(lengths, stock=STOCK):
    """First-fit decreasing over each stock length, then swap each bar for the shortest that fits."""
    best = None
    items = sorted(lengths, key=lambda p: -p[0])
    for cap in [s for s in stock if s >= items[0][0]] or [math.ceil(items[0][0])]:
        bars = []
        for size, mark in items:
            bar = next((b for b in bars if b["used"] + KERF + size <= cap), None)
            if bar:
                bar["used"] += KERF + size
                bar["cuts"].append((size, mark))
            else:
                bars.append({"used": size, "cuts": [(size, mark)]})
        for b in bars:
            b["stock"] = min([s for s in stock if s >= b["used"]] or [cap])
        total = sum(b["stock"] for b in bars)
        if best is None or total < best[0]:
            best = (total, bars)
    return best[1]


def pack_sheets(pieces):
    """Max-rects nesting on 2500 x 1250 sheets. Pieces are (long, short, mark, may_turn)."""
    sheets = []
    for l, w, mark, turn in sorted(pieces, key=lambda p: -p[0] * p[1]):
        l, w = l + KERF, w + KERF
        best = None
        for si, sheet in enumerate(sheets + [None]):
            free = sheet["free"] if sheet else [(0, 0, SHEET[0] + KERF, SHEET[1] + KERF)]
            for x, y, fw, fh in free:
                for a, b in ((l, w), (w, l)) if turn else ((l, w),):
                    if a <= fw + 0.6 and b <= fh + 0.6:
                        score = (si, min(fw - a, fh - b))
                        if best is None or score < best[0]:
                            best = (score, si, x, y, a, b)
            if best and best[1] == si:
                break
        if best is None:
            raise ValueError(f"{mark} does not fit on a sheet")
        _, si, x, y, a, b = best
        if si == len(sheets):
            sheets.append({"free": [(0, 0, SHEET[0] + KERF, SHEET[1] + KERF)], "cuts": []})
        sheet = sheets[si]
        sheet["cuts"].append((x, y, a - KERF, b - KERF, mark))
        free = []
        for fx, fy, fw, fh in sheet["free"]:
            if x >= fx + fw or x + a <= fx or y >= fy + fh or y + b <= fy:
                free.append((fx, fy, fw, fh))
                continue
            free += [r for r in ((fx, fy, x - fx, fh), (x + a, fy, fx + fw - x - a, fh),
                                 (fx, fy, fw, y - fy), (fx, y + b, fw, fy + fh - y - b)) if r[2] > 20 and r[3] > 20]
        sheet["free"] = [r for i, r in enumerate(free) if not any(
            i != j and q[0] <= r[0] and q[1] <= r[1] and q[0] + q[2] >= r[0] + r[2] and q[1] + q[3] >= r[1] + r[3]
            and (q != r or j < i) for j, q in enumerate(free))]
    return sheets


class CutList:
    def __init__(self, shed, checks, prices=None):
        self.prices = prices or load_prices()
        ms = [m for m in shed.members if m.role not in BOUGHT]
        rows = {}
        for m in ms:
            row = rows.setdefault(m.mark, {"mark": m.mark, "role": m.role, "stock": stock_name(m), "qty": 0,
                                           "length": round(m.length), "width": round(m.width), "note": _angles(m)})
            row["qty"] += 1
        self.rows = list(rows.values())

        bars, sheets = defaultdict(list), defaultdict(list)
        for m in ms:
            if m.section.startswith("OSB"):
                a, b = max(m.length, m.width), min(m.length, m.width)
                sheets[m.section].append((a, b, m.mark, m.role == "sheathing"))
            else:
                bars[stock_name(m)].append((m.length, m.mark))
        self.bars = {k: pack_lengths(v) for k, v in sorted(bars.items())}
        self.sheets = {k: pack_sheets(v) for k, v in sorted(sheets.items())}

        bought = sum(b["stock"] for v in self.bars.values() for b in v)
        used = sum(c[0] for v in self.bars.values() for b in v for c in b["cuts"])
        self.timber_m, self.timber_waste = bought / 1000, 1 - used / bought
        n = sum(len(v) for v in self.sheets.values())
        area = sum(c[2] * c[3] for v in self.sheets.values() for s in v for c in s["cuts"])
        self.sheet_count, self.sheet_waste = n, 1 - area / (n * SHEET[0] * SHEET[1])
        self._shop(shed, checks)

    def _shop(self, shed, checks):
        p, self.shop = self.prices, []

        def buy(group, item, qty, unit, price):
            if qty:
                self.shop.append({"group": group, "item": item, "qty": qty, "unit": unit, "price": round(price, 2),
                                  "total": round(qty * price, 2)})

        for name, bars in self.bars.items():
            rate = p["per_metre"].get(name)
            if rate is None:
                b, h = section(name.split()[0])
                rate = b * h * 1e-6 * p["per_metre_fallback_per_m3"]
            counts = defaultdict(int)
            for b in bars:
                counts[b["stock"]] += 1
            for size, qty in sorted(counts.items()):
                buy("Timber", f"{name}, {size / 1000:.1f} m", qty, "pcs", rate * size / 1000)
        for name, sheets in self.sheets.items():
            buy("Sheets", f"{name} mm, 2500 x 1250", len(sheets), "sheets",
                p["per_sheet"].get(name, p["per_sheet_fallback"]))

        each, m2, c = p["each"], p["per_m2"], p["per_100"]
        roles = defaultdict(int)
        for m in shed.members:
            roles[m.role] += 1
        buy("Ground", "Concrete slab 400x400x60", roles["slab"], "pcs", each["Concrete slab 400x400x60"])
        buy("Ground", f"Ground anchor, {shed.spec['floor']['anchor_kN']} kN", shed.spec["floor"]["anchors"], "pcs",
            each["Ground anchor"])
        cover = sum(m.length * (m.hi - m.lo) for m in shed.role("covering")) / 1e6
        buy("Roof", "Steel roof sheet", math.ceil(cover), "m2", m2["Steel roof sheet"])
        edge = sum(m.length for m in shed.role("flashing")) / 1000
        buy("Roof", "Steel edge flashing", math.ceil(edge * 1.05), "m", p["per_metre_flashing"])
        skin = sum(m.volume / (m.hi - m.lo) for m in shed.role("sheathing")) / 1e6
        buy("Walls", "Breather membrane", math.ceil(skin * 1.15), "m2", m2["Breather membrane"])
        windows = sum(o["type"] == "window" for o in shed.spec["openings"])
        doors = len(shed.spec["openings"]) - windows
        buy("Openings", "Window unit", windows, "pcs", each["Window unit"])
        buy("Openings", "Door hinge and lock set", doors, "sets", each["Door hinge and lock set"])

        # Fixings are counted from the contact graph: where two pieces really touch, they get fixed.
        frame, clad = set(), set()
        for m in shed.members:
            for o, _, _, _ in checks.links[m.id]:
                pair = tuple(sorted((m.id, o.id)))
                if m.role in FRAMING and o.role in FRAMING and "floor deck" not in (m.role, o.role):
                    frame.add(pair)
                elif m.role in ("cladding", "batten", "trim", "fascia", "barge", "lining", "door board") and o.role in (
                        "batten", "cladding", "rafter", "stud", "jack stud", "door ledge", "sheathing"):
                    clad.add(pair)
        ties = 2 * len(shed.role("tie")) * max(0, getattr(checks, "tie_screws", 3) - 2)
        osb = sum(m.volume / m.thick for m in shed.members if m.section.startswith("OSB")) / 1e6

        def hundreds(n):
            return math.ceil(n * 1.1 / 100)

        buy("Fixings", "Screw 5x90 (100)", hundreds(2 * len(frame) + ties), "boxes", c["Screw 5x90"])
        buy("Fixings", "Ring nail 2.8x50 (100)", hundreds(osb * 22), "boxes", c["Ring nail 2.8x50"])
        buy("Fixings", "Stainless screw 4.5x50 (100)", hundreds(2 * len(clad)), "boxes", c["Stainless screw 4.5x50"])
        buy("Fixings", "Roofing screw 4.8x35 (100)", hundreds(cover * 7), "boxes", c["Roofing screw 4.8x35"])
        seats = len(shed.role("rafter")) * (2 if shed.mono else 1)
        buy("Fixings", f"Rafter tie, {shed.spec['roof']['uplift_tie_kN']} kN", seats, "pcs", each["Rafter tie"])
        self.total = round(sum(r["total"] for r in self.shop), 2)

    def summary(self):
        return {"pieces": sum(r["qty"] for r in self.rows), "timber_m": round(self.timber_m, 1),
                "timber_waste": round(self.timber_waste, 3), "sheets": self.sheet_count,
                "sheet_waste": round(self.sheet_waste, 3), "total": self.total, "currency": self.prices["currency"]}
