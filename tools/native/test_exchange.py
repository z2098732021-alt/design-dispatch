"""Opt-in five-format integration using only a synthetic brief and temporary copies."""

import sys, tempfile, unittest, shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "design-dispatch"
sys.path.insert(0, str(ROOT / "scripts"))
from spatial import load, save
from planning import plan
from sync import checkout, review, apply, inputs, signatures
from sync_files import FORMATS, acad_tools
from managed_update import update_managed
from extensions import session
from sync_compare import index


def exercise(source, folder, cache=None):
    original = folder / "R1"
    checkout(source, original, FORMATS, cache=cache)
    rec, files, d = inputs(original)
    before = signatures(files)
    primary = folder / "edited"
    primary.mkdir()
    for f in files:
        if f.suffix != ".dwg":
            shutil.copyfile(f, primary / f.name)
    with session("dwg", cache) as (exe, mod):
        update_managed(
            original / "edit.dwg",
            primary / "edit.dwg",
            {
                "walls": {"P": {"move": [300, 0], "material": "natural-felt"}},
                "openings": {"DOOR-P": {"width": 1050}},
            },
            acad=acad_tools(exe, mod),
        )
    paths = inputs(primary)[1]
    prior = signatures(paths)
    one = review(primary, folder / "proposal", cache=cache)
    if one["status"] != "ready":
        raise AssertionError(one["blocked"])
    verified = apply(
        primary,
        folder / "proposal",
        folder / "R2",
        ["P/move", "P/material", "DOOR-P/width"],
        cache=cache,
    )
    conflict = folder / "parallel"
    conflict.mkdir()
    for f in paths:
        if f.suffix != ".skp":
            shutil.copyfile(f, conflict / f.name)
    w = dict(index(d, "walls")["P"], height=d["height"])
    for key in ("a", "b"):
        w[key] = [w[key][0] + 200, w[key][1]]
    with session("skp", cache) as (exe, mod):
        mod.merge_wall(
            original / "edit.skp",
            conflict / "edit.skp",
            "P",
            w,
            {"DOOR-P": index(d, "openings")["DOOR-P"]},
            dll=exe,
        )
    evidence = inputs(conflict)[1]
    before_conflict = signatures(evidence)
    both = review(conflict, folder / "conflict", cache=cache)
    if both["status"] != "conflict":
        raise AssertionError(both)
    assert (
        signatures(evidence) == before_conflict
        and not (folder / "conflict/proposal.json").exists()
    )
    assert signatures(files) == before and signatures(paths) == prior
    return verified, both


class NativeRoundtrip(unittest.TestCase):
    def test_exchange(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            src = folder / "office.json"
            doc = plan(load(ROOT / "assets/office-shell.json"), count=1, time_limit=25)[
                "candidates"
            ][0]["project"]
            # This test exercises a freely editable construction code. A specified assembly is locked separately.
            doc.pop("assemblies", None)
            save(src, doc)
            status, both = exercise(src, folder)
            self.assertEqual(set(status), set(FORMATS))
            self.assertTrue(all(item["verified"] for item in status.values()))
            self.assertEqual(set(both["conflicts"]["P/move"]), {"dwg", "skp"})
            self.assertEqual(
                {
                    q["after"] - q["before"]
                    for q in both["conflicts"]["P/move"].values()
                },
                {200, 300},
            )


if __name__ == "__main__":
    unittest.main()
