"""Evidence and CLI tests for the read-only comparison."""

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from compare_data import summarize


ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "example" / "Studio32"


def digests(path):
    return {str(p.relative_to(path)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in path.rglob("*") if p.is_file()}


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def single_candidate(destination):
    shutil.copytree(PROJECT, destination)
    layout_path = destination / "interiors/layouts.json"
    layout = json.loads(layout_path.read_text(encoding="utf-8"))
    chosen = layout["variants"][1]
    layout["variants"] = [chosen]
    (destination / "interiors/variant-1.svg").write_bytes(
        (destination / "interiors/variant-2.svg").read_bytes())
    (destination / "interiors/variant-2.svg").unlink()
    input_path = destination / "input.json"
    source = json.loads(input_path.read_text(encoding="utf-8"))
    source["spaces"][1]["id"] = "WORKSPACE-7"
    chosen["space_reviews"][1]["space_id"] = "WORKSPACE-7"
    for fixture in chosen["fixtures"]:
        if fixture["space_id"] == "B":
            fixture["space_id"] = "WORKSPACE-7"
    save(layout_path, layout)
    save(input_path, source)
    save(destination / "technical/revision.json", {
        "current": {"revision": "R2", "currency": "CNY"},
        "previous": {"revision": "R1"},
        "changes": {"walls": ["P"], "net_m2": {"WORKSPACE-7": -1.6}, "total": 200},
    })
    listed = ["input.json", "interiors/layouts.json", "interiors/variant-1.svg",
              "technical/revision.json", "studio/materials.json"]
    save(destination / "receipt.json", {
        "revision": "R2", "revision_report": True,
        "files": {name: hashlib.sha256((destination / name).read_bytes()).hexdigest()
                  for name in listed},
    })


class CompareProjectTests(unittest.TestCase):
    def test_studio32_read_only_and_preview(self):
        before = digests(PROJECT)
        summary = summarize(PROJECT)
        self.assertEqual(summary["revision"], "R2")
        self.assertEqual(summary["selected_variant_id"], "方案 B · 两侧工位")
        self.assertEqual(summary["human_selection"], "未知")
        self.assertEqual([v["score"] for v in summary["variants"]], [100, 100])
        self.assertEqual([v["office_chair_edge_min_mm"] for v in summary["variants"]], [330, 560])
        self.assertTrue(all("图面与当前方案一致" in v["preview_state"] for v in summary["variants"]))
        self.assertTrue(any("receipt.json" in item for item in summary["blockers"]))
        self.assertEqual(before, digests(PROJECT))

    def test_single_candidate_arbitrary_id_and_move(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "single"
            single_candidate(path)
            data = summarize(path)
            self.assertEqual(data["bbox_mm"], [0, 0, 8000, 4000])
            self.assertEqual(len(data["variants"]), 1)
            self.assertEqual(data["variants"][0]["office_chair_edge_min_mm"], 560)
            self.assertIn("WORKSPACE-7 -1.6 ㎡", data["revision_change"])
            self.assertEqual(data["blockers"], [])
            moved = Path(temporary) / "搬迁 后的项目"
            path.rename(moved)
            after = summarize(moved)
            self.assertEqual(after["blockers"], [])
            self.assertEqual(data["revision_change"], after["revision_change"])
            self.assertEqual(data["variants"][0]["paths"], after["variants"][0]["paths"])

    def test_wrong_preview_and_missing_material(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "modified"
            single_candidate(path)
            preview = path / "interiors/variant-1.svg"
            preview.write_text(preview.read_text(encoding="utf-8").replace("方案 B", "方案 A"), encoding="utf-8")
            receipt = json.loads((path / "receipt.json").read_text(encoding="utf-8"))
            receipt["files"]["interiors/variant-1.svg"] = hashlib.sha256(preview.read_bytes()).hexdigest()
            save(path / "receipt.json", receipt)
            (path / "studio/materials.json").unlink()
            data = summarize(path)
            self.assertTrue(any("variant-1.svg" in item and "wrong candidate" in item
                                for item in data["blockers"]))
            self.assertTrue(any("studio/materials.json" in item and "缺失" in item
                                for item in data["blockers"]))
            item = next(x for x in data["files"] if x["path"] == "interiors/variant-1.svg")
            self.assertEqual(item["state"], "预览过期或内容错误")

    def test_receipt_digest_and_optional_material(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "project"
            single_candidate(path)
            material = path / "studio/materials.json"
            material.write_bytes(material.read_bytes() + b" ")
            data = summarize(path)
            self.assertTrue(any("studio/materials.json" in item and "摘要" in item
                                for item in data["blockers"]))
            receipt_path = path / "receipt.json"
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            del receipt["files"]["studio/materials.json"]
            save(receipt_path, receipt)
            material.unlink()
            data = summarize(path)
            self.assertEqual(data["blockers"], [])
            item = next(x for x in data["files"] if x["path"] == "studio/materials.json")
            self.assertEqual(item["state"], "未提供（可选）")

    def test_untrusted_revision_and_receipt_path_are_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "project"
            single_candidate(path)
            revision_path = path / "technical/revision.json"
            revision = json.loads(revision_path.read_text(encoding="utf-8"))
            revision["changes"]["total"] = 9999
            save(revision_path, revision)
            receipt_path = path / "receipt.json"
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            receipt["files"]["../outside.txt"] = "0" * 64
            save(receipt_path, receipt)
            data = summarize(path)
            self.assertIn("变化量未核实", data["revision_change"])
            self.assertTrue(any("technical/revision.json" in item and "摘要" in item
                                for item in data["blockers"]))
            self.assertTrue(any("../outside.txt" in item and "路径" in item
                                for item in data["blockers"]))

    def test_cli_output_and_boundary(self):
        before = digests(PROJECT)
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "comparison"
            command = [sys.executable, "-B", "-X", "utf8", str(ROOT / "tools/compare_project.py"),
                       str(PROJECT), "--output", str(output)]
            subprocess.run(command, check=True, capture_output=True, encoding="utf8")
            data = json.loads((output / "summary.json").read_text(encoding="utf-8"))
            page = (output / "index.html").read_text(encoding="utf-8")
            self.assertIn(data["selected_variant_id"], page)
            self.assertIn("230 mm", page)
            self.assertIn("data:application/dxf;base64,", page)
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
            failed = subprocess.run(command[:-1] + [str(PROJECT / "wrong-output")],
                                    capture_output=True, text=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertFalse((PROJECT / "wrong-output").exists())
        self.assertEqual(before, digests(PROJECT))


if __name__ == "__main__":
    unittest.main()
