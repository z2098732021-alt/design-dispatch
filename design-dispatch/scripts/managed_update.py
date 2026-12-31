"""Update only identified Design Dispatch DXF/DWG entities, saving to a new file.

Changes: {"walls": {"W1": {"move": [dx,dy], "material": "stone"}},
          "openings": {"D1": {"width": 1000}}}.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import tempfile
from collections import Counter
from pathlib import Path

import ezdxf

import dxf_io

STAGE_ROOT = Path(tempfile.gettempdir())
TOL = 1e-5


def _near(a, b):
    return math.isclose(float(a), float(b), rel_tol=0, abs_tol=TOL)


def _xy(value, label):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(f"{label}: expected [x,y]")
    result = [float(value[0]), float(value[1])]
    if not all(math.isfinite(v) for v in result):
        raise ValueError(f"{label}: non-finite coordinate")
    return result


def _safe_diagnostics(decoded):
    blocking = []
    for item in decoded["diagnostics"]:
        # Non-managed annotations can be left untouched. A malformed DD layer
        # remains a blocker, as it may be a copied or untagged component.
        match = re.search(r"layer=([^ ]+)", item)
        if "unmapped " in item and match and not match.group(1).startswith("DD_"):
            continue
        blocking.append(item)
    return blocking


def _unrelated_signature(path):
    """Compare supported unrelated modelspace entities across native round-trips."""
    drawing = ezdxf.readfile(str(path))
    signatures = []

    def point(v):
        return tuple(round(float(v[i]), 5) for i in range(3))

    for entity in drawing.modelspace():
        if entity.dxf.layer.startswith("DD_"):
            continue
        typ = entity.dxftype()
        marker = f"handle={entity.dxf.handle} layer={entity.dxf.layer} type={typ}"
        if entity.xdata is not None:
            raise ValueError(
                f"{marker}: unrelated XDATA cannot be certified for preservation"
            )
        base = [typ, entity.dxf.layer]
        if typ == "LINE":
            base += [point(entity.dxf.start), point(entity.dxf.end)]
        elif typ == "CIRCLE":
            base += [point(entity.dxf.center), round(float(entity.dxf.radius), 5)]
        elif typ == "ARC":
            base += [
                point(entity.dxf.center),
                round(float(entity.dxf.radius), 5),
                round(float(entity.dxf.start_angle), 5),
                round(float(entity.dxf.end_angle), 5),
            ]
        elif typ == "TEXT":
            base += [
                entity.dxf.text,
                point(entity.dxf.insert),
                round(float(entity.dxf.height), 5),
                round(float(entity.dxf.get("rotation", 0)), 5),
            ]
        elif typ == "MTEXT":
            base += [
                entity.text,
                point(entity.dxf.insert),
                round(float(entity.dxf.char_height), 5),
                round(float(entity.dxf.get("width", 0)), 5),
            ]
        elif typ == "LWPOLYLINE":
            base += [
                tuple(
                    tuple(round(float(v), 5) for v in p)
                    for p in entity.get_points("xyb")
                ),
                bool(entity.closed),
            ]
        elif typ == "POLYLINE" and entity.is_2d_polyline:
            base += [
                tuple(
                    (point(v.dxf.location), round(float(v.dxf.get("bulge", 0)), 5))
                    for v in entity.vertices
                ),
                bool(entity.is_closed),
            ]
        elif typ == "POINT":
            base += [point(entity.dxf.location)]
        else:
            raise ValueError(
                f"{marker}: unrelated entity type is not certified for preservation"
            )
        signatures.append(json.dumps(base, ensure_ascii=False, sort_keys=True))
    return Counter(signatures)


def _preflight(path, module):
    decoded = module.read_dxf(path)
    issues = _safe_diagnostics(decoded)
    if issues:
        raise ValueError("ambiguous source DXF:\n" + "\n".join(issues))
    drawing = ezdxf.readfile(str(path))
    if not decoded.get("project_id"):
        raise ValueError("source drawing lacks a stable project ID")
    for entity in drawing.modelspace():
        layer = entity.dxf.layer
        if not layer.startswith("DD_"):
            continue
        kindinfo = module._layer_info(layer)
        if kindinfo is None:
            raise ValueError(
                f"handle={entity.dxf.handle} layer={layer}: unrecognized managed layer"
            )
        tags = module._tags(entity)
        kind, level, _ = kindinfo
        if (
            not tags.get("id")
            or tags.get("kind") != kind
            or tags.get("level") != level
            or tags.get("guid") != module._guid(decoded["project_id"], kind, tags["id"])
        ):
            raise ValueError(
                f"handle={entity.dxf.handle} layer={layer}: missing or inconsistent stable marker"
            )
    return drawing, decoded


def _changes(changes, before):
    if not isinstance(changes, dict) or not changes:
        raise ValueError("changes: expected nonempty object")
    if set(changes) - {"walls", "openings"}:
        raise ValueError(
            f"changes: unsupported kinds {sorted(set(changes) - {'walls', 'openings'})}"
        )
    wall_updates, door_updates = {}, {}
    for key, update in changes.get("walls", {}).items():
        if key not in before["walls"]:
            raise ValueError(f"/walls/{key}: no identified source wall")
        if (
            not isinstance(update, dict)
            or not update
            or set(update) - {"move", "a", "b", "material"}
        ):
            raise ValueError(f"/walls/{key}: only move, a+b, material are allowed")
        if "move" in update and ("a" in update or "b" in update):
            raise ValueError(f"/walls/{key}: use move or a+b")
        wall = before["walls"][key]
        if "move" in update:
            delta = _xy(update["move"], f"/walls/{key}/move")
        elif "a" in update or "b" in update:
            if "a" not in update or "b" not in update:
                raise ValueError(f"/walls/{key}: a and b must be supplied together")
            a, b = (
                _xy(update["a"], f"/walls/{key}/a"),
                _xy(update["b"], f"/walls/{key}/b"),
            )
            delta = [a[i] - wall["a"][i] for i in range(2)]
            if any(not _near(b[i] - wall["b"][i], delta[i]) for i in range(2)):
                raise ValueError(
                    f"/walls/{key}: only rigid wall translation is supported"
                )
        else:
            delta = [0.0, 0.0]
        material = update.get("material", wall["material"])
        if material is not None and (not isinstance(material, str) or not material):
            raise ValueError(f"/walls/{key}/material: expected nonempty string or null")
        wall_updates[key] = {"delta": delta, "material": material}
    for key, update in changes.get("openings", {}).items():
        if key not in before["openings"]:
            raise ValueError(f"/openings/{key}: no identified source door")
        if not isinstance(update, dict) or set(update) not in (
            {"width"},
            {"width", "offset"},
        ):
            raise ValueError(f"/openings/{key}: only width is allowed")
        width = float(update["width"])
        if not math.isfinite(width) or width <= 0:
            raise ValueError(f"/openings/{key}/width: must be positive")
        prior = before["openings"][key]
        offset = float(update.get("offset", prior["offset"]))
        if not _near(offset, prior["offset"]) and not _near(
            offset + width / 2, prior["offset"] + prior["width"] / 2
        ):
            raise ValueError("Maintain start or center when resizing a door")
        door_updates[key] = width
    if not wall_updates and not door_updates:
        raise ValueError("changes: no managed entity selected")
    for key, door in before["openings"].items():
        wall = before["walls"][door["wall"]]
        width = door_updates.get(key, door["width"])
        offset = changes.get("openings", {}).get(key, {}).get("offset", door["offset"])
        if offset < -TOL or offset + width > math.dist(wall["a"], wall["b"]) + TOL:
            raise ValueError(f"/openings/{key}: new width exceeds host wall")
    return wall_updates, door_updates


def _patch_dxf(source, target, changes, module, target_doc=None):
    drawing, before = _preflight(source, module)
    unrelated_before = _unrelated_signature(source)
    walls, doors = _changes(changes, before)
    for key, update in walls.items():
        old = before["walls"][key]
        entity = drawing.entitydb[old["handle"]]
        dx, dy = update["delta"]
        entity.dxf.start = (old["a"][0] + dx, old["a"][1] + dy, entity.dxf.start.z)
        entity.dxf.end = (old["b"][0] + dx, old["b"][1] + dy, entity.dxf.end.z)
        layer = module._layer("walls", old["level"], update["material"])
        if layer not in drawing.layers:
            drawing.layers.new(layer)
        entity.dxf.layer = layer
    for key, old in before["openings"].items():
        host = old["wall"]
        delta = walls.get(host, {}).get("delta", [0.0, 0.0])
        if host not in walls and key not in doors:
            continue
        entity = drawing.entitydb[old["handle"]]
        wall = before["walls"][host]
        length = math.dist(wall["a"], wall["b"])
        unit = [(wall["b"][i] - wall["a"][i]) / length for i in range(2)]
        offset = changes.get("openings", {}).get(key, {}).get("offset", old["offset"])
        start = [
            old["a"][i] + delta[i] + unit[i] * (offset - old["offset"])
            for i in range(2)
        ]
        width = doors.get(key, old["width"])
        end = [start[i] + unit[i] * width for i in range(2)]
        entity.dxf.start = (*start, entity.dxf.start.z)
        entity.dxf.end = (*end, entity.dxf.end.z)
    if target_doc is not None:
        from spatial import digest, normalize

        for room in target_doc["spaces"]:
            old = before["spaces"][room["id"]]
            entity = drawing.entitydb[old["handle"]]
            if entity.dxftype() != "LWPOLYLINE" or not entity.closed:
                raise ValueError("Unsupported region " + room["id"])
            if old["polygon"] != room["polygon"]:
                entity.set_points(room["polygon"], format="xy")
        for lvl in before["levels"].values():
            marker = drawing.entitydb[lvl["handle"]]
            module._tag(
                marker,
                **dict(module._tags(marker), sync_base=digest(normalize(target_doc))),
            )
    drawing.saveas(str(target))
    if _unrelated_signature(target) != unrelated_before:
        raise ValueError("unrelated entities changed during DXF patch")
    after = module.read_dxf(target)
    issues = _safe_diagnostics(after)
    if issues:
        raise ValueError("patched DXF has diagnostics:\n" + "\n".join(issues))
    if set(after["walls"]) != set(before["walls"]) or set(after["openings"]) != set(
        before["openings"]
    ):
        raise ValueError("managed IDs changed during patch")
    for key, old in before["walls"].items():
        new = after["walls"][key]
        delta = walls.get(key, {}).get("delta", [0.0, 0.0])
        material = walls.get(key, {}).get("material", old["material"])
        if (
            new["guid"] != old["guid"]
            or new["material"] != material
            or any(
                not _near(new[p][i], old[p][i] + delta[i])
                for p in ("a", "b")
                for i in range(2)
            )
        ):
            raise ValueError(f"/walls/{key}: post-write mismatch")
    for key, old in before["openings"].items():
        new = after["openings"][key]
        if (
            new["guid"] != old["guid"]
            or new["wall"] != old["wall"]
            or not _near(
                new["offset"],
                changes.get("openings", {}).get(key, {}).get("offset", old["offset"]),
            )
            or not _near(new["width"], doors.get(key, old["width"]))
        ):
            raise ValueError(f"/openings/{key}: post-write mismatch")
    return before, after, unrelated_before


def update_managed(
    source,
    output,
    changes,
    *,
    dxf_io_path=None,
    stage_root=STAGE_ROOT,
    target_doc=None,
    acad=None,
):
    """Patch identified wall/door entities and save a new DXF or DWG.

    Existing output paths, uncertain IDs, unsupported edits, and unrelated
    changes to managed geometry are rejected. Non-managed entities are retained.
    """
    source, output = Path(source).resolve(), Path(output).resolve()
    if not source.is_file() or source.suffix.lower() not in (".dxf", ".dwg"):
        raise ValueError("source must be an existing DXF or DWG")
    if output.suffix.lower() != source.suffix.lower():
        raise ValueError("source and output extensions must match")
    if output.exists():
        raise FileExistsError(f"refusing to overwrite {output}")
    module = dxf_io
    if dxf_io_path and Path(dxf_io_path).resolve() != Path(module.__file__).resolve():
        raise ValueError("Use installed DXF reader")
    if source.suffix.lower() == ".dwg":
        if acad is None:
            import acad_sync as acad
        dwg_to_dxf, dxf_to_dwg = acad.dwg_to_dxf, acad.dxf_to_dwg
    stage_root = Path(stage_root).resolve()
    if source.suffix.lower() == ".dwg":
        str(stage_root).encode("ascii")
    stage_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="dd_update_", dir=stage_root) as scratch:
        scratch = Path(scratch)
        if source.suffix.lower() == ".dwg":
            staged_source = scratch / "source.dwg"
            shutil.copy2(source, staged_source)
            source_dxf = scratch / "source.dxf"
            dwg_to_dxf(staged_source, source_dxf)
        else:
            source_dxf = source
        patched = scratch / "patched.dxf"
        before, after, unrelated_before = _patch_dxf(
            source_dxf, patched, changes, module, target_doc
        )
        if source.suffix.lower() == ".dwg":
            staged_output = scratch / "patched.dwg"
            dxf_to_dwg(patched, staged_output)
            reopened = scratch / "reopened.dxf"
            dwg_to_dxf(staged_output, reopened)
            if _unrelated_signature(reopened) != unrelated_before:
                raise ValueError("unrelated entities changed during DWG round-trip")
            final = module.read_dxf(reopened)
            issues = _safe_diagnostics(final)
            if issues:
                raise ValueError("DWG native reopen diagnostics:\n" + "\n".join(issues))
            for kind in ("walls", "openings", "columns", "spaces", "entrances"):
                if set(final[kind]) != set(after[kind]):
                    raise ValueError(f"DWG round-trip {kind} IDs changed")
            for key, wall in after["walls"].items():
                got = final["walls"][key]
                if (
                    got["guid"] != wall["guid"]
                    or got["material"] != wall["material"]
                    or any(
                        not _near(got[p][i], wall[p][i])
                        for p in ("a", "b")
                        for i in range(2)
                    )
                ):
                    raise ValueError(f"DWG round-trip wall {key} differs")
            for key, door in after["openings"].items():
                got = final["openings"][key]
                if (
                    got["guid"] != door["guid"]
                    or got["wall"] != door["wall"]
                    or not _near(got["width"], door["width"])
                    or not _near(got["offset"], door["offset"])
                ):
                    raise ValueError(f"DWG round-trip door {key} differs")
            candidate = staged_output
        else:
            candidate = patched
        output.parent.mkdir(parents=True, exist_ok=True)
        if output.exists():
            raise FileExistsError(f"refusing to overwrite {output}")
        with candidate.open("rb") as src, output.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    return {
        "source": str(source),
        "output": str(output),
        "updated_wall_ids": sorted(changes.get("walls", {})),
        "updated_opening_ids": sorted(changes.get("openings", {})),
        "wall_count": len(after["walls"]),
        "opening_count": len(after["openings"]),
        "diagnostics": [],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Patch identified DD walls and doors into a new DXF/DWG"
    )
    parser.add_argument("source")
    parser.add_argument("output")
    parser.add_argument("--changes-json", required=True)
    parser.add_argument("--dxf-io", help="path to scripts/dxf_io.py")
    parser.add_argument("--stage-root", help="ASCII temporary staging directory")
    parser.add_argument("--report-json")
    args = parser.parse_args(argv)
    try:
        changes = json.loads(Path(args.changes_json).read_text(encoding="utf-8-sig"))
        result = update_managed(
            args.source,
            args.output,
            changes,
            dxf_io_path=args.dxf_io,
            stage_root=args.stage_root or STAGE_ROOT,
        )
        result["status"] = "ok"
        code = 0
    except Exception as exc:
        result, code = {"status": "error", "diagnostics": [str(exc)]}, 1
    encoded = json.dumps(result, ensure_ascii=False, indent=2)
    if args.report_json:
        with Path(args.report_json).open("x", encoding="utf8") as f:
            f.write(encoded + "\n")
    else:
        print(encoded)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
