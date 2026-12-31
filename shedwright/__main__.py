"""Command line: python -m shedwright <command>."""
import argparse
import csv
import json
import sys
from pathlib import Path

from . import __version__, plans, web
from .checks import run
from .cutlist import CutList, load_prices
from .frame import build
from .spec import DEFAULTS, SpecError, load_spec


def analyse(path):
    shed = build(load_spec(path))
    return shed, run(shed)


def show(shed, checks, as_json):
    failed = checks.failed
    if as_json:
        print(json.dumps({"ok": not failed, "pieces": len(shed.members), "checks": checks.results}, indent=1))
        return
    for r in checks.results:
        print(f"{r['status'].upper():4}  {r['title']}: {r['detail']}")
        if r["fix"] and r["fix"]["value"] is not None:
            print(f"      fix: set {r['fix']['path']} to {json.dumps(r['fix']['value'])} ({r['fix']['why']})")
        elif r["fix"]:
            print(f"      fix: {r['fix']['why']}")
    print(f"\n{len(shed.members)} pieces. " + (f"{len(failed)} checks fail." if failed else "Ready to build."))


def write_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        out = csv.DictWriter(fh, rows[0].keys())
        out.writeheader()
        out.writerows(rows)


def cmd_init(a):
    path = Path(a.spec)
    if path.exists():
        raise SpecError(f"{path} already exists")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(DEFAULTS, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {path}")


def cmd_check(a):
    shed, checks = analyse(a.spec)
    show(shed, checks, a.json)
    return 1 if checks.failed else 0


def cmd_build(a):
    shed, checks = analyse(a.spec)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    show(shed, checks, False)
    (out / "report.json").write_text(json.dumps({"ok": not checks.failed, "checks": checks.results}, indent=1), encoding="utf-8")
    ready = ("cutlist.csv", "shopping.csv", "plans.html", "plans.pdf", "hero.png")
    if checks.failed:
        for name in ready:                      # never leave an older, passing plan beside a failing model
            (out / name).unlink(missing_ok=True)
        (out / "model.html").write_text(web.viewer(shed, checks), encoding="utf-8")
        print(f"\nWrote {out / 'model.html'} with the failing pieces in red. No cut list or plans until every check passes.")
        return 1
    cuts = CutList(shed, checks, load_prices(a.prices))
    write_csv(out / "cutlist.csv", cuts.rows)
    write_csv(out / "shopping.csv", cuts.shop)
    (out / "model.html").write_text(web.viewer(shed, checks, cuts), encoding="utf-8")
    hero = None
    if not a.no_render:
        web.shoot(web.film((shed, checks, cuts)), out, {"hero": "hero.png"}, 120)
        hero = out / "hero.png"
    (out / "plans.html").write_text(plans.make_plans(shed, checks, cuts, hero), encoding="utf-8")
    if not a.no_render:
        web.pdf(out / "plans.html", out / "plans.pdf")
    s = cuts.summary()
    print(f"\n{s['timber_m']} m of timber ({s['timber_waste'] * 100:.0f}% offcuts), {s['sheets']} sheets, "
          f"about {s['total']:,.0f} {s['currency']} at example prices.\nWrote {out}")
    return 0


def cmd_video(a):
    shed, checks = analyse(a.spec)
    if checks.failed:
        raise SpecError("this shed fails its checks; fix it before filming it")
    draft = analyse(a.draft) if a.draft else None
    if draft and not draft[1].failed:
        raise SpecError("the draft passes every check, so there is nothing to show being fixed")
    out = Path(a.out)
    page = web.film((shed, checks, CutList(shed, checks)), draft and (*draft, None))
    job = {"stills": a.stills} if a.stills else {"video": out.name}
    for path in web.shoot(page, out.parent, job, log=print):
        print(f"wrote {path} ({path.stat().st_size / 1e6:.1f} MB)")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="shedwright", description="Design sheds that can actually be built.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(required=True)
    c = sub.add_parser("init", help="write a starter spec")
    c.add_argument("spec")
    c.set_defaults(run=cmd_init)
    c = sub.add_parser("check", help="run every check; exit code 1 if any fails")
    c.add_argument("spec")
    c.add_argument("--json", action="store_true")
    c.set_defaults(run=cmd_check)
    c = sub.add_parser("build", help="check, then write the 3D model, cut list, shopping list and plans")
    c.add_argument("spec")
    c.add_argument("-o", "--out", default="out")
    c.add_argument("--prices", help="JSON file in the format of shedwright/prices.json")
    c.add_argument("--no-render", action="store_true", help="skip hero.png and plans.pdf, which need Chrome or Edge")
    c.set_defaults(run=cmd_build)
    c = sub.add_parser("video", help="render a demo film; needs Chrome or Edge")
    c.add_argument("spec")
    c.add_argument("--draft", help="an earlier, failing spec to show being fixed")
    c.add_argument("-o", "--out", default="out/demo.mp4")
    c.add_argument("--stills", type=lambda s: [float(v) for v in s.split(",")], help="write PNG frames at these seconds instead")
    c.set_defaults(run=cmd_video)
    a = p.parse_args(argv)
    try:
        return a.run(a) or 0
    except (SpecError, ValueError, RuntimeError, OSError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
