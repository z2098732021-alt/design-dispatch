import copy
import json
import unittest
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from layout import solve_room, verify_room


ASSET = Path(__file__).resolve().parents[1] / "assets/studio32.json"


def studio():
    return json.loads(ASSET.read_text(encoding="utf-8"))


class LayoutTest(unittest.TestCase):
    def test_studio32_both_methods_and_independent_recheck(self):
        doc = studio()
        for room in ("A", "B"):
            for method in ("rules", "cp-sat"):
                with self.subTest(room=room, method=method):
                    result = solve_room(doc, room, method=method, time_limit=3)
                    self.assertEqual(
                        result["status"], "feasible", result["diagnostics"]
                    )
                    self.assertEqual(len(result["paths"]), 4)
                    self.assertTrue(verify_room(doc, room, result["fixtures"])["valid"])

    def test_seat_count_changes_fixture_count(self):
        doc = studio()
        doc["spaces"][1]["seats"] = 2
        result = solve_room(doc, "B", method="cp-sat")
        self.assertEqual(result["status"], "feasible")
        self.assertEqual(sum(f["kind"] == "task_chair" for f in result["fixtures"]), 2)
        doc["spaces"][1]["seats"] = 4
        self.assertEqual(verify_room(doc, "B", result["fixtures"])["status"], "invalid")

    def test_door_shift_invalidates_old_arrangement(self):
        doc = studio()
        fit = solve_room(doc, "B", method="cp-sat")
        self.assertEqual(fit["status"], "feasible")
        # The new north-wall approach overlaps the solved desk row.
        doc["openings"][1] = {"id": "D1", "wall": "N", "offset": 3500, "width": 900}
        self.assertFalse(verify_room(doc, "B", fit["fixtures"])["valid"])

    def test_column_hole_and_collision(self):
        doc = studio()
        result = solve_room(doc, "B")
        chair = next(f for f in result["fixtures"] if f["kind"] == "task_chair")
        x, y = chair["x_mm"], chair["y_mm"]
        doc["columns"] = [{"x_mm": x, "y_mm": y, "width_mm": 200, "depth_mm": 200}]
        self.assertIn(
            "column", ":".join(verify_room(doc, "B", result["fixtures"])["issues"])
        )
        doc2 = studio()
        doc2["spaces"][1]["holes"] = [
            [[x, y], [x + 200, y], [x + 200, y + 200], [x, y + 200]]
        ]
        self.assertFalse(verify_room(doc2, "B", result["fixtures"])["valid"])
        doc2["spaces"][1]["holes"] = [
            [[3800, 1000], [4100, 1000], [4100, 1300], [3800, 1300]]
        ]
        self.assertEqual(solve_room(doc2, "B")["status"], "feasible")
        doc3 = studio()
        doc3["columns"] = [
            {"x_mm": 3800, "y_mm": 1000, "width_mm": 300, "depth_mm": 300}
        ]
        self.assertEqual(solve_room(doc3, "B")["status"], "feasible")
        dup = copy.deepcopy(result["fixtures"])
        dup[1]["x_mm"] = dup[0]["x_mm"]
        dup[1]["y_mm"] = dup[0]["y_mm"]
        self.assertIn("collision", ":".join(verify_room(studio(), "B", dup)["issues"]))

    def test_statuses_are_distinct(self):
        doc = studio()
        self.assertEqual(solve_room(doc, "B", time_limit=1e-9)["status"], "timeout")
        self.assertEqual(solve_room(doc, "B", max_path_retries=0)["status"], "unknown")
        doc["openings"] = []
        self.assertEqual(solve_room(doc, "B")["status"], "insufficient_data")
        tiny = studio()
        tiny["spaces"][0]["polygon"] = [[0, 0], [1000, 0], [1000, 1000], [0, 1000]]
        tiny["openings"] = [{"id": "T", "wall": "TW", "offset": 0, "width": 900}]
        tiny["walls"] = [{"id": "TW", "a": [0, 0], "b": [1000, 0], "thickness": 100}]
        self.assertEqual(solve_room(tiny, "A")["status"], "infeasible")


if __name__ == "__main__":
    unittest.main()
