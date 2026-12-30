"""Independent postconditions for space planning and an unpartitioned fixture."""

from pathlib import Path
import copy
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from planning import plan, verify_plan, solve_fixed, clear_region
from spatial import load, check_fixed
from shapely import LineString


class Planning(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shell = load(ROOT / "assets/office-shell.json")
        cls.report = plan(cls.shell, count=2, time_limit=20)
        cls.doc = cls.report["candidates"][0]["project"]

    def test_from_shell(self):
        self.assertFalse({"walls", "spaces", "openings"} & set(self.shell))
        self.assertEqual(self.report["status"], "feasible")
        self.assertEqual(len(self.report["candidates"]), 2)
        for proposal in self.report["candidates"]:
            doc = proposal["project"]
            check_fixed(self.shell, doc)
            self.assertEqual(len(doc["walls"]), 5)
            self.assertEqual(len(doc["openings"]), 2)
            self.assertEqual(len(proposal["paths"]), 9)
            self.assertGreaterEqual(proposal["areas"]["MEET"]["net_m2"], 14)
            self.assertGreaterEqual(proposal["areas"]["WORK"]["net_m2"], 29)
            free, starts = clear_region(doc, doc["layout_solution"]["fixtures"], 900)
            for path in proposal["paths"].values():
                self.assertEqual(path[0], [7500, 0])
                self.assertIn(tuple(path[1]), starts)
                self.assertTrue(free.covers(LineString(path[1:])))

    def test_shift_door_and_loss_of_entry(self):
        d = copy.deepcopy(self.doc)
        fixtures = d["layout_solution"]["fixtures"]
        d["openings"][0]["offset"] -= 200
        with self.assertRaises(ValueError):
            verify_plan(d, fixtures)
        d = copy.deepcopy(self.doc)
        d["openings"][1]["width"] = 600
        with self.assertRaises(ValueError):
            verify_plan(d, fixtures)
        d = copy.deepcopy(self.doc)
        with self.assertRaisesRegex(ValueError, "lower"):
            verify_plan(d, fixtures, 700)
        d["columns"][0]["polygon"] = [[100, 100], [200, 100], [200, 200], [100, 200]]
        with self.assertRaisesRegex(ValueError, "Locked"):
            check_fixed(self.shell, d)

    def test_north_door_with_reversed_wall_direction(self):
        from planning import partitions, opening_line
        from shapely import LineString

        shell = copy.deepcopy(self.shell)
        shell["shell"] = [[0, 0], [13000, 0], [13000, 8500], [0, 8500]]
        shell["entrances"] = [dict(id="north", a=[5500, 8500], b=[6800, 8500])]
        _, _, _, _, doc = next(partitions(__import__("spatial").normalize(shell)))
        door = doc["openings"][0]
        wall = next(w for w in doc["walls"] if w["id"] == door["wall"])
        self.assertLess(
            opening_line(wall, door).hausdorff_distance(
                LineString([[5500, 8500], [6800, 8500]])
            ),
            0.001,
        )

    def test_outcomes(self):
        source = copy.deepcopy(self.shell)
        source["brief"]["program"][0]["min_net_m2"] = 90
        self.assertEqual(plan(source)["status"], "infeasible")
        self.assertEqual(plan(self.shell, time_limit=0)["status"], "timeout")
        self.assertEqual(plan({})["status"], "insufficient_data")
        source = copy.deepcopy(self.shell)
        source["column_inventory_complete"] = False
        self.assertEqual(plan(source)["status"], "insufficient_data")

    def test_preset_never_overrides_failed_access(self):
        methods = solve_fixed(
            load(ROOT / "assets/studio32.json"),
            methods=("preset", "rules", "cp-sat"),
            time_limit=10,
        )
        self.assertEqual([m["method"] for m in methods], ["preset", "rules", "cp-sat"])
        self.assertNotEqual(methods[0]["status"], "feasible")
        self.assertTrue(all(m["status"] == "feasible" for m in methods[1:]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
