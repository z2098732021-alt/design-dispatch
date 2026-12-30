"""Rebuild study evidence and reject stale or misleading presentations."""

import copy
import sys
from pathlib import Path
import unittest
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from concepts import compare, concept, render
from planning import plan, save_plan
from spatial import load
from public_space import evaluate
from shapely import Point, Polygon


class Concepts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = load(ROOT / "assets/office-shell.json")
        cls.report = plan(cls.source, count=2, time_limit=25)
        cls.items = cls.report["candidates"]
        cls.first = cls.items[0]["project"]

    def test_remeasure(self):
        items = copy.deepcopy(self.items)
        for it in items:
            it["areas"] = {}
            it["paths"] = {}
        rows, _ = compare(self.source, items)
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(set(r["organization"] for r in rows.values())), 2)
        for row in rows.values():
            self.assertEqual(len(row["routes"]), 9)
            self.assertEqual(
                {l["layer"] for l in row["lights"]}, {"ambient", "task", "accent"}
            )
            self.assertTrue(
                all(
                    Polygon(self.source["shell"]).contains(Point(l["xyz_mm"][:2]))
                    for l in row["lights"]
                )
            )
            self.assertGreaterEqual(row["areas"]["office"], 29)
            self.assertGreater(row["metrics"]["visitor_m"], 0)
        with self.assertRaisesRegex(ValueError, "Duplicate organization"):
            compare(self.source, [items[0], items[0]])

    def test_falsification(self):
        for field, value in [("revision", "R3"), ("columns", []), ("requirements", [])]:
            with self.subTest(field):
                with self.assertRaises(ValueError):
                    concept(self.source, dict(self.first, **{field: value}))
        d = copy.deepcopy(self.first)
        d["spaces"][0]["inside"] = d["spaces"][0]["polygon"]
        with self.assertRaises(ValueError):
            concept(self.source, d)
        d = copy.deepcopy(self.source)
        del d["brief"]["references"]
        with self.assertRaisesRegex(ValueError, "observations"):
            concept(d, self.first)
        d = copy.deepcopy(self.first)
        d["layout_solution"]["fixtures"][0]["x_mm"] = -10
        with self.assertRaises(ValueError):
            concept(self.source, d)

    def test_blind_and_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "plans"
            out = Path(tmp) / "out"
            source = copy.deepcopy(self.source)
            report = copy.deepcopy(self.report)
            for d in [source] + [it["project"] for it in report["candidates"]]:
                d["brief"]["site"] = "<script>bad()</script>"
            save_plan(source, folder, report)
            html = render(folder, out, 5).read_text(encoding="utf8")
            self.assertNotIn("<script>", html)
            self.assertIn("&lt;script&gt;", html)
            self.assertNotIn(source["project"], html)
            self.assertNotIn("V1", html)
            self.assertNotIn("cp-sat", html)
            self.assertEqual(html.count("<article>"), 2)
            self.assertFalse(load(out / "trace.json")["approved"])
            with self.assertRaises(ValueError):
                render(folder, out)
            (folder / "V1.json").write_text("{}", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "changed"):
                render(folder, Path(tmp) / "new")

    def test_shared_cases(self):
        garden, exhibit, retail = load(ROOT / "assets/public-space.json")
        self.assertEqual(evaluate(garden)["open_m2"], 49)
        self.assertEqual(evaluate(exhibit)["routes"]["visit"]["stops"], 3)
        self.assertEqual(evaluate(retail)["open_m2"], 45.36)
        retail["routes"][0]["width_mm"] = 1801
        exhibit["routes"][0]["stops"].reverse()
        garden["footprints"][0]["polygon"] = garden["holes"][0]
        for d in (garden, exhibit, retail):
            with self.assertRaises(ValueError):
                evaluate(d)


if __name__ == "__main__":
    unittest.main(verbosity=2)
