"""Verify a Design Dispatch candidate ZIP without running scripts or trusting its paths."""

from __future__ import annotations
from pathlib import Path
import argparse, csv, hashlib, json, re, stat, tempfile, zipfile
from xml.etree import ElementTree as ET
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from delivery import digest, required_files
from spatial import load, require
from verify_scene import verify

CORE = {
    "input.json",
    "qa.json",
    "architecture/checks.json",
    "architecture/design.html",
    "authoring/geometry.json",
    "authoring/plan.dxf",
    "authoring/model.obj",
    "authoring/model.mtl",
    "exchange/project.ifc",
    "exchange/project.dxf",
    "exchange/project.json",
    "exchange/mapping.json",
    "exchange/areas.json",
    "exchange/fixed.json",
    "interiors/layouts.json",
    "interiors/review.html",
    "release/index.html",
    "release/summary.json",
    "studio/estimate.json",
    "studio/materials.json",
    "studio/quantities.csv",
    "studio/schedule.csv",
    "studio/wall_faces.csv",
    "studio/takeoff.json",
    "technical/details.dxf",
    "technical/readback.json",
    "technical/walls.html",
    "technical/revision.json",
    "technical/revision.html",
}
GROUPS = {
    "dwg": {"authoring/plan.dwg", "authoring/dwg-readback.json"},
    "native_details": {"technical/details.dwg", "technical/dwg.json"},
    "sdk": {"authoring/model.skp", "authoring/skp-readback.json"},
    "blender": {
        "release/axon.png",
        "release/studio.blend",
        "release/blender-readback.json",
    },
    "perspective": {
        "release/interior.png",
        "release/interior.blend",
        "release/interior-readback.json",
    },
    "office": {"release/presentation.pptx"},
    "omni": {"studio/omni_check.json"},
}
ALLOWED = CORE.union(*GROUPS.values(), {"receipt.json"})


def strict_dict(items):
    obj = dict(items)
    require(len(obj) == len(items), "Duplicate receipt field")
    return obj


def unpack(path, target):
    """Only allow the named outputs. The supplied ZIP never selects an executable."""
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        names = set(archive.namelist())
        require(
            len(entries) == len(names) <= 256
            and sum(i.file_size for i in entries) <= 1024**3,
            "Duplicate names or excessive package size",
        )
        for item in entries:
            n = item.filename
            require(
                item.orig_filename == n
                and (
                    n in ALLOWED
                    or re.fullmatch(r"interiors/variant-[1-9][0-9]?\.svg", n)
                ),
                "Unexpected package member " + n,
            )
            mode = stat.S_IFMT(item.external_attr >> 16)
            require(
                mode in (0, stat.S_IFREG)
                and not item.flag_bits & 1
                and 0 < item.file_size <= 512 * 1024**2,
                "Invalid ZIP entry " + n,
            )
        require(CORE | {"receipt.json"} <= names, "Missing core deliverable")
        require(
            archive.getinfo("receipt.json").file_size < 1024**2, "Receipt too large"
        )
        proof = json.loads(archive.read("receipt.json"), object_pairs_hook=strict_dict)
        require(
            set(proof["files"]) == names - {"receipt.json"}, "Receipt inventory differs"
        )
        for key, group in GROUPS.items():
            if group & names or key in proof.get("options", []):
                require(group <= names, "Incomplete option " + key)
        for name, expected in proof["files"].items():
            dest = target / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            h = hashlib.sha256()
            with archive.open(name) as src, dest.open("xb") as dst:
                for chunk in iter(lambda: src.read(1024 * 1024), b""):
                    h.update(chunk)
                    dst.write(chunk)
            require(h.hexdigest() == expected, "Changed file " + name)
    return proof


def rebuilt_geometry(root, doc, layout):
    # Reconstruct only with the locally installed generator, never with files from the archive.
    import importlib.util

    def trusted(name):
        path = HERE.parent / "modules/authoring" / name
        spec = importlib.util.spec_from_file_location("dd_local_" + name[:-3], path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    source = trusted("run.py")
    geo = source.make_geometry(doc)
    trusted("furniture.py").furnish(geo, layout)
    require(
        json.loads(json.dumps(geo)) == load(root / "authoring/geometry.json"),
        "Object geometry differs from input and layout",
    )
    with tempfile.TemporaryDirectory() as work:
        tmp = Path(work)
        source.write_dxf(geo, tmp / "plan.dxf")
        source.write_obj(geo, tmp / "model.obj", tmp / "model.mtl")
        for name in ("plan.dxf", "model.obj", "model.mtl"):
            require(
                (tmp / name).read_text(encoding="utf8")
                == (root / "authoring" / name).read_text(encoding="utf8"),
                "Rebuilt geometry mismatch " + name,
            )


def verify_documents(root, proof):
    doc = load(root / "input.json")
    qa = load(root / "qa.json")
    require(
        proof["revision"] == qa["revision"] == doc["revision"],
        "Candidate revision differs",
    )
    require(
        set(required_files(doc)) <= set(proof["files"]), "Missing commission output"
    )
    require(qa["status"] == "ok" and not qa["issues"], "Unresolved production checks")
    core = verify(root, candidate=True)
    require(
        core["status"] == "ok"
        and all(core[k] == qa[k] for k in ("layout", "revision", "metrics")),
        "Stale QA summary",
    )
    layout = load(root / "interiors/layouts.json")
    require(layout["revision"] == doc["revision"], "Stale layout")
    require(
        load(root / "studio/estimate.json")["revision"] == doc["revision"],
        "Stale estimate",
    )
    require(
        not any(
            d.get("status") in ("pending", "open") for d in doc.get("decisions", [])
        ),
        "Open decisions",
    )
    rebuilt_geometry(root, doc, layout)
    selected = next(v for v in layout["variants"] if v["id"] == core["layout"])
    require(selected["status"] == "ok", "Layout is not cleared")
    expected = {
        f"interiors/variant-{i + 1}.svg" for i in range(len(layout["variants"]))
    }
    require(
        expected == {n for n in proof["files"] if n.endswith(".svg")},
        "Layout views missing",
    )
    for name in expected:
        svg = ET.parse(root / name).getroot()
        require(svg.tag.endswith("}svg") and len(svg) > 1, "Invalid layout SVG")
    rooms = load(root / "studio/materials.json")["rooms"]
    with (root / "studio/schedule.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))[1:]
    require(
        len(rows) == len(rooms) == len(doc["spaces"]),
        "Missing room from finish schedule",
    )
    for row, r, space in zip(rows, rooms, doc["spaces"]):
        require(
            row
            == [
                str(r[k])
                for k in ("id", "name", "material", "area", "joint", "limit", "review")
            ]
            and (r["id"], r["name"]) == (space["id"], space["name"])
            and r["area"] == core["metrics"]["areas"][r["id"]],
            "Material schedule disagrees with spaces",
        )
    return core


def check(
    path, *, sha256=None, profile=None, cache=None, require_native=False, previous=None
):
    path = Path(path).resolve(strict=True)
    actual = digest(path)
    require(
        sha256 is None or sha256.lower() == actual, "Independent ZIP digest mismatch"
    )
    with tempfile.TemporaryDirectory(prefix="dd-recv-") as tmp:
        root = Path(tmp) / "current"
        proof = unpack(path, root)
        core = verify_documents(root, proof)
        require(
            not proof.get("options") or set(proof["options"]) <= set(GROUPS),
            "Unknown edition option",
        )
        table = load(root / "technical/revision.json")
        chain = "not_supplied" if table["previous"] else "initial"
        if previous:
            from revision_report import snapshot
            from spatial import check_fixed

            prior = Path(tmp) / "previous"
            old = unpack(Path(previous), prior)
            verify_documents(prior, old)
            require(
                snapshot(prior) == table["previous"],
                "Previous ZIP does not match revision comparison",
            )
            check_fixed(load(prior / "input.json"), load(root / "input.json"))
            chain = "verified"
        from native_reopen import reopen

        options = profile or {}
        for key in ("dwg", "sdk", "blender", "office"):
            if options.get(key):
                require(
                    Path(options[key]).is_absolute() and Path(options[key]).is_file(),
                    "Invalid explicit local tool path " + key,
                )
        results = reopen(
            root,
            sdk=options.get("sdk"),
            blender=options.get("blender"),
            dwg=options.get("dwg"),
            office=options.get("office"),
            cache=cache,
        )
        missing = [rec["file"] for rec in results if rec["status"] != "verified"]
        require(
            not require_native or not missing,
            "Native readback unavailable " + ", ".join(missing),
        )
        require(digest(path) == actual, "Archive changed during readback")
        return dict(
            status="partial" if missing else "verified",
            revision=core["revision"],
            sha256=actual,
            external_digest_checked=sha256 is not None,
            files=len(proof["files"]),
            core="verified",
            workflow_bound=proof.get("workflow_bound"),
            metrics=core["metrics"],
            previous=chain,
            native=results,
            missing_native=missing,
            scope="File and model checks only. No approvals, permissions or running tasks are imported.",
        )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive", type=Path)
    p.add_argument("--sha256")
    p.add_argument("--previous", type=Path)
    p.add_argument("--profile", type=Path)
    p.add_argument("--cache", type=Path)
    p.add_argument("--require-native", action="store_true")
    args = p.parse_args()
    try:
        result = check(
            args.archive,
            sha256=args.sha256,
            profile=load(args.profile) if args.profile else None,
            cache=args.cache,
            require_native=args.require_native,
            previous=args.previous,
        )
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except Exception as e:
        sys.exit("BLOCKED " + type(e).__name__ + " " + str(e))


if __name__ == "__main__":
    main()
