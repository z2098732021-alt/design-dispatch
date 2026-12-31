"""Synthetic native DWG partial update and Unicode path test."""

import importlib.util
import json
import shutil
import unittest
from pathlib import Path
import sys
import tempfile as tempfiles

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "professional"), str(REPO / "design-dispatch" / "scripts")]

import ezdxf

from acad_sync import dxf_to_dwg, dwg_to_dxf
from managed_update import update_managed

HERE = Path(__file__).resolve().parent
DXF_IO = REPO / "design-dispatch/scripts/dxf_io.py"


def module():
    spec = importlib.util.spec_from_file_location("dxf_io", DXF_IO)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def unrelated(path):
    drawing = ezdxf.readfile(path)
    model = drawing.modelspace()
    return {
        "notes": sorted(
            e.dxf.text for e in model.query("TEXT") if e.dxf.layer == "USER_NOTES"
        ),
        "circles": sorted(
            (round(e.dxf.center.x, 3), round(e.dxf.center.y, 3), round(e.dxf.radius, 3))
            for e in model.query("CIRCLE")
            if e.dxf.layer == "USER_NOTES"
        ),
        "lines": sorted(
            (
                tuple(round(e.dxf.start[i], 3) for i in range(2)),
                tuple(round(e.dxf.end[i], 3) for i in range(2)),
            )
            for e in model.query("LINE")
            if e.dxf.layer == "USER_NOTES"
        ),
    }


class ManagedUpdateTest(unittest.TestCase):
    def test_dwg_partial_update_annotations_and_unicode_path(self):
        tmp = tempfiles.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        dxf_io = module()
        doc = {
            "project_id": "synthetic-update",
            "project": "Synthetic update",
            "units": "mm",
            "walls": [
                {
                    "id": "W1",
                    "a": [0, 0],
                    "b": [5000, 0],
                    "thickness": 150,
                    "material": "brick",
                }
            ],
            "openings": [
                {"id": "D1", "wall": "W1", "offset": 800, "width": 900, "height": 2100}
            ],
            "spaces": [],
            "columns": [],
        }
        source_dxf = root / "source.dxf"
        source_dwg = root / "source.dwg"
        dxf_io.export_dxf(doc, source_dxf)
        drawing = ezdxf.readfile(source_dxf)
        model = drawing.modelspace()
        model.add_text(
            "保留批注",
            dxfattribs={"layer": "USER_NOTES", "height": 120, "insert": (1000, 4500)},
        )
        model.add_circle((7000, 5000), 250, dxfattribs={"layer": "USER_NOTES"})
        model.add_line((7000, 0), (7500, 300), dxfattribs={"layer": "USER_NOTES"})
        drawing.saveas(source_dxf)
        dxf_to_dwg(source_dxf, source_dwg)
        baseline = root / "baseline_reopen.dxf"
        dwg_to_dxf(source_dwg, baseline)
        expected_unrelated = unrelated(baseline)
        self.assertEqual(expected_unrelated["notes"], ["保留批注"])
        changes = {
            "walls": {"W1": {"move": [300, 0], "material": "stone"}},
            "openings": {"D1": {"width": 1000}},
        }
        output_dwg = root / "updated.dwg"
        result = update_managed(source_dwg, output_dwg, changes, dxf_io_path=DXF_IO)
        self.assertEqual(result["diagnostics"], [])
        reopened = root / "updated_reopen.dxf"
        dwg_to_dxf(output_dwg, reopened)
        got = dxf_io.read_dxf(reopened)
        self.assertEqual(got["walls"]["W1"]["a"], [300, 0])
        self.assertEqual(got["walls"]["W1"]["b"], [5300, 0])
        self.assertEqual(got["walls"]["W1"]["material"], "stone")
        self.assertEqual(got["openings"]["D1"]["width"], 1000)
        self.assertEqual(got["openings"]["D1"]["offset"], 800)
        self.assertEqual(
            got["walls"]["W1"]["guid"], dxf_io.read_dxf(baseline)["walls"]["W1"]["guid"]
        )
        self.assertEqual(unrelated(reopened), expected_unrelated)
        self.assertTrue(source_dwg.is_file())
        with self.assertRaises(FileExistsError):
            update_managed(source_dwg, output_dwg, changes, dxf_io_path=DXF_IO)
        unicode_dir = root / "中文路径"
        unicode_dir.mkdir()
        unicode_source = unicode_dir / "原始.dwg"
        unicode_output = unicode_dir / "更新.dwg"
        shutil.copy2(source_dwg, unicode_source)
        update_managed(unicode_source, unicode_output, changes, dxf_io_path=DXF_IO)
        self.assertTrue(unicode_output.is_file())
        staged = root / "unicode_output_ascii.dwg"
        shutil.copy2(unicode_output, staged)
        unicode_reopen = root / "unicode_reopen.dxf"
        dwg_to_dxf(staged, unicode_reopen)
        self.assertEqual(dxf_io.read_dxf(unicode_reopen)["walls"]["W1"]["a"], [300, 0])
        self.assertEqual(unrelated(unicode_reopen), expected_unrelated)
        duplicated = root / "ambiguous_copy.dxf"
        ambiguous = ezdxf.readfile(source_dxf)
        original = next(
            e
            for e in ambiguous.modelspace().query("LINE")
            if e.dxf.layer.startswith("DD_WALL_")
        )
        copy = ambiguous.modelspace().add_line(
            (0, 1000), (5000, 1000), dxfattribs={"layer": original.dxf.layer}
        )
        copy.set_xdata(
            "DD_DISPATCH",
            [(tag.code, tag.value) for tag in original.get_xdata("DD_DISPATCH")],
        )
        ambiguous.saveas(duplicated)
        rejected_output = root / "must_not_exist.dxf"
        with self.assertRaisesRegex(ValueError, "ambiguous source DXF"):
            update_managed(duplicated, rejected_output, changes, dxf_io_path=DXF_IO)
        self.assertFalse(rejected_output.exists())
        print(
            json.dumps(
                {
                    "evidence_dir": str(root),
                    "unicode_output": str(unicode_output),
                    "wall_move_mm": 300,
                    "door_width_mm": 1000,
                    "unrelated": expected_unrelated,
                },
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    unittest.main()
