"""One native synthetic AutoCAD 2026 round-trip test."""

import importlib.util
import json
import unittest
from pathlib import Path
import sys
import tempfile as tempfiles

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "professional"), str(REPO / "design-dispatch" / "scripts")]

from acad_sync import dxf_to_dwg, reopen_dwg

HERE = Path(__file__).resolve().parent
DXF_IO = REPO / "design-dispatch/scripts/dxf_io.py"


def load_dxf_io():
    spec = importlib.util.spec_from_file_location("dxf_io", DXF_IO)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AutoCADRoundTripTest(unittest.TestCase):
    def test_300mm_wall_move_door_material_and_no_overwrite(self):
        dxf_io = load_dxf_io()
        tmp = tempfiles.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        base = {
            "project_id": "synthetic-acad",
            "project": "Synthetic AutoCAD",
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
        edited = json.loads(json.dumps(base))
        edited["walls"][0]["a"] = [300, 0]
        edited["walls"][0]["b"] = [5300, 0]
        edited["walls"][0]["material"] = "stone"
        edited["openings"][0]["width"] = 1000
        source = root / "edited.dxf"
        dwg = root / "edited.dwg"
        reopened = root / "reopened.dxf"
        dxf_io.export_dxf(edited, source)
        before = dxf_io.read_dxf(source)
        conversion = dxf_to_dwg(source, dwg)
        self.assertGreater(conversion["bytes"], 0)
        result = reopen_dwg(dwg, reopened, dxf_io_path=DXF_IO, doc=edited)
        got = result["decoded"]
        self.assertEqual(got["diagnostics"], [])
        self.assertEqual(got["walls"]["W1"]["a"], [300, 0])
        self.assertEqual(got["walls"]["W1"]["b"], [5300, 0])
        self.assertEqual(got["walls"]["W1"]["material"], "stone")
        self.assertEqual(got["openings"]["D1"]["width"], 1000)
        self.assertEqual(got["openings"]["D1"]["wall"], "W1")
        self.assertEqual(got["walls"]["W1"]["guid"], before["walls"]["W1"]["guid"])
        self.assertEqual(
            got["openings"]["D1"]["guid"], before["openings"]["D1"]["guid"]
        )
        with self.assertRaises(FileExistsError):
            dxf_to_dwg(source, dwg)
        self.assertTrue(source.is_file() and dwg.is_file() and reopened.is_file())
        print(
            json.dumps(
                {
                    "evidence_dir": str(root),
                    "wall_move_mm": 300,
                    "door_width_mm": 1000,
                    "material": "stone",
                    "diagnostics": got["diagnostics"],
                },
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    unittest.main()
