"""Synthetic IFC4 preserving merge test. Requires PYTHONPATH containing scripts/."""

import copy
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import ifcopenshell
import ifcopenshell.guid
import ifc_io
import spatial

from merge_ifc import merge_ifc, validate_schema


def project():
    return {
        "project_id": "synthetic-ifc-merge",
        "project": "Synthetic IFC merge",
        "revision": "R1",
        "units": "mm",
        "height": 3000,
        "walls": [
            {
                "id": "P",
                "a": [3000, 0],
                "b": [3000, 4000],
                "thickness": 120,
                "material": "plaster",
            }
        ],
        "openings": [
            {"id": "D1", "wall": "P", "offset": 500, "width": 900, "height": 2100}
        ],
        "spaces": [
            {
                "id": "A",
                "name": "Left",
                "polygon": [[0, 0], [3000, 0], [3000, 4000], [0, 4000]],
            },
            {
                "id": "B",
                "name": "Right",
                "polygon": [[3000, 0], [6000, 0], [6000, 4000], [3000, 4000]],
            },
        ],
        "columns": [],
    }


class PreservingMergeTest(unittest.TestCase):
    def test_shared_wall_door_spaces_and_manual_ifc_objects(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            root = Path(directory)
            baseline = project()
            source, merged = root / "source.ifc", root / "merged.ifc"
            ifc_io.export_ifc(baseline, source)
            f = ifcopenshell.open(str(source))
            wall = next(w for w in f.by_type("IfcWall") if w.Name == "P")
            prop = f.createIfcPropertySingleValue(
                "ManualNote", None, f.createIfcText("Keep this review"), None
            )
            pset = f.createIfcPropertySet(
                ifcopenshell.guid.new(), wall.OwnerHistory, "UserReview", None, [prop]
            )
            rel = f.createIfcRelDefinesByProperties(
                ifcopenshell.guid.new(), wall.OwnerHistory, None, None, [wall], pset
            )
            manual = f.create_entity(
                "IfcDocumentInformation",
                Identification="manual-1",
                Name="Unrelated record",
            )
            manual_material = f.createIfcMaterial("Unrelated material")
            description = (
                "Reviewer prefix | DesignDispatch:"
                + spatial.digest(spatial.normalize(baseline))
                + " | reviewer suffix"
            )
            f.by_type("IfcProject")[0].Description = description
            f.write(str(source))
            ifc_io.verify_ifc(baseline, source)
            updated = copy.deepcopy(baseline)
            updated["walls"][0]["a"] = [3300, 0]
            updated["walls"][0]["b"] = [3300, 4000]
            updated["walls"][0]["material"] = "stone"
            updated["openings"][0]["width"] = 1000
            for space in updated["spaces"]:
                for point in space["polygon"]:
                    if point[0] == 3000:
                        point[0] = 3300
            report = merge_ifc(source, merged, baseline, updated)
            self.assertEqual(report["delta"], [300.0, 0.0])
            self.assertEqual(report["resized_openings"], ["D1"])
            self.assertEqual(set(report["updated_spaces"]), {"A", "B"})
            reread = ifc_io.verify_ifc(updated, merged)
            self.assertEqual(reread["walls"]["P"]["material"], "stone")
            self.assertEqual(reread["openings"]["D1"]["width"], 1000)
            native = ifcopenshell.open(str(merged))
            self.assertEqual(native.by_guid(pset.GlobalId).Name, "UserReview")
            self.assertEqual(
                native.by_guid(rel.GlobalId).RelatingPropertyDefinition.GlobalId,
                pset.GlobalId,
            )
            self.assertEqual(native.by_id(manual.id()).Name, "Unrelated record")
            self.assertEqual(
                native.by_id(manual_material.id()).Name, "Unrelated material"
            )
            self.assertEqual(native.by_guid(wall.GlobalId).GlobalId, wall.GlobalId)
            expected_digest = spatial.digest(spatial.normalize(updated))
            self.assertEqual(
                native.by_type("IfcProject")[0].Description,
                "Reviewer prefix | DesignDispatch:"
                + expected_digest
                + " | reviewer suffix",
            )
            self.assertEqual(validate_schema(merged)["issues"], 0)
            self.assertTrue(source.is_file() and merged.is_file())
            with self.assertRaises(FileExistsError):
                merge_ifc(source, merged, baseline, updated)

    def test_rejects_unrelated_change_and_tampered_baseline(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            root = Path(directory)
            baseline = project()
            source = root / "source.ifc"
            ifc_io.export_ifc(baseline, source)
            updated = copy.deepcopy(baseline)
            updated["walls"][0]["a"] = [3300, 0]
            updated["walls"][0]["b"] = [3300, 4000]
            for space in updated["spaces"]:
                for point in space["polygon"]:
                    if point[0] == 3000:
                        point[0] = 3300
            updated["spaces"][0]["polygon"][0] = [-100, 0]
            with self.assertRaisesRegex(
                ValueError, "common-edge|does not share|polygon"
            ):
                merge_ifc(source, root / "bad.ifc", baseline, updated)
            self.assertFalse((root / "bad.ifc").exists())
            good = copy.deepcopy(updated)
            good["spaces"][0]["polygon"][0] = [0, 0]
            f = ifcopenshell.open(str(source))
            wall = f.by_type("IfcWall")[0]
            wall.ObjectPlacement.RelativePlacement.Location.Coordinates = (
                3200.0,
                2000.0,
                0.0,
            )
            f.write(str(source))
            with self.assertRaisesRegex(ValueError, "IFC verification failed"):
                merge_ifc(source, root / "tampered.ifc", baseline, good)
            self.assertFalse((root / "tampered.ifc").exists())

    def test_stale_room_edge_and_idempotent_merge(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            root = Path(directory)
            baseline = project()
            baseline["walls"][0]["a"] = [3300, 0]
            baseline["walls"][0]["b"] = [3300, 4000]
            source = root / "source.ifc"
            ifc_io.export_ifc(baseline, source)
            updated = copy.deepcopy(baseline)
            for space in updated["spaces"]:
                for point in space["polygon"]:
                    if point[0] == 3000:
                        point[0] = 3300
            repaired = root / "repaired.ifc"
            report = merge_ifc(source, repaired, baseline, updated)
            self.assertEqual(report["delta"], [0.0, 0.0])
            self.assertEqual(set(report["updated_spaces"]), {"A", "B"})
            ifc_io.verify_ifc(updated, repaired)
            repeated = root / "repeated.ifc"
            report2 = merge_ifc(repaired, repeated, updated, updated)
            self.assertIsNone(report2["wall"])
            self.assertEqual(report2["updated_spaces"], [])
            ifc_io.verify_ifc(updated, repeated)


if __name__ == "__main__":
    unittest.main()
