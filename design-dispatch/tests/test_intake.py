"""Inside-face survey, constrained studies, selected bills and revision safeguards."""

import copy, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from intake import prepare
from spatial import load, check_fixed, normalize
from planning import partitions
from takeoff import ledger
from revision_report import survey_breakdown, changes


class Intake(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        src = load(ROOT / "assets/office-shell.json")
        src.update(
            shell=[[0, 0], [10800, 0], [10800, 9000], [0, 9000]],
            entrances=[dict(id="MAIN", a=[0, 5700], b=[0, 6900])],
            columns=[
                dict(
                    id="C1",
                    polygon=[[6000, 5200], [6400, 5200], [6400, 5600], [6000, 5600]],
                )
            ],
            rates=dict(oak=285, carpet=145, paint=42),
        )
        cls.src = copy.deepcopy(src)
        opts = dict(
            shell_basis="inside",
            source="Synthetic interior survey",
            quantity_policy=dict(floor="net", paint="partitions", length="inside"),
            divider_study=dict(
                axis="y",
                flipped=False,
                coordinates_mm=[3350, 3550],
                door_offsets_mm=[1260],
            ),
            protect=[
                "height",
                "brief",
                "rates",
                "assemblies",
                "column_inventory_complete",
            ],
        )
        cls.prepared = prepare(src, opts)
        assert src == cls.src
        cls.a, cls.b = [item[-1] for item in partitions(cls.prepared)]

    def test_survey_kept(self):
        d = self.prepared
        self.assertEqual(d["shell"][0], [-60, -60])
        self.assertEqual(d["survey_faces"]["shell"], self.src["shell"])
        self.assertEqual(d["survey_faces"]["entrances"][0]["a"], [0, 5700])
        self.assertEqual(d["entrances"][0]["a"], [-60, 5700])
        self.assertEqual(self.a["walls"][-1]["a"], [-60, 3350])
        self.assertEqual(self.b["walls"][-1]["a"], [-60, 3550])
        self.assertEqual(self.a["openings"][-1]["offset"], 1260)

    def test_measurement_vs_manual(self):
        a, b = ledger(self.a), ledger(self.b)
        self.assertEqual(
            survey_breakdown(self.a, a["rooms"]),
            dict(available_m2=97.2, partition_m2=1.08, columns_m2=0.16, net_m2=95.96),
        )
        self.assertEqual(a["rooms"]["MEET"]["net_m2"], 35.64)
        self.assertEqual(b["rooms"]["WORK"]["net_m2"], 58.16)
        self.assertEqual(a["walls"]["P"]["length_mm"], 10920)
        self.assertEqual(a["walls"]["P"]["finish_length_mm"], 10800)
        self.assertEqual(a["bill"][-1]["component_ids"], ["P"])
        self.assertEqual(a["bill"][-1]["quantity_m2"], 66.88)
        self.assertEqual(a["total"], 21712.76)
        self.assertEqual(b["total"], 22015.16)
        self.assertAlmostEqual(b["total"] - a["total"], 10.8 * 0.2 * (285 - 145))

    def test_reject_scope_drift(self):
        d = copy.deepcopy(self.a)
        d["survey_faces"]["entrances"][0]["a"][1] += 50
        with self.assertRaisesRegex(ValueError, "surveyed"):
            normalize(d)
        d = copy.deepcopy(self.a)
        d["rates"]["paint"] = 39
        with self.assertRaisesRegex(ValueError, "Locked"):
            check_fixed(self.a, d)
        d = copy.deepcopy(self.a)
        d["quantity_policy"]["paint"] = "all"
        with self.assertRaisesRegex(ValueError, "Inside length"):
            ledger(d)
        d = copy.deepcopy(self.a)
        d["column_inventory_complete"] = False
        with self.assertRaisesRegex(ValueError, "Net area"):
            ledger(d)
        d = copy.deepcopy(self.a)
        d["spaces"][0]["inside"] = d["spaces"][0]["polygon"]
        with self.assertRaisesRegex(ValueError, "measured"):
            normalize(d)

    def test_opening_obstructed_on_one_side_only(self):
        from planning import plan, verify_plan
        from dispatch import move

        d = plan(load(ROOT / "assets/office-shell.json"), count=1, time_limit=20)[
            "candidates"
        ][0]["project"]
        d = move(d, "P", 300)
        opening = d["openings"][-1]
        opening["width"] = 1050
        f = d["layout_solution"]["fixtures"]
        swing = verify_plan(d, f)["door_swing"]["DOOR-P"]
        self.assertEqual(swing["blocked"], ["WORK"])
        self.assertEqual(swing["available"], ["MEET"])
        opening["swing_into"] = "WORK"
        with self.assertRaisesRegex(ValueError, "door_approach"):
            verify_plan(d, f)
        opening["swing_into"] = "MEET"
        self.assertEqual(verify_plan(d, f)["door_swing"]["DOOR-P"]["specified"], "MEET")

    def test_incomplete_or_malformed_options(self):
        with self.assertRaises(ValueError):
            prepare(self.src, {"shell_basis": "inside"})
        with self.assertRaises(ValueError):
            prepare(self.prepared, {"shell_basis": "inside", "source": "test"})
        d = copy.deepcopy(self.prepared)
        d["brief"]["divider_study"]["coordinates_mm"] = [float("nan")]
        with self.assertRaises(ValueError):
            list(partitions(d))
        with self.assertRaises(ValueError):
            changes(
                {"project_id": "a", "revision": "R1"},
                {"project_id": "b", "revision": "R1"},
            )


if __name__ == "__main__":
    unittest.main()
