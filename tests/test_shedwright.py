"""Run with: python -m unittest discover tests"""
import contextlib
import io
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from shedwright import web  # noqa: E402
from shedwright.__main__ import main  # noqa: E402
from shedwright.checks import run  # noqa: E402
from shedwright.cutlist import KERF, CutList, pack_lengths, pack_sheets  # noqa: E402
from shedwright.frame import build  # noqa: E402
from shedwright.geom import Member, clash, rect  # noqa: E402
from shedwright.spec import SpecError, load_spec, make_spec  # noqa: E402

EXAMPLE = ROOT / "examples" / "garden-shed"
GABLE = {"size": {"width": 5000, "depth": 3600, "wall_height": 2300}, "roof": {"type": "gable", "pitch": 30},
         "floor": {"anchors": 12}}


def status(checks, key):
    return {r["status"] for r in checks.results if r["id"] == key}


class Geometry(unittest.TestCase):
    def box(self, x, y, z, w=100, d=100, h=100):
        return Member("stud", 4, "z", [rect(x, y, x + w, y + d)], z, z + h, "45x95").finish()

    def test_clash_depth(self):
        self.assertAlmostEqual(clash(self.box(0, 0, 0), self.box(90, 0, 0)), 10)
        self.assertEqual(clash(self.box(0, 0, 0), self.box(100, 0, 0)), 0)

    def test_both_roofs_are_buildable(self):
        for user in ({"floor": {"anchors": 6}}, GABLE):
            checks = run(build(make_spec(user)))
            self.assertEqual([r["title"] for r in checks.failed], [])

    def test_a_moved_stud_is_caught(self):
        shed = build(make_spec())
        rafter = shed.role("rafter")[2]
        rafter.parts = [[(a, b - 20) for a, b in p] for p in rafter.parts]
        rafter.finish()
        self.assertEqual(status(run(shed), "clash"), {"fail"})

    def test_a_missing_bearer_is_caught(self):
        shed = build(make_spec())
        shed.members = [m for m in shed.members if m.role != "bearer"]
        self.assertEqual(status(run(shed), "support"), {"fail"})

    def test_a_missing_stud_leaves_a_floating_joint(self):
        shed = build(make_spec({"openings": []}))
        joint = max(m.box[1][0] for m in shed.role("sheathing") if m.wall == "back" and m.box[0][0] == 0)
        shed.members = [m for m in shed.members if not (m.role == "stud" and m.wall == "back" and m.box[0][0] < joint < m.box[1][0])]
        self.assertEqual(status(run(shed), "joints"), {"fail"})


class Structure(unittest.TestCase):
    def test_beam_matches_hand_calculation(self):
        checks = run(build(make_spec()))
        # 45x145, 3 m span, 0.2 dead + 0.8 live kN/m. M = 1.47 x 3^2 / 8 = 1.654 kNm, W = 157.7 cm3,
        # stress 10.49 N/mm2 against 0.9 x 1.1 x 24 / 1.3 x (150/145)^0.2 = 18.40.
        # Deflection 5 x 1.16 x 3000^4 / (384 x 11000 x 1143.2 cm4) = 9.73 mm against 15 mm.
        ratio, mode = checks.beam("45x145", 3000, 0.2, 0.8, 0.9, 200)
        self.assertEqual(mode, "deflection")
        self.assertAlmostEqual(ratio, 9.73 / 15, places=2)
        ratio, mode = checks.beam("45x145", 3000, 0.2, 0.8, 0.9, 1)
        self.assertAlmostEqual(ratio, 10.49 / 18.40, places=2)

    def test_more_snow_needs_a_bigger_rafter(self):
        checks = run(build(make_spec({"site": {"snow": 4.0}, "roof": {"rafter": "45x120"}})))
        fix = next(r["fix"] for r in checks.results if r["id"] == "rafter")
        again = run(build(make_spec({"site": {"snow": 4.0}, "roof": {"rafter": fix["value"]}})))
        self.assertEqual(status(again, "rafter"), {"pass"})

    def test_unconfirmed_loads_stay_flagged(self):
        self.assertEqual(status(run(build(make_spec())), "loads"), {"warn"})


class Cutting(unittest.TestCase):
    def test_bars_hold_their_cuts(self):
        bars = pack_lengths([(2900, "a")] * 5 + [(1400, "b")] * 3 + [(700, "c")] * 4)
        self.assertEqual(sum(len(b["cuts"]) for b in bars), 12)
        for b in bars:
            self.assertLessEqual(sum(c[0] for c in b["cuts"]) + KERF * (len(b["cuts"]) - 1), b["stock"])

    def test_sheets_do_not_overlap(self):
        shed = build(make_spec(GABLE))
        pieces = [(max(m.length, m.width), min(m.length, m.width), m.id, True) for m in shed.role("sheathing")]
        sheets = pack_sheets(pieces)
        self.assertEqual(sum(len(s["cuts"]) for s in sheets), len(pieces))
        for s in sheets:
            for i, (x, y, a, b, _) in enumerate(s["cuts"]):
                self.assertTrue(x >= 0 and y >= 0 and x + a <= 2501 and y + b <= 1251)
                for q, r, c, d, _ in s["cuts"][i + 1:]:
                    self.assertTrue(x + a <= q or q + c <= x or y + b <= r or r + d <= y)

    def test_every_timber_piece_is_bought(self):
        shed = build(make_spec())
        cuts = CutList(shed, run(shed))
        placed = sum(len(b["cuts"]) for v in cuts.bars.values() for b in v) + sum(len(s["cuts"]) for v in cuts.sheets.values() for s in v)
        self.assertEqual(placed, sum(r["qty"] for r in cuts.rows))

    def test_rafter_length(self):
        shed = build(make_spec())
        run_ = shed.D + 2 * shed.ov
        want = run_ / math.cos(shed.p) + shed.rd * math.tan(shed.p)
        self.assertAlmostEqual(shed.role("rafter")[0].length, want, delta=0.5)


class Specs(unittest.TestCase):
    def test_mistakes_are_named(self):
        for user, word in (({"rooof": {}}, "rooof"), ({"size": {"width": 90000}}, "size.width"),
                           ({"openings": [{"type": "door", "wall": "front", "at": 10, "width": 900, "height": 1950}]}, "135 mm"),
                           ({"openings": [{"type": "door", "wall": "back", "at": 500, "width": 900, "height": 2000}]}, "wall_height")):
            with self.assertRaises(SpecError) as caught:
                build(make_spec(user))
            self.assertIn(word, str(caught.exception))

    def test_example_draft_fails_and_final_passes(self):
        self.assertEqual(len(run(build(load_spec(EXAMPLE / "draft.json"))).failed), 3)
        self.assertEqual(run(build(load_spec(EXAMPLE / "shed.json"))).failed, [])


class CommandLine(unittest.TestCase):
    def call(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            return main([str(a) for a in args]), out.getvalue()

    def test_no_cut_list_until_checks_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            self.assertEqual(self.call("build", EXAMPLE / "shed.json", "-o", out, "--no-render")[0], 0)
            self.assertTrue((out / "cutlist.csv").exists() and (out / "plans.html").exists())
            self.assertEqual(self.call("build", EXAMPLE / "draft.json", "-o", out, "--no-render")[0], 1)
            self.assertFalse((out / "cutlist.csv").exists() or (out / "plans.html").exists())
            self.assertTrue((out / "model.html").exists())

    def test_json_report(self):
        code, text = self.call("check", EXAMPLE / "draft.json", "--json")
        self.assertEqual((code, json.loads(text)["ok"]), (1, False))

    def test_names_cannot_break_out_of_the_page(self):
        shed = build(make_spec({"name": "</script><b>x"}))
        page = web.viewer(shed, run(shed))
        self.assertNotIn("</script><b>", page)


if __name__ == "__main__":
    unittest.main()
