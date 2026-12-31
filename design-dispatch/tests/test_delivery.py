"""The delivery contract and proof must survive build, repair and packaging."""

from pathlib import Path
import json, subprocess, sys, tempfile, unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from delivery import required_files, net, verify_delivery
from spatial import load


class Delivery(unittest.TestCase):
    def test_required_outputs_are_specific(self):
        for invalid in (
            "plan.dwg",
            ["../model.skp"],
            ["release/axon.png"] * 2,
            ["release/other.pptx"],
        ):
            with self.assertRaises(ValueError):
                required_files(dict(required_outputs=invalid))
        self.assertEqual(
            required_files(dict(required_outputs=["release/interior.png"])),
            {"release/interior.png": "perspective"},
        )

    def test_net_unknown(self):
        self.assertEqual(net(dict(net_m2=None, net_upper_m2=12.0224)), "≤ 12.0224")
        self.assertEqual(net(dict(net_m2=None, net_upper_m2=None)), "待核")

    def test_authorized_outputs_and_stale_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "in.json"
            out = root / "production"
            d = load(ROOT / "assets/studio32.json")

            def build():
                source.write_text(json.dumps(d), encoding="utf8")
                return subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-X",
                        "utf8",
                        ROOT / "scripts/dispatch.py",
                        "build",
                        source,
                        out,
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf8",
                    timeout=120,
                )

            d["required_outputs"] = ["release/presentation.pptx", "authoring/model.skp"]
            x = build()
            self.assertNotEqual(x.returncode, 0)
            self.assertIn("presentation.pptx", x.stderr)
            self.assertIn("model.skp", x.stderr)
            self.assertFalse(out.exists())
            d["required_outputs"] = ["exchange/project.ifc", "technical/details.dxf"]
            x = build()
            self.assertEqual(x.returncode, 0, x.stderr)
            f = out / "release/summary.json"
            summary = load(f)
            g = load(out / "authoring/geometry.json")
            self.assertEqual(verify_delivery(out, d, g), 0)
            summary["current"]["rooms"]["A"]["axis_m2"] += 1
            f.write_text(json.dumps(summary), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "Summary"):
                verify_delivery(out, d, g)
            (out / "exchange/project.ifc").unlink()
            with self.assertRaisesRegex(ValueError, "Missing required"):
                verify_delivery(out, d, g)


if __name__ == "__main__":
    unittest.main()
