# Shedwright

Describe a shed to your coding agent. Get one you can build.

The agent writes a small JSON spec. Shedwright models every stud, rafter, sheet and board, checks
that it all fits and stands up, and only then writes the cut list, shopping list, A3 plans and a 3D
model you can take apart. When a check fails, the agent gets the reason and a suggested fix.

![The example shed](examples/garden-shed/out/hero.png)

[Watch the demo](examples/garden-shed/demo.mp4)

## Try it

Needs Python 3.10 or newer, and Chrome or Edge for the PDF, picture and video. Nothing to install.

```
python shed.py check examples/garden-shed/draft.json
python shed.py build examples/garden-shed/shed.json -o out
```

The draft fails three checks. The fixed version writes:

| File | What it is |
|---|---|
| `model.html` | 3D model: play the build, pull it apart, click any piece |
| `plans.pdf` | Framing plans, cut list, cutting diagrams, shopping list |
| `cutlist.csv`, `shopping.csv` | The same lists for a spreadsheet |
| `report.json` | Every check, for the agent |

## Use it with an agent

Paste this into your coding agent:

```
Set up Shedwright from https://github.com/afghangoat/shedwright and read its skill.
```

In Claude Code, start with `claude --plugin-dir path/to/this/folder` and ask for a shed. The skill in
[skills/shedwright/SKILL.md](skills/shedwright/SKILL.md) teaches the loop and lists every spec option.
Other agents can read the same file.

## What it checks

- **Fit:** no two pieces overlap, every piece has a load path to the ground, every sheet joint has
  timber behind it, and everything can be cut from standard stock.
- **Strength:** rafters, joists, bearers, headers, studs, roof thrust, bearing pressure, wind uplift,
  overturning and wall racking.

## What it does not do

- The strength checks are a simplified pre-check in the style of Eurocode 5 for C24 timber. They have
  not been reviewed by an engineer. Have someone qualified look before you build.
- It does not know your building rules, your ground or your snow load. It flags assumed loads until
  you confirm them.
- The prices in [shedwright/prices.json](shedwright/prices.json) are examples. Put in your own.
- One storey, rectangular, mono-pitch or gable roof, up to 7 x 4.5 m, on slabs and bearers.

## Make the film

```
python shed.py video examples/garden-shed/shed.json --draft examples/garden-shed/draft.json -o demo.mp4
```

The video is drawn from the harness's own output: the numbers, failures, cuts and plans are the real ones.

## Tests

```
python -m unittest discover tests
```

## Download and licence

The [latest release](https://github.com/afghangoat/shedwright/releases/latest) is a zip without the film. Made with Claude.

[PolyForm Noncommercial 1.0.0](LICENSE.md): use it, change it and share it, but not commercially.
