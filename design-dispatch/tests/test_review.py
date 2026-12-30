"""No authorizations are sent. All replies here belong to synthetic test projects."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts"


def run(name, *args, fail=False, parse=True):
    p = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", SCRIPT / (name + ".py"), *args],
        capture_output=True,
        encoding="utf8",
        timeout=150,
    )
    if bool(p.returncode) != fail or "Traceback" in p.stderr and name != "project":
        raise AssertionError((name, args, p.stdout, p.stderr))
    return json.loads(p.stdout) if not fail and parse else p.stderr


class ChangeEvidence(unittest.TestCase):
    def test_scope_and_width(self):
        sys.path.insert(0, str(SCRIPT))
        from change import assess

        self.assertEqual(
            assess(dict(kind="annotation", affected=["plan"]))["questions"], []
        )
        d = dict(
            kind="wall",
            target_m2=15,
            inside_m2=14.4,
            basis="unknown",
            affected=["wall", "model"],
            unchanged=["finishes"],
            edges=[
                dict(
                    id="P",
                    length_mm=4000,
                    move_mm=300,
                    authorized=True,
                    locked=False,
                    checked=True,
                    clear_mm=1550,
                    min_clear_mm=1200,
                )
            ],
        )
        report = assess(d)
        self.assertEqual(report["minimum_deficit_m2"], 0.6)
        self.assertIsNone(report["net_m2"])
        self.assertEqual(report["reason"], "confirm_area_basis")
        d.update(basis="net", deductions_m2=0.25, complete=True)
        self.assertEqual(assess(d)["selected"], "P")
        d["edges"][0]["min_clear_mm"] = 1350
        self.assertEqual(assess(d)["edges"][0]["clearance_shortfall_mm"], 100)
        self.assertEqual(assess(d)["action"], "hold")
        d["edges"][0].update(locked=True, min_clear_mm=1100)
        self.assertIsNone(assess(d)["selected"])


class Review(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.set_root(self.base / "初始项目")
        self.root.mkdir()
        self.src = self.root / "方案.json"
        shutil.copyfile(
            ROOT.parent / "example/Studio32/input.json"
            if (ROOT.parent / "example/Studio32/input.json").exists()
            else ROOT / "assets/studio32.json",
            self.src,
        )
        self.preview = self.root / "预览.txt"
        self.preview.write_text("分区与净面积单列", encoding="utf8")

    def set_root(self, root):
        self.root = root
        self.f = root / ".workflow/design.json"

    def flow(self, *args, fail=False, note="夹具记录"):
        return run("workflow", self.f, *args, "--note", note, fail=fail)

    def done(self, task, file=None, rev=0):
        self.flow("start", task)
        return self.flow(
            "accept", task, "--rev", str(rev), "--evidence", file or self.preview
        )

    def design(self, wait="independent"):
        self.flow(
            "init",
            "--strict",
            "--only",
            "design,model,cad",
            "--stops",
            "design",
            "--wait",
            wait,
            "--source",
            "user",
        )
        self.done("brief", self.src)
        self.flow("start", "design")
        self.flow(
            "preview",
            "design",
            "--rev",
            "0",
            "--evidence",
            self.preview,
            "--evidence",
            self.src,
        )

    def approve(self):
        return self.flow(
            "approve", "design", "--id", "1", "--rev", "0", "--source", "user"
        )

    def test_simple_and_full(self):
        p = self.base / "全案"
        run("project", "new", p, "--note", "新办公项目", parse=False)
        self.set_root(p)
        s = self.flow("show")
        self.assertEqual(s["agreement"]["stops"], ["design", "model"])
        self.assertEqual(s["agreement"]["status"], "proposed")
        self.assertFalse(s["ready"])
        self.flow("agree", "--source", "evidence", "--id", "1", fail=True)
        s = self.flow("agree", "--id", "1", "--source", "user", "--wait", "pause")
        self.assertEqual(s["ready"], ["brief"])
        self.assertEqual(s["agreement"]["wait"], "pause")
        self.set_root(self.base / "标注")
        self.flow("init", "--only", "cad")
        self.done("brief")
        self.flow(
            "ask",
            "cad",
            "--kind",
            "routine",
            "--recommend",
            "订正",
            "--impact",
            "错字",
            fail=True,
        )
        self.assertEqual(self.done("cad")["decisions"], [])

    def test_overlap_and_hold(self):
        self.flow(
            "init",
            "--strict",
            "--stops",
            "design",
            "--wait",
            "pause",
            "--source",
            "user",
        )
        self.done("brief")
        self.flow("start", "research")
        for role in ("平面", "模型", "造价"):
            state = self.flow(
                "ask",
                "base",
                "--issue",
                "P-aisle",
                "--recommend",
                "保留通道",
                "--impact",
                "净宽少 100 mm",
                note=role,
            )
        self.assertEqual(len(state["decisions"]), 1)
        self.assertEqual(len(state["waiting"]["reports"]), 2)
        self.flow("accept", "research", "--rev", "0", "--evidence", self.src, fail=True)
        self.flow("trial", "design", fail=True)
        self.flow("resolve", "base", "--source", "user", "--id", "1")
        self.flow("accept", "research", "--rev", "0", "--evidence", self.src)
        self.done("base")

    def test_trial_is_not_production(self):
        self.design("trial")
        s = self.flow("trial", "model")
        trial = Path(s["trial"]["output"]) / "draft.txt"
        trial.write_text("speculation", encoding="utf8")
        self.assertFalse(s["trial"]["official"])
        self.flow("start", "model", fail=True)
        self.assertEqual(self.flow("batch", "--slots", "2")["assignments"], [])
        self.flow("accept", "design", "--rev", "0", "--evidence", self.src, fail=True)
        self.flow(
            "approve",
            "design",
            "--rev",
            "0",
            "--id",
            "1",
            "--source",
            "evidence",
            fail=True,
        )
        self.flow(
            "approve",
            "design",
            "--rev",
            "0",
            "--id",
            "7",
            "--source",
            "user",
            fail=True,
        )
        self.approve()
        self.flow("start", "model", fail=True)
        self.flow("accept", "design", "--rev", "0", "--evidence", self.src)
        s = self.flow("batch", "--slots", "2")
        self.assertEqual(len(s["assignments"]), 2)
        self.assertIn("trial", s["assignments"][0]["prompt"])
        self.flow("accept", "model", "--rev", "0", "--evidence", trial, fail=True)

    def test_reject_expired_worker(self):
        self.design()
        self.flow(
            "reject",
            "design",
            "--id",
            "1",
            "--rev",
            "0",
            "--source",
            "user",
            note="保留通道",
        )
        self.flow("start", "design")
        self.flow(
            "accept", "design", "--rev", "0", "--evidence", self.preview, fail=True
        )
        self.flow("preview", "design", "--rev", "1", "--evidence", self.src)
        self.flow(
            "approve",
            "design",
            "--rev",
            "1",
            "--id",
            "1",
            "--source",
            "user",
            fail=True,
        )
        self.flow("approve", "design", "--rev", "1", "--id", "2", "--source", "user")
        self.flow("accept", "design", "--rev", "1", "--evidence", self.src)
        self.done("cad", rev=1)
        self.flow("start", "model")
        s = self.flow("return", "model")
        self.assertEqual(s["tasks"]["cad"]["status"], "accepted")
        self.assertEqual(s["reviews"][0]["feedback"], "保留通道")
        self.assertEqual(s["reviews"][1]["status"], "approved")
        stale = self.root / "work/model-r1/result.txt"
        stale.parent.mkdir(parents=True)
        stale.write_text("old result", encoding="utf8")
        self.flow("start", "model")
        self.flow("accept", "model", "--rev", "2", "--evidence", stale, fail=True)

    def test_drift(self):
        self.design()
        self.preview.write_text("新图", encoding="utf8")
        self.flow(
            "approve",
            "design",
            "--id",
            "1",
            "--rev",
            "0",
            "--source",
            "user",
            fail=True,
        )
        self.flow("verify", fail=True)
        self.flow("return", "design")

    def test_moved_root(self):
        self.design()
        self.approve()
        self.flow("accept", "design", "--rev", "0", "--evidence", self.src)
        self.done("cad")
        self.flow("start", "model")
        dest = self.base / "新电脑"
        shutil.copytree(self.root, dest)
        self.set_root(dest)
        self.assertTrue(self.flow("show")["relocate"])
        self.flow("verify", fail=True)
        self.flow("accept", "model", "--rev", "0", "--evidence", self.src, fail=True)
        s = self.flow("relocate")
        self.assertEqual(s["tasks"]["cad"]["status"], "accepted")
        self.assertEqual(s["tasks"]["model"]["revision"], 1)
        self.assertEqual(s["reviews"][0]["status"], "approved")
        self.flow("start", "model", fail=True)
        self.flow("local-check", "--source", "evidence", note="已核对权限和本地接口")
        self.assertEqual(self.flow("show")["ready"], ["model"])
        self.preview.write_text("changed on previous machine", encoding="utf8")
        self.assertFalse(self.flow("verify")["changed"])
        (dest / "预览.txt").unlink()
        s = self.flow("relocate")
        self.assertEqual(s["tasks"]["brief"]["status"], "accepted")
        self.assertEqual(s["reviews"][0]["status"], "superseded")

    def test_bound_build_and_pack(self):
        self.design()
        out = self.root / "revision"
        run("dispatch", "build", self.src, out, fail=True)
        self.assertFalse(out.exists())
        self.approve()
        run("dispatch", "build", self.src, out, fail=True)
        self.flow("accept", "design", "--rev", "0", "--evidence", self.src)
        other = self.root / "substitution.json"
        doc = json.loads(self.src.read_text(encoding="utf8"))
        doc["project"] = "Wrong Project"
        other.write_text(json.dumps(doc), encoding="utf8")
        run("dispatch", "build", other, out, fail=True)
        report = run("dispatch", "build", self.src, out)
        z = self.base / "bound.zip"
        run("dispatch", "pack", out, z, fail=True)
        self.done("model", out / "authoring/model.obj")
        self.done("cad", out / "authoring/plan.dxf")
        self.done("qa", out / "qa.json")
        self.flow("start", "release")
        if report["status"] == "ok":
            run("dispatch", "pack", out, z)
        self.flow("return", "design")
        run("dispatch", "pack", out, self.base / "old.zip", fail=True)
        self.assertFalse((self.base / "old.zip").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
