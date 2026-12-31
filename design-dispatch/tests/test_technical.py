"""Recompute the ledger from geometry, check native DXF structure and unpriced work."""

import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
import ezdxf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from spatial import load
from takeoff import basis, ledger, verify_ledger
from detail_sheets import write_dxf, check_dxf, profiles
from planning import partitions
from spatial import normalize


class Technical(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = next(partitions(normalize(load(ROOT / "assets/office-shell.json"))))[
            -1
        ]

    def test_both_faces(self):
        q = ledger(self.doc)
        part = q["walls"]["P"]
        self.assertEqual(part["openings"][0]["id"], "DOOR-P")
        self.assertEqual(part["net_finish_m2"], 40.48)
        self.assertEqual(q["bill"][-1]["quantity_m2"], 146.08)
        self.assertEqual(q["total"], 17381.34)
        d = copy.deepcopy(self.doc)
        d["openings"][1]["width"] += 50
        self.assertEqual(ledger(d)["bill"][-1]["quantity_m2"], 145.86)

    def test_missing_price_never_zero(self):
        d = copy.deepcopy(self.doc)
        del d["price_basis"]
        q = ledger(d)
        self.assertEqual(set(q["missing_rates"]), {"paint", "carpet", "oak"})
        self.assertIsNone(q["total"])
        self.assertIsNone(q["bill"][0]["cost"])
        d["rate_sources"] = {
            "paint": dict(
                source="Class rate card",
                locator="Table 2",
                amount=38,
                unit="m2",
                date="2026-01-01",
                tax="included",
                currency="CNY",
            )
        }
        self.assertEqual(basis(d, "paint")[0], 38)
        d["rate_sources"]["paint"]["amount"] = 37
        self.assertIsNone(basis(d, "paint")[0])
        d["rates"]["paint"] = 0
        self.assertIsNone(basis(d, "paint")[0])

    def test_specification(self):
        d = copy.deepcopy(self.doc)
        self.assertEqual(profiles(d, ledger(d))["P"]["layers"][-1]["end_mm"], 100)
        d["assemblies"]["P"]["layers"][0]["thickness_mm"] = 16
        with self.assertRaisesRegex(ValueError, "thickness"):
            profiles(d, ledger(d))
        d = copy.deepcopy(self.doc)
        d["walls"][-1]["material"] = "replacement"
        with self.assertRaisesRegex(ValueError, "changed wall material"):
            profiles(d, ledger(d))

    def test_real_dxf_geometry(self):
        d = self.doc
        q = ledger(d)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "technical.dxf"
            write_dxf(path, d, q)
            self.assertEqual(check_dxf(path, d, q)["polygons"], 10)
            drawing = ezdxf.readfile(path)
            drawing.modelspace().query('LWPOLYLINE[layer=="DOOR"]').first.translate(
                5, 0, 0
            )
            drawing.save()
            with self.assertRaisesRegex(ValueError, "Elevation changed"):
                check_dxf(path, d, q)

    def test_rate_and_csv_integrity(self):
        import subprocess

        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            src = tmp / "proj.json"
            d = copy.deepcopy(self.doc)
            del d["price_basis"]
            src.write_text(json.dumps(d), encoding="utf8")
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-X",
                    "utf8",
                    ROOT / "modules/studio/run.py",
                    src,
                    tmp / "studio",
                ],
                check=True,
            )
            q = verify_ledger(tmp, d)
            self.assertIsNone(q["total"])
            self.assertEqual(load(tmp / "studio/report.json")["status"], "review")
            path = tmp / "studio/quantities.csv"
            path.write_text(
                path.read_text(encoding="utf-8-sig").replace("146.08", "147.08"),
                encoding="utf-8-sig",
            )
            with self.assertRaisesRegex(ValueError, "mismatch"):
                verify_ledger(tmp, d)


if __name__ == "__main__":
    unittest.main(verbosity=2)
