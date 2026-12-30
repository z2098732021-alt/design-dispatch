"""Run: python -B -X utf8 test_dxf.py"""

import copy
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import ezdxf

from dxf_io import _layer, export_dxf, read_dxf, verify_dxf


def sample():
    return {
        "project_id": "synthetic-dxf",
        "project": "Synthetic DXF",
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
                "a": [0, 4000],
                "b": [5000, 4000],
                "thickness": 120,
                "level": "G",
                "material": "gypsum",
            },
            {"id": "W3", "a": [0, 0], "b": [0, 4000], "thickness": 100, "level": "U"},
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
        "shell": [[0, 0], [6000, 0], [6000, 5000], [0, 5000]],
        "holes": [[[1000, 1000], [1300, 1000], [1300, 1300], [1000, 1300]]],
        "entrances": [{"id": "E1", "a": [2000, 0], "b": [3000, 0], "level": "G"}],
    }


class DxfExchangeTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "synthetic.dxf"
        self.doc = sample()
        export_dxf(self.doc, self.path)

    def mutate(self, change):
        d = ezdxf.readfile(self.path)
        change(d)
        d.saveas(self.path)
        with self.assertRaisesRegex(ValueError, "DXF verification failed") as caught:
            verify_dxf(self.doc, self.path)
        return str(caught.exception)

    def test_roundtrip_layers_and_stable_ids(self):
        data = read_dxf(self.path)
        self.assertEqual(data["diagnostics"], [])
        self.assertEqual(data["unit_scale_to_mm"], 1)
        self.assertEqual(data["levels"]["U"]["elevation"], 3200)
        self.assertEqual(data["walls"]["W1"]["material"], "brick")
        self.assertEqual(data["columns"]["C1"]["level"], "U")
        self.assertEqual(data["openings"]["D1"]["wall"], "W1")
        self.assertEqual(data["openings"]["D1"]["width"], 900)
        self.assertEqual(data["shell"]["polygon"], self.doc["shell"])
        self.assertEqual(len(data["holes"]), 1)
        self.assertEqual(data["entrances"]["E1"]["a"], [2000, 0])
        verify_dxf(self.doc, self.path)
        edited = copy.deepcopy(self.doc)
        edited["walls"][0]["a"] = [100, 0]
        edited["walls"][0]["b"] = [5100, 0]
        edited["openings"][0]["width"] = 1000
        edited["walls"][0]["material"] = "stone"
        other = self.path.with_name("edited.dxf")
        export_dxf(edited, other)
        check = read_dxf(other)
        self.assertEqual(check["walls"]["W1"]["a"], [100, 0])
        self.assertEqual(check["openings"]["D1"]["width"], 1000)
        self.assertEqual(check["walls"]["W1"]["material"], "stone")
        self.assertEqual(check["walls"]["W1"]["guid"], data["walls"]["W1"]["guid"])
        verify_dxf(edited, other)

    def test_manual_wall_move_detected(self):
        def change(d):
            e = next(
                e
                for e in d.modelspace()
                if e.dxftype() == "LINE"
                and e.dxf.layer == _layer("walls", "G", "brick")
            )
            e.dxf.start = (300, 0, 0)
            e.dxf.end = (5300, 0, 0)

        self.assertIn("/walls/W1", self.mutate(change))

    def test_manual_door_width_detected(self):
        def change(d):
            e = next(
                e
                for e in d.modelspace()
                if e.dxftype() == "LINE" and e.dxf.layer == _layer("openings", "G")
            )
            e.dxf.end = (1800, 0, 0)

        self.assertIn("/openings/D1", self.mutate(change))

    def test_manual_material_layer_change_readable(self):
        def change(d):
            e = next(
                e
                for e in d.modelspace()
                if e.dxftype() == "LINE"
                and e.dxf.layer == _layer("walls", "G", "brick")
            )
            e.dxf.layer = _layer("walls", "G", "gypsum")

        self.assertIn("/walls/W1", self.mutate(change))
        self.assertEqual(read_dxf(self.path)["walls"]["W1"]["material"], "gypsum")

    def test_duplicate_copy_located(self):
        def change(d):
            src = next(
                e
                for e in d.modelspace()
                if e.dxftype() == "LINE"
                and e.dxf.layer == _layer("walls", "G", "brick")
            )
            new = d.modelspace().add_line(
                (6000, 0), (11000, 0), dxfattribs={"layer": src.dxf.layer}
            )
            new.set_xdata(
                "DD_DISPATCH", [(t.code, t.value) for t in src.get_xdata("DD_DISPATCH")]
            )

        message = self.mutate(change)
        self.assertIn("duplicate stable GUID", message)
        self.assertIn("handle=", message)
        self.assertIn("layer=", message)

    def test_mapped_shell_column_entrance_without_rooms_and_units(self):
        path = self.path.with_name("survey.dxf")
        d = ezdxf.new("R2013")
        d.header["$INSUNITS"] = 0
        m = d.modelspace()
        m.add_lwpolyline(
            [(0, 0), (6, 0), (6, 5), (0, 5)],
            close=True,
            dxfattribs={"layer": "OUTLINE"},
        )
        m.add_lwpolyline(
            [(1, 1), (1.3, 1), (1.3, 1.3), (1, 1.3)],
            close=True,
            dxfattribs={"layer": "STRUCT"},
        )
        m.add_line((2, 0), (3, 0), dxfattribs={"layer": "ENTRY"})
        m.add_arc((3, 3), 1, 0, 90, dxfattribs={"layer": "OUTLINE"})
        block = d.blocks.new("FURNISHING")
        block.add_line((0, 0), (1, 0))
        m.add_blockref("FURNISHING", (4, 4), dxfattribs={"layer": "STRUCT"})
        d.saveas(path)
        mapping = {"shell": "OUTLINE", "columns": "STRUCT", "entrances": "ENTRY"}
        with self.assertRaisesRegex(ValueError, "unknown or unsupported drawing units"):
            read_dxf(path, layer_map=mapping)
        got = read_dxf(path, layer_map=mapping, unit_scale_to_mm=1000)
        self.assertEqual(got["shell"]["polygon"][1], [6000, 0])
        self.assertEqual(len(got["columns"]), 1)
        self.assertEqual(len(got["entrances"]), 1)
        message = "\n".join(got["diagnostics"])
        self.assertIn("no stable entity id", message)
        self.assertIn("unsupported ARC", message)
        self.assertIn("unsupported INSERT", message)
        self.assertIn("handle=", message)
        self.assertIn("layer=", message)

    def test_legacy_r12_best_effort_with_gaps(self):
        path = self.path.with_name("legacy.dxf")
        d = ezdxf.new("R12")
        d.header["$INSUNITS"] = 4
        m = d.modelspace()
        m.add_polyline2d(
            [(0, 0), (3000, 0), (3000, 4000), (0, 4000)],
            close=True,
            dxfattribs={"layer": "SPACES"},
        )
        m.add_polyline2d(
            [(0, 0), (3000, 0), (3000, 120), (0, 120)],
            close=True,
            dxfattribs={"layer": "WALLS"},
        )
        m.add_line((700, 0), (1600, 0), dxfattribs={"layer": "OPENINGS"})
        m.add_text(
            "A 12m2", dxfattribs={"layer": "LABELS", "height": 100, "insert": (0, 4200)}
        )
        d.saveas(path)
        # ezdxf correctly strips $INSUNITS when saving R12. The caller must
        # provide an explicit scale for a unitless legacy drawing.
        with self.assertRaisesRegex(ValueError, "unknown or unsupported drawing units"):
            read_dxf(path)
        got = read_dxf(path, unit_scale_to_mm=1)
        self.assertEqual(len(got["spaces"]), 1)
        self.assertEqual(len(got["openings"]), 1)
        self.assertEqual(len(got["walls"]), 0)
        message = "\n".join(got["diagnostics"])
        self.assertIn("legacy R12 Studio drawing", message)
        self.assertIn("walls must be LINE", message)
        self.assertIn("no stable entity id", message)
        self.assertIn("unmapped TEXT", message)
        self.assertIn("opening host wall is unknown", message)


if __name__ == "__main__":
    unittest.main()
