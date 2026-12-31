import copy
import ctypes as c
import json
import tempfile
import unittest
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "professional"), str(REPO / "design-dispatch" / "scripts")]

from skp_sync import Api, merge_wall, read_skp, save_copy, write_synthetic

ASSET = REPO / "design-dispatch/assets/studio32.json"


class SkpSyncTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.doc = json.loads(ASSET.read_text(encoding="utf-8"))
        for w in cls.doc["walls"]:
            w["material"] = "white_paint"
        for o in cls.doc["openings"]:
            o["material"] = "oak"
        cls.doc["columns"] = [
            {
                "id": "C1",
                "x_mm": 7200,
                "y_mm": 2600,
                "width_mm": 300,
                "depth_mm": 300,
                "height": 3000,
                "material": "concrete",
            }
        ]
        cls.original = cls.root / "original.skp"
        cls.first = write_synthetic(cls.doc, cls.original)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def _edit_copy(self, dest, action):
        with Api() as api:
            model = api.ref()
            try:
                api.call(
                    "ModelCreateFromFile",
                    api.ptr(model),
                    str(self.original).encode("utf-8"),
                )
                root, groups = api.groups(model)
                action(api, model, root, groups)
                api.call("ModelSaveToFile", model, str(dest).encode("utf-8"))
            finally:
                if model:
                    api.call("ModelRelease", api.ptr(model))

    def test_original_and_copy_preserve_unknown_group(self):
        self.assertEqual(self.first["diagnostics"]["status"], "ok")
        self.assertEqual(len(self.first["walls"]), 5)
        self.assertEqual(len(self.first["openings"]), 2)
        self.assertEqual(len(self.first["columns"]), 1)
        self.assertEqual(self.first["walls"]["P"]["material"], "white_paint")
        copied = save_copy(self.original, self.root / "copy.skp")
        self.assertEqual(copied["diagnostics"]["status"], "ok")
        self.assertTrue(
            copied["diagnostics"]["preservation_check"]["unmarked_groups_equal"]
        )
        self.assertEqual(copied["diagnostics"]["group_count"], 9)
        with self.assertRaises(FileExistsError):
            save_copy(self.original, self.root / "copy.skp")

    def test_moved_wall_wider_door_and_material_are_read_from_skp(self):
        def edit(api, model, root, groups):
            new_mat = api.material(model, "new_paint", {})
            for g in groups:
                kind, ident = api.attribute(g, "kind"), api.attribute(g, "id")
                if (kind, ident) == ("wall", "P"):
                    sx = sy = 1
                    dx, dy = 200, 0
                    de = api.ref(api.su.SUGroupToDrawingElement(g))
                    api.call("DrawingElementSetMaterial", de, new_mat)
                elif (kind, ident) == ("opening", "D1"):
                    sx, sy = 1, 1100 / 900
                    dx, dy = 200, (1 - sy) * 500
                else:
                    continue
                t = (c.c_double * 16)(
                    sx, 0, 0, 0, 0, sy, 0, 0, 0, 0, 1, 0, dx / 25.4, dy / 25.4, 0, 1
                )
                api.call("GroupSetTransform", g, api.ptr(t))

        dest = self.root / "manual_sim.skp"
        self._edit_copy(dest, edit)
        result = read_skp(
            dest, expected_ids={"wall": ["P"], "opening": ["D1"], "column": ["C1"]}
        )
        self.assertEqual(result["diagnostics"]["status"], "ok")
        self.assertEqual(result["walls"]["P"]["a"], [3200.0, 0.0])
        self.assertEqual(result["walls"]["P"]["material"], "new_paint")
        self.assertEqual(result["openings"]["D1"]["offset"], 500)
        self.assertEqual(result["openings"]["D1"]["width"], 1100)
        self.assertEqual(
            result["diagnostics"]["unmarked_groups"][0]["name"], "USER_NOTE_UNTRACKED"
        )

    def test_renamed_group_retains_attribute_identity(self):
        def rename(api, model, root, groups):
            for g in groups:
                if api.attribute(g, "id") == "P":
                    api.call("GroupSetName", g, b"custom wall title")

        dest = self.root / "renamed.skp"
        self._edit_copy(dest, rename)
        result = read_skp(dest)
        self.assertEqual(result["diagnostics"]["status"], "ok")
        self.assertIn("P", result["walls"])
        self.assertEqual(result["walls"]["P"]["marker_source"], "attribute")

    def test_duplicate_and_identity_conflict_are_reported(self):
        def duplicate(api, model, root, groups):
            g = api.group(
                root,
                "DD45|wall|P",
                {"kind": "wall", "id": "P", "axis": "y", "direction": "1"},
            )
            api.box(g, 3100, 100, 0, 3200, 900, 3000)

        dest = self.root / "duplicate.skp"
        self._edit_copy(dest, duplicate)
        result = read_skp(dest, expected_ids={"wall": ["P"]})
        self.assertEqual(result["diagnostics"]["status"], "conflict")
        self.assertTrue(result["diagnostics"]["duplicate_ids"])
        self.assertTrue(result["diagnostics"]["missing_ids"])
        self.assertNotIn("P", result["walls"])

        def conflict(api, model, root, groups):
            for g in groups:
                if api.attribute(g, "id") == "P":
                    api.call("GroupSetName", g, b"DD45|wall|OTHER")

        dest2 = self.root / "name_conflict.skp"
        self._edit_copy(dest2, conflict)
        result2 = read_skp(dest2, expected_ids={"wall": ["P"]})
        self.assertEqual(result2["diagnostics"]["status"], "conflict")
        self.assertTrue(result2["diagnostics"]["name_attribute_conflicts"])

    def test_unmarked_or_lost_id_is_never_guessed(self):
        result = read_skp(self.original, expected_ids={"column": ["C1", "MISSING"]})
        self.assertEqual(result["diagnostics"]["status"], "conflict")
        self.assertEqual(
            result["diagnostics"]["missing_ids"], [{"kind": "column", "id": "MISSING"}]
        )
        self.assertEqual(
            result["diagnostics"]["unmarked_groups"][0]["name"], "USER_NOTE_UNTRACKED"
        )

    def test_merge_wall_replaces_old_faces_and_preserves_other_content(self):
        wall = dict(self.first["walls"]["P"])
        wall.update(a=[3200, 0], b=[3200, 4000], material="new_paint")
        door = dict(self.first["openings"]["D1"])
        door.update(width=1100, material="walnut")
        dest = self.root / "merged.skp"
        result = merge_wall(self.original, dest, "P", wall, {"D1": door})
        self.assertEqual(result["diagnostics"]["status"], "ok", result["diagnostics"])
        self.assertTrue(all(result["diagnostics"]["merge_check"].values()))
        self.assertEqual(result["walls"]["P"]["a"], [3200, 0])
        self.assertEqual(result["openings"]["D1"]["width"], 1100)
        self.assertEqual(result["openings"]["D1"]["material"], "walnut")
        self.assertEqual(
            result["diagnostics"]["unmarked_groups"],
            self.first["diagnostics"]["unmarked_groups"],
        )
        with self.assertRaises(FileExistsError):
            merge_wall(self.original, dest, "P", wall, {"D1": door})

    def test_merge_rejects_missing_door_and_invalid_aperture(self):
        wall = dict(self.first["walls"]["P"])
        door = dict(self.first["openings"]["D1"])
        with self.assertRaises(ValueError):
            merge_wall(self.original, self.root / "bad1.skp", "P", wall, {})
        door["width"] = 5000
        with self.assertRaises(ValueError):
            merge_wall(self.original, self.root / "bad2.skp", "P", wall, {"D1": door})
        self.assertFalse((self.root / "bad1.skp").exists())
        self.assertFalse((self.root / "bad2.skp").exists())


if __name__ == "__main__":
    unittest.main()
