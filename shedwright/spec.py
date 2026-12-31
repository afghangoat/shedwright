"""The shed spec: defaults, merging and validation. All lengths are in millimetres."""
import copy
import json

DEFAULTS = {
    "name": "Garden shed",
    "prompt": "",
    "size": {"width": 4000, "depth": 3000, "wall_height": 2050},
    "roof": {"type": "mono", "pitch": 10, "rafter": "45x145", "spacing": 625,
             "overhang": 250, "deck": 18, "tie": "45x95", "uplift_tie_kN": 2.5},
    "walls": {"stud": "45x95", "spacing": 625, "header": "45x145", "sheathing": 12},
    "floor": {"joist": "45x95", "spacing": 416, "deck": 18, "bearer": "90x90",
              "bearers": 3, "paver_spacing": 1000, "anchors": 6, "anchor_kN": 2.5},
    "openings": [
        {"type": "door", "wall": "front", "at": 500, "width": 900, "height": 1950},
        {"type": "window", "wall": "front", "at": 2200, "width": 1000, "height": 800, "sill": 1050},
    ],
    # kN/m2. "confirmed" stays false until the user has supplied values for their own site.
    "site": {"snow": 1.5, "wind": 0.6, "floor_live": 2.0, "confirmed": False},
}

LADDER = ["45x70", "45x95", "45x120", "45x145", "45x170", "45x195", "45x220"]


class SpecError(ValueError):
    pass


def section(text):
    try:
        b, h = (int(v) for v in str(text).lower().split("x"))
    except ValueError:
        raise SpecError(f"section {text!r} must look like '45x145'") from None
    if b <= 0 or h <= 0:
        raise SpecError(f"section {text!r} must be positive")
    return b, h


def _merge(base, extra, path=""):
    for key, value in extra.items():
        if key not in base:
            raise SpecError(f"unknown key '{path}{key}'; expected one of {sorted(base)}")
        if isinstance(base[key], dict):
            if not isinstance(value, dict):
                raise SpecError(f"'{path}{key}' must be an object")
            _merge(base[key], value, f"{path}{key}.")
        else:
            base[key] = value
    return base


def make_spec(user=None):
    spec = _merge(copy.deepcopy(DEFAULTS), copy.deepcopy(user or {}))
    validate(spec)
    return spec


def load_spec(path):
    with open(path, encoding="utf-8-sig") as fh:
        try:
            data = json.load(fh)
        except json.JSONDecodeError as err:
            raise SpecError(f"{path} is not valid JSON: {err}") from None
    return make_spec(data)


def _between(name, value, lo, hi):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
        raise SpecError(f"{name} is {value!r}; this version supports {lo} to {hi}")


def validate(spec):
    size, roof, walls, floor, site = (spec[k] for k in ("size", "roof", "walls", "floor", "site"))
    _between("size.width", size["width"], 1500, 7000)
    _between("size.depth", size["depth"], 1500, 4500)
    _between("size.wall_height", size["wall_height"], 1800, 2600)
    if roof["type"] not in ("mono", "gable"):
        raise SpecError("roof.type must be 'mono' or 'gable'")
    _between("roof.pitch", roof["pitch"], *((3, 25) if roof["type"] == "mono" else (15, 45)))
    _between("roof.spacing", roof["spacing"], 300, 625)
    _between("roof.overhang", roof["overhang"], 100, 500)
    _between("roof.deck", roof["deck"], 15, 25)
    _between("roof.uplift_tie_kN", roof["uplift_tie_kN"], 0, 20)
    _between("walls.spacing", walls["spacing"], 300, 625)
    _between("walls.sheathing", walls["sheathing"], 9, 18)
    _between("floor.spacing", floor["spacing"], 300, 625)
    _between("floor.deck", floor["deck"], 15, 25)
    _between("floor.bearers", floor["bearers"], 2, 6)
    _between("floor.paver_spacing", floor["paver_spacing"], 500, 2500)
    _between("floor.anchors", floor["anchors"], 0, 20)
    _between("floor.anchor_kN", floor["anchor_kN"], 0, 50)
    _between("site.snow", site["snow"], 0, 10)
    _between("site.wind", site["wind"], 0.2, 2.5)
    _between("site.floor_live", site["floor_live"], 0.5, 7.5)
    for name, value in (("roof.rafter", roof["rafter"]), ("roof.tie", roof["tie"]),
                        ("walls.stud", walls["stud"]), ("walls.header", walls["header"]),
                        ("floor.joist", floor["joist"])):
        if section(value)[0] != 45:
            raise SpecError(f"{name} must be 45 mm thick stock, e.g. '45x145'")
    section(floor["bearer"])
    if section(walls["stud"])[1] < 95:
        raise SpecError("walls.stud must be at least 45x95: the header is two 45 mm plies")

    t = section(walls["stud"])[1]
    for i, o in enumerate(spec["openings"]):
        label = f"openings[{i}]"
        allowed = {"type", "wall", "at", "width", "height", "sill"}
        if set(o) - allowed:
            raise SpecError(f"{label} has unknown keys {sorted(set(o) - allowed)}")
        if o.get("type") not in ("door", "window"):
            raise SpecError(f"{label}.type must be 'door' or 'window'")
        if o.get("wall") not in ("front", "back", "left", "right"):
            raise SpecError(f"{label}.wall must be front, back, left or right")
        for key in ("at", "width", "height"):
            if key not in o:
                raise SpecError(f"{label} needs '{key}'")
        if o["type"] == "door":
            o["sill"] = 0
        elif "sill" not in o:
            raise SpecError(f"{label} is a window and needs 'sill' (height above the floor)")
        _between(f"{label}.width", o["width"], 400, 2400)
        _between(f"{label}.height", o["height"], 300, 2300)
        if o["type"] == "window":
            _between(f"{label}.sill", o["sill"], 150, 2000)
        side = o["wall"] in ("left", "right")
        lo, hi = (t, size["depth"] - t) if side else (0, size["width"])
        if o["at"] - 135 < lo or o["at"] + o["width"] + 135 > hi:
            raise SpecError(f"{label} needs 135 mm of wall each side for its studs; on this wall "
                            f"'at' can run from {lo + 135} to {hi - 135 - o['width']}")
        for j, p in enumerate(spec["openings"][:i]):
            if p["wall"] == o["wall"] and o["at"] - 180 < p["at"] + p["width"] and p["at"] - 180 < o["at"] + o["width"]:
                raise SpecError(f"{label} is closer than 180 mm to openings[{j}]")
    return spec
