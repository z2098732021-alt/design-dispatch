"""Native integration tests. Run with the isolated development Python."""

import copy
import json
import math
import uuid
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


HERE = Path(__file__).resolve().parent
BLENDER = Path(os.environ.get("DD_BLENDER") or shutil.which("blender") or "blender")
SCRIPT = HERE.parents[1] / "professional/blender_sync.py"
MUTATE = HERE / "mutate_blend.py"


def sample():
    return {
        "project_id": "synthetic-blender",
        "project": "Synthetic Blender",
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


def run_blender(script, *args, allowed=(0,)):
    result = subprocess.run(
        [
            str(BLENDER),
            "--background",
            "--factory-startup",
            "--disable-autoexec",
            "--python",
            str(script),
            "--",
            *map(str, args),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=45,
    )
    if result.returncode not in allowed:
        raise AssertionError(
            f"Blender exit {result.returncode}\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )
    return result


class BlenderSyncTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.doc = sample()
        cls.source_json = cls.root / "source.json"
        cls.source_json.write_text(
            json.dumps(cls.doc, ensure_ascii=False), encoding="utf-8"
        )
        cls.base = cls.root / "base.blend"
        cls.export_report = cls.root / "export.json"
        run_blender(
            SCRIPT,
            "export",
            "--json",
            cls.source_json,
            "--output-blend",
            cls.base,
            "--output-json",
            cls.export_report,
        )

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def read(self, path):
        report = self.root / (path.stem + uuid.uuid4().hex + "_read.json")
        run_blender(
            SCRIPT, "read", "--blend", path, "--output-json", report, allowed=(0, 2)
        )
        return json.loads(report.read_text(encoding="utf-8"))

    def mutate(self, action):
        path = self.root / (action + ".blend")
        run_blender(MUTATE, self.base, path, action)
        return self.read(path)

    def test_native_reopen_multilevel_and_wall_parts(self):
        result = self.read(self.base)
        self.assertEqual(result["diagnostics"], [])
        self.assertEqual(result["walls"]["W1"]["parts"], 2)
        self.assertEqual(result["walls"]["W2"]["level"], "U")
        self.assertEqual(result["columns"]["C1"]["level"], "U")
        self.assertEqual(result["openings"]["D1"]["wall"], "W1")
        self.assertAlmostEqual(result["openings"]["D1"]["width"], 900, places=2)
        self.assertEqual(result["walls"]["W1"]["material"], "brick")

    def test_manual_wall_and_door_move(self):
        result = self.mutate("move_wall_and_door")
        self.assertEqual(result["diagnostics"], [])
        self.assertAlmostEqual(result["walls"]["W1"]["a"][0], 200, places=2)
        self.assertAlmostEqual(result["openings"]["D1"]["offset"], 800, places=2)

    def test_manual_door_width_and_material_readback(self):
        door = self.mutate("change_door_width")
        self.assertAlmostEqual(door["openings"]["D1"]["width"], 1080, places=2)
        self.assertIn(
            "wall_door_gap_mismatch", {x["code"] for x in door["diagnostics"]}
        )
        material = self.mutate("change_material")
        self.assertEqual(material["walls"]["W1"]["material"], "stone")
        self.assertEqual(material["diagnostics"], [])
        plain = self.mutate("change_plain_material")
        self.assertEqual(plain["walls"]["W1"]["material"], "Stone")
        self.assertEqual(plain["diagnostics"], [])

    def test_duplicates_markers_parts_rotation_and_deformation_diagnosed(self):
        cases = {
            "duplicate_part": "duplicate_component",
            "remove_marker": "missing_marker",
            "move_one_part": "inconsistent_wall_parts",
            "rotate_wall": "invalid_wall_part",
            "deform_wall": "invalid_wall_part",
        }
        for action, code in cases.items():
            with self.subTest(action=action):
                got = self.mutate(action)
                self.assertIn(code, {x["code"] for x in got["diagnostics"]})
                self.assertTrue(
                    any(
                        x.get("object") for x in got["diagnostics"] if x["code"] == code
                    )
                )

    def test_single_door_follow_ambiguity(self):
        result = self.mutate("move_wall_only")
        self.assertIn(
            "ambiguous_door_follow", {x["code"] for x in result["diagnostics"]}
        )

    def test_changed_door_width_reconciles_on_merge(self):
        changed = self.root / "changed_door_width.blend"
        run_blender(MUTATE, self.base, changed, "change_door_width")
        measured = self.read(changed)
        edited = copy.deepcopy(self.doc)
        edited["openings"][0]["offset"] = measured["openings"]["D1"]["offset"]
        edited["openings"][0]["width"] = measured["openings"]["D1"]["width"]
        updated_json = self.root / "measured_door.json"
        updated_json.write_text(
            json.dumps(edited, ensure_ascii=False), encoding="utf-8"
        )
        output = self.root / "reconciled.blend"
        report = self.root / "reconciled.json"
        run_blender(
            SCRIPT,
            "merge",
            "--blend",
            changed,
            "--json",
            updated_json,
            "--output-blend",
            output,
            "--output-json",
            report,
        )
        reread = self.read(output)
        self.assertEqual(reread["diagnostics"], [])
        self.assertAlmostEqual(reread["openings"]["D1"]["width"], 1080, places=2)

    def test_merge_new_file_preserves_unrelated_objects(self):
        with_unrelated = self.root / "with_unrelated.blend"
        run_blender(MUTATE, self.base, with_unrelated, "add_unrelated")
        edited = copy.deepcopy(self.doc)
        edited["walls"][0]["a"] = [200, 0]
        edited["walls"][0]["b"] = [5200, 0]
        edited["walls"][0]["material"] = "stone"
        edited["openings"][0]["width"] = 1000
        edited_json = self.root / "edited.json"
        edited_json.write_text(json.dumps(edited, ensure_ascii=False), encoding="utf-8")
        merged = self.root / "merged.blend"
        report = self.root / "merged_export.json"
        run_blender(
            SCRIPT,
            "merge",
            "--blend",
            with_unrelated,
            "--json",
            edited_json,
            "--output-blend",
            merged,
            "--output-json",
            report,
        )
        got = self.read(merged)
        self.assertEqual(got["diagnostics"], [])
        self.assertAlmostEqual(got["walls"]["W1"]["a"][0], 200, places=2)
        self.assertAlmostEqual(got["openings"]["D1"]["width"], 1000, places=2)
        self.assertEqual(got["walls"]["W1"]["material"], "stone")
        self.assertEqual(
            got["walls"]["W1"]["guid"], self.read(self.base)["walls"]["W1"]["guid"]
        )
        inspection = run_blender(MUTATE, merged, merged, "inspect_unrelated")
        self.assertIn('"camera": true', inspection.stdout)
        self.assertIn('"note": true', inspection.stdout)
        self.assertIn('"object": true', inspection.stdout)
        self.assertTrue(with_unrelated.exists())


if __name__ == "__main__":
    unittest.main()
