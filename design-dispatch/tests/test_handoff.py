"""Freshly reopened ZIPs and receipt changes, including recalculated internal hashes."""

from pathlib import Path
import hashlib, json, subprocess, sys, tempfile, unittest, warnings, zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from handoff import check
from planning import plan
from spatial import load, save


class Handoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory()
        cls.base = Path(cls.work.name)
        doc = plan(load(ROOT / "assets/office-shell.json"), count=1, time_limit=25)[
            "candidates"
        ][0]["project"]
        save(cls.base / "source.json", doc)

        def run(*args):
            p = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-X",
                    "utf8",
                    ROOT / "scripts/dispatch.py",
                    *args,
                ],
                capture_output=True,
                text=True,
                encoding="utf8",
                timeout=120,
            )
            if p.returncode:
                raise AssertionError(p.stdout + p.stderr)

        run("build", cls.base / "source.json", cls.base / "R1")
        run(
            "build",
            cls.base / "R1/input.json",
            cls.base / "R2",
            "--previous",
            cls.base / "R1",
            "--move",
            "P",
            "300",
        )
        cls.first = cls.base / "R1.zip"
        cls.second = cls.base / "R2.zip"
        run("pack", cls.base / "R1", cls.first)
        run("pack", cls.base / "R2", cls.second)
        with zipfile.ZipFile(cls.second) as z:
            cls.files = {n: z.read(n) for n in z.namelist()}

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def edit(self, key, fn=None, *, refresh=False):
        path = self.base / (self._testMethodName + ".zip")
        entries = dict(self.files)
        if fn is None:
            entries.pop(key)
        else:
            entries[key] = fn(entries.get(key, b""))
        if refresh:
            proof = json.loads(entries["receipt.json"])
            proof["files"] = {
                n: hashlib.sha256(b).hexdigest()
                for n, b in entries.items()
                if n != "receipt.json"
            }
            entries["receipt.json"] = json.dumps(proof).encode()
        with zipfile.ZipFile(path, "w") as z:
            for n, value in entries.items():
                z.writestr(n, value)
        return path

    def test_readback(self):
        h = hashlib.sha256(self.second.read_bytes()).hexdigest()
        r = check(self.second, sha256=h, previous=self.first)
        self.assertEqual(
            (r["status"], r["previous"], r["metrics"]["estimate"]),
            ("verified", "verified", 17636.34),
        )
        with self.assertRaisesRegex(ValueError, "digest"):
            check(self.second, sha256="0" * 64)
        with self.assertRaisesRegex(ValueError, "Previous ZIP"):
            check(self.second, previous=self.second)

    def test_missing_and_changed(self):
        with self.assertRaisesRegex(ValueError, "core deliverable"):
            check(self.edit("exchange/project.ifc", refresh=True))
        with self.assertRaisesRegex(ValueError, "Changed file"):
            check(self.edit("studio/quantities.csv", lambda b: b + b"0"))
        with self.assertRaisesRegex(ValueError, "Incomplete option"):
            check(self.edit("authoring/model.skp", lambda b: b"fake", refresh=True))

    def test_extra_or_duplicate(self):
        for name in (
            "../input.json",
            "C:/input.json",
            "input.json:stream",
            "receipt.JSON",
            "authoring/script.py",
        ):
            with self.assertRaisesRegex(ValueError, "Unexpected"):
                check(self.edit(name, lambda b: b"sample", refresh=True))
        path = self.edit("input.json", lambda b: b)
        with warnings.catch_warnings(), zipfile.ZipFile(path, "a") as z:
            warnings.simplefilter("ignore")
            z.writestr("input.json", "{}")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            check(path)

    def test_recomputed_receipt_cannot_mask_a_stale_bill_or_view(self):
        with self.assertRaises(ValueError):
            check(
                self.edit(
                    "studio/quantities.csv",
                    lambda b: b.replace(b"260", b"360"),
                    refresh=True,
                )
            )
        with self.assertRaisesRegex(ValueError, "Revision table"):
            check(
                self.edit(
                    "technical/revision.html", lambda b: b + b"misleading", refresh=True
                )
            )
        with self.assertRaisesRegex(ValueError, "Rebuilt geometry"):
            check(self.edit("authoring/model.mtl", lambda b: b + b"bad", refresh=True))


if __name__ == "__main__":
    unittest.main()
