---
name: shedwright
description: Design a timber-framed shed, garden room shell, workshop, bike store or similar small outbuilding that can actually be built, with every stud and rafter modelled, checked, priced and drawn. Use when someone wants to design, size, change or price a shed or small timber outbuilding, or asks for its cut list, framing plans or 3D model.
---

# Shedwright

You write a small JSON spec. The harness frames the shed, checks it, and only then produces
a cut list, shopping list, A3 plans and a 3D model. Never write member sizes, cut lengths or
prices yourself: get them from the harness.

Run it with Python 3.10 or newer. There is nothing to install.

```
python "${CLAUDE_PLUGIN_ROOT}/shed.py" check my-shed.json --json
python "${CLAUDE_PLUGIN_ROOT}/shed.py" build my-shed.json -o out
```

If `CLAUDE_PLUGIN_ROOT` is not set, use the `shed.py` two folders above this file.

## The loop

1. **Ask only what changes the design.** Size, what it is for, roof shape, and doors and windows.
   Also ask roughly where it will stand: snow and wind loads depend on it.
2. **Write the spec.** Put the person's own words in `prompt`. Leave out anything they did not
   mention, so the defaults apply.
3. **Run `check --json`.** Exit code 0 means nothing fails, 1 means a check fails, 2 means the spec
   is invalid and the message says which value to change.
4. **Fix and re-run until it passes.** Each failure has a `fix` with a `path` and `value`. Apply it
   when it does not change what the person asked for. When it does (moving a window, a steeper
   roof), or when `value` is null, tell them the options in one or two sentences.
5. **Run `build`.** It refuses to write a cut list or plans while any check fails. Do not work around that.
6. **Report.** Give the size, piece count, timber and sheet totals, and price, and point to
   `out/model.html` and `out/plans.pdf`. Say what you had to change, and why.

## Say these things every time

- The structural figures are a simplified pre-check for C24 timber, not an engineer's sign-off.
- Local rules on size, height and distance to boundaries are not checked.
- Prices come from `shedwright/prices.json` and are examples until someone replaces them.
- If `site.confirmed` is false, the snow and wind loads are assumptions. Set it to true only when
  the person has given or agreed values for their own site. Never set it to clear the warning.

## Spec

Millimetres and kN/m2. `x` runs along the front, seen from outside. All keys are optional.

```json
{
  "name": "Garden shed",
  "prompt": "what the person asked for",
  "size": {"width": 4000, "depth": 3000, "wall_height": 2050},
  "roof": {"type": "mono", "pitch": 10, "rafter": "45x145", "spacing": 625, "overhang": 250},
  "walls": {"stud": "45x95", "spacing": 625, "header": "45x145", "sheathing": 12},
  "floor": {"joist": "45x95", "spacing": 416, "bearer": "90x90", "bearers": 3, "paver_spacing": 1000, "anchors": 6},
  "openings": [
    {"type": "door", "wall": "front", "at": 500, "width": 900, "height": 1950},
    {"type": "window", "wall": "left", "at": 900, "width": 1000, "height": 800, "sill": 1050}
  ],
  "site": {"snow": 1.5, "wind": 0.6, "floor_live": 2.0, "confirmed": false}
}
```

- `roof.type`: `mono` slopes down from front to back (3 to 25 degrees). `gable` has its ridge
  parallel to the front (15 to 45 degrees).
- `size.wall_height`: height of the lower wall frame above the floor. A mono roof's front wall is taller.
- `size`: width 1500 to 7000, depth 1500 to 4500. Rafters span the depth, so make the depth the shorter side.
- `openings[].at`: distance from the wall's left end in plan (`front`, `back`) or from the front
  (`left`, `right`) to the rough opening. Leave 135 mm of wall each side.
- `site.snow` is the ground snow load; `site.wind` is the peak velocity pressure.

Not supported yet: hipped or dual-pitch lean-to roofs, L-shapes, insulation, wiring, more than one
storey, and concrete slab bases. Say so rather than approximating them.

## Film

`python shed.py video final.json --draft first-draft.json -o demo.mp4` renders a silent 1080p film of
the build with Chrome or Edge. `--draft` must be a spec that fails; the film shows it being fixed.
