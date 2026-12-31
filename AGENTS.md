# Shedwright, for agents that work on the code

To design a shed with it, read `skills/shedwright/SKILL.md` instead.

## Commands

```
python -m unittest discover tests                                   17 tests, a few seconds, no browser needed
python shed.py check examples/garden-shed/draft.json                has to fail exactly three checks
python shed.py build examples/garden-shed/shed.json -o out          everything, needs Chrome or Edge
python shed.py build examples/garden-shed/shed.json -o out --no-render     without the picture and the PDF
```

Python 3.10 or newer and the standard library only. Keep it that way: "nothing to install" is a feature.
The browser is found by itself, or set `SHEDWRIGHT_BROWSER` to its path.

## How it fits together

`spec.py` checks the JSON and fills in the defaults → `frame.py` makes every physical piece (`Shed.members`) →
`checks.py` decides whether it can be built → only then `cutlist.py`, `plans.py` and `web/` write the results.

- `geom.py`: a piece is one or more convex polygons, extruded along a world axis. Clash and contact tests rely on that.
- `web/engine.js`: the WebGL renderer, shared by `viewer.html` (the 3D model) and `film.html` (picture and video).
- `web/__init__.py`: serves the page on localhost, lets the browser draw it, and saves only the file names it asked for.

## Conventions

- Millimetres, kN and kN/m2. `x` runs along the front, `y` from front to back, `z` up. The ground is `z = 0`.
- Every result goes through `Checks.report`. A failing check says why, and gives a `fix` with `path`, `value` and `why`.
  `value` is null when a person has to decide.
- Exit codes: 0 passes, 1 a check fails, 2 the spec is invalid. Agents depend on them.

## Traps

- Never write a cut list, shopping list or plans while a check fails, and delete older ones next to it. A test guards this.
- A new spec option needs a default and a limit in `spec.py`, and a line in `SKILL.md`. Unknown keys are errors on purpose.
- The numbers in the film come from the harness output. Do not type any into `film.html`.
- `examples/garden-shed/out` and `demo.mp4` are generated. Build them again after a change to the framing, checks or drawing.
- The structural checks are a simplified pre-check, not an engineer's sign-off. Do not word them more strongly.
- The version is in `shedwright/__init__.py` and `.claude-plugin/plugin.json`. Pushing the tag `v<version>` makes the release.
