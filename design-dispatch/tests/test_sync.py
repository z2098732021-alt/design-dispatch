"""Exchange roundtrips, conflicts, evidence drift, identity and locked scope."""

import sys, unittest, tempfile, copy
from pathlib import Path
import ezdxf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from sync import apply, review, checkout, inputs, inspect, signatures
from sync_compare import index, assess, validate_base
from sync_files import read_model, export_model
from managed_update import update_managed
from spatial import load, save
from planning import plan
from extensions import records, checked
from dxf_io import _tags


class Sync(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = validate_base(
            plan(load(ROOT / "assets/office-shell.json"), count=1, time_limit=25)[
                "candidates"
            ][0]["project"]
        )
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.source = cls.root / "src.json"
        save(cls.source, cls.d)
        cls.r1 = cls.root / "initial"
        checkout(cls.source, cls.r1)
        cls.obs = {fmt: read_model(cls.r1 / ("edit." + fmt)) for fmt in ("dxf", "ifc")}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def case(self):
        import shutil

        dest = self.root / self._testMethodName
        shutil.copytree(self.r1, dest)
        return dest

    def edit(self, folder, dx=300, width=1050):
        drawing = ezdxf.readfile(folder / "edit.dxf")
        for ent in drawing.modelspace():
            k = _tags(ent).get("id")
            if k in ("P", "DOOR-P"):
                ent.dxf.start += (dx, 0, 0)
                ent.dxf.end += (dx, 0 if k == "P" else width - 1000, 0)
        drawing.modelspace().add_text("preserve")
        drawing.save()

    def test_propagation(self):
        case = self.case()
        self.edit(case)
        original = signatures(inputs(case)[1])
        report = review(case, case / "review")
        self.assertEqual(report["status"], "ready", report["blocked"])
        self.assertEqual(report["after"]["access"], "verified")
        self.assertEqual(len(report["after"]["path_lengths_m"]), 9)
        with self.assertRaisesRegex(ValueError, "scope"):
            apply(case, case / "review", case / "narrow", ["P/move"])
        status = apply(case, case / "review", case / "new", ["P/move", "DOOR-P/width"])
        self.assertEqual(status["ifc"]["merge"]["issues"], 0)
        self.assertEqual(original, signatures(inputs(case)[1]))
        new = inputs(case / "new")[2]
        self.assertEqual(new["revision"], "R2")
        self.assertEqual(
            index(new, "walls")["P"]["a"][0], index(self.d, "walls")["P"]["a"][0] + 300
        )
        self.assertEqual(index(new, "openings")["DOOR-P"]["width"], 1050)
        self.assertEqual(inspect(case / "new")[0]["status"], "unchanged")
        self.assertEqual(
            ezdxf.readfile(case / "new/edit.dxf")
            .modelspace()
            .query("TEXT")
            .first.dxf.text,
            "preserve",
        )

    def test_originals_and_proposals_bound(self):
        case = self.case()
        self.edit(case)
        report = review(case, case / "proof")
        f = case / "proof/proposal.json"
        original = f.read_bytes()
        f.write_text("{}", encoding="utf8")
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            apply(case, case / "proof", case / "dest", list(report["changes"]))
        f.write_bytes(original)
        drawing = ezdxf.readfile(case / "edit.dxf")
        drawing.modelspace().add_circle((1500, 1000), 200)
        drawing.save()
        with self.assertRaisesRegex(ValueError, "changed"):
            apply(case, case / "proof", case / "dest", list(report["changes"]))
        self.assertFalse((case / "dest").exists())

    def test_conflict_and_choice(self):
        case = self.case()
        self.edit(case)
        from merge_ifc import merge_ifc
        from dispatch import move

        target = move(copy.deepcopy(self.d), "P", 200)
        merge_ifc(self.r1 / "edit.ifc", case / "other.ifc", self.d, target)
        import ifcopenshell

        drawing = ifcopenshell.open(str(case / "other.ifc"))
        drawing.by_type("IfcProject")[0].Description = (
            ifcopenshell.open(str(case / "edit.ifc"))
            .by_type("IfcProject")[0]
            .Description
        )
        drawing.write(str(case / "edit.ifc"))
        both = review(case, case / "conflict")
        self.assertEqual(both["status"], "conflict", both["blocked"])
        self.assertEqual(set(both["conflicts"]), {"P/move"})
        self.assertNotEqual(
            both["sources"]["ifc"]["impact"]["areas"],
            both["sources"]["dxf"]["impact"]["areas"],
        )
        self.assertFalse((case / "conflict/proposal.json").exists())
        chosen = review(
            case,
            case / "selected",
            choices={"P/move": "dxf"},
            previous=case / "conflict",
        )
        self.assertEqual(chosen["status"], "ready")
        apply(case, case / "selected", case / "clean", list(chosen["changes"]))
        self.assertEqual(inspect(case / "clean")[0]["status"], "unchanged")

    def test_changed_note_only(self):
        case = self.case()
        self.edit(case, 0, 1000)
        report = review(case, case / "review")
        self.assertEqual(report["status"], "unchanged")
        self.assertEqual(report["file_changes"], ["edit.dxf"])
        self.assertFalse((case / "review/proposal.json").exists())

    def test_fail_closed(self):
        for kind, field, value in [
            ("walls", "guid", "lost"),
            ("walls", "a", [1000, 0]),
            ("columns", "polygon", [[0, 0], [100, 0], [100, 100]]),
            ("openings", "width", 700),
            ("walls", "material", "different"),
        ]:
            obs = copy.deepcopy(self.obs)
            names = {"walls": "EXT-S", "openings": "DOOR-P", "columns": "C1"}
            obs["dxf"][kind][names[kind]][field] = value
            self.assertEqual(assess(self.d, obs)[0]["status"], "blocked", (kind, field))
        obs = copy.deepcopy(self.obs)
        del obs["ifc"]["walls"]["P"]
        self.assertEqual(assess(self.d, obs)[0]["status"], "blocked")
        stale = dict(self.d, revision="R2")
        self.assertEqual(assess(stale, self.obs)[0]["status"], "blocked")

    def test_door_shift_and_column(self):
        case = self.case()
        self.edit(case, 950)
        self.assertEqual(inspect(case)[0]["status"], "blocked")
        obs = copy.deepcopy(self.obs)
        obs["ifc"]["openings"]["DOOR-P"]["offset"] += 120
        self.assertEqual(assess(self.d, obs)[0]["status"], "blocked")

    def test_drop_marker_and_duplicate(self):
        case = self.case()
        drawing = ezdxf.readfile(case / "edit.dxf")
        line = next(e for e in drawing.modelspace() if _tags(e).get("id") == "P")
        drawing.modelspace().add_entity(line.copy())
        drawing.save()
        self.assertEqual(inspect(case)[0]["status"], "blocked")
        self.assertFalse((case / "proposal.json").is_file())

    def test_adapter_hash(self):
        for fmt, record in records().items():
            with self.assertRaisesRegex(ValueError, "hash"):
                checked(b"changed", record)
            for path in (
                ROOT / "extensions" / record["filename"],
                ROOT.parent / "professional" / record["filename"],
            ):
                if path.is_file():
                    checked(path.read_bytes(), record)

    def test_no_overwrite(self):
        with self.assertRaisesRegex(ValueError, "new output"):
            checkout(self.source, self.r1)
        with self.assertRaises(FileExistsError):
            update_managed(self.r1 / "edit.dxf", self.r1 / "edit.dxf", {})
        with self.assertRaises(ValueError):
            export_model(self.d, self.r1 / "edit.ifc")


if __name__ == "__main__":
    unittest.main(verbosity=2)
