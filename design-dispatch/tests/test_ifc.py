"""Run with the isolated dev interpreter: python -B -X utf8 test_ifc.py."""

import copy
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import ifcopenshell

from ifc_io import export_ifc, read_ifc, verify_ifc


def sample():
    return {
        "project_id": "synthetic-ifc-test",
        "project": "Synthetic IFC test",
        "units": "mm",
        "levels": [
            {"id": "G", "name": "Ground", "elevation": 0, "height": 3000},
            {"id": "U", "name": "Upper", "elevation": 3200, "height": 2800},
        ],
        "walls": [
            {
                "id": "W1",
                "a": [0, 0],
                "b": [5000, 0],
                "thickness": 150,
                "level": "G",
                "material": "brick",
            },
            {
                "id": "W2",
                "a": [0, 0],
                "b": [0, 4000],
                "thickness": 100,
                "level": "U",
                "material": "gypsum",
            },
        ],
        "openings": [
            {"id": "D1", "wall": "W1", "offset": 800, "width": 900, "height": 2100}
        ],
        "columns": [
            {
                "id": "C1",
                "polygon": [[100, 100], [350, 100], [350, 350], [100, 350]],
                "level": "U",
                "material": "concrete",
            }
        ],
        "spaces": [
            {
                "id": "R1",
                "name": "Room",
                "polygon": [[0, 0], [4000, 0], [4000, 3000], [0, 3000]],
                "level": "U",
            }
        ],
    }


class IfcExchangeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "synthetic.ifc"
        self.doc = sample()
        export_ifc(self.doc, self.path)

    def mutate(self, change):
        f = ifcopenshell.open(str(self.path))
        change(f)
        f.write(str(self.path))
        with self.assertRaisesRegex(ValueError, "IFC verification failed") as caught:
            verify_ifc(self.doc, self.path)
        return str(caught.exception)

    def test_multilevel_native_reopen_and_stable_ids(self):
        data = read_ifc(self.path)
        self.assertEqual(data["schema"], "IFC4")
        self.assertEqual(data["units"], "mm")
        self.assertEqual(data["levels"]["U"]["elevation"], 3200)
        self.assertEqual(data["levels"]["U"]["height"], 2800)
        self.assertEqual(data["walls"]["W2"]["level"], "U")
        self.assertEqual(data["columns"]["C1"]["level"], "U")
        self.assertEqual(data["spaces"]["R1"]["level"], "U")
        self.assertEqual(data["openings"]["D1"]["wall"], "W1")
        self.assertEqual(data["openings"]["D1"]["door_width"], 900)
        self.assertEqual(data["walls"]["W1"]["material"], "brick")
        verify_ifc(self.doc, self.path)
        edited = copy.deepcopy(self.doc)
        edited["walls"][0]["a"] = [200, 0]
        edited["walls"][0]["b"] = [5200, 0]
        edited["openings"][0]["width"] = 1000
        edited["walls"][0]["material"] = "stone"
        other = self.path.with_name("edited.ifc")
        export_ifc(edited, other)
        reread = read_ifc(other)
        self.assertEqual(reread["walls"]["W1"]["a"], [200, 0])
        self.assertEqual(reread["openings"]["D1"]["door_width"], 1000)
        self.assertEqual(reread["walls"]["W1"]["material"], "stone")
        self.assertEqual(data["walls"]["W1"]["guid"], reread["walls"]["W1"]["guid"])
        self.assertEqual(
            data["openings"]["D1"]["door_guid"], reread["openings"]["D1"]["door_guid"]
        )
        verify_ifc(edited, other)

    def test_tampered_wall_placement_rejected(self):
        def change(f):
            wall = next(w for w in f.by_type("IfcWall") if w.Name == "W1")
            wall.ObjectPlacement.RelativePlacement.Location.Coordinates = (
                300.0,
                0.0,
                0.0,
            )

        self.assertIn("/walls/W1", self.mutate(change))

    def test_tampered_door_width_rejected(self):
        def change(f):
            door = f.by_type("IfcDoor")[0]
            door.OverallWidth = 750.0

        self.assertIn("/openings/D1", self.mutate(change))

    def test_tampered_material_rejected(self):
        def change(f):
            wall = next(w for w in f.by_type("IfcWall") if w.Name == "W1")
            assoc = next(
                r for r in wall.HasAssociations if r.is_a("IfcRelAssociatesMaterial")
            )
            assoc.RelatingMaterial.Name = "plastic"

        self.assertIn("/walls/W1", self.mutate(change))

    def test_unmapped_field_paths(self):
        doc = sample()
        doc["rates"] = {"brick": 20}
        doc["walls"][0]["mystery"] = 1
        info = export_ifc(doc, self.path.with_name("extra.ifc"))
        self.assertEqual(info["unmapped"], ["/rates", "/walls/0/mystery"])


if __name__ == "__main__":
    unittest.main()
