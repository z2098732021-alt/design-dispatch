"""Read back candidate SketchUp and Blender files against the included geometry.

No user model is modified. Native software is called only when explicitly supplied.
"""

from __future__ import annotations

import ctypes as c
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _bounds(vertices):
    return [
        [min(v[i] for v in vertices) for i in range(3)],
        [max(v[i] for v in vertices) for i in range(3)],
    ]


def _expected_groups(geometry):
    expected = {}

    def add(name, vertices):
        if name in expected:
            raise ValueError(f"Duplicate expected group {name}")
        expected[name] = _bounds(vertices)

    for room in geometry["spaces"]:
        for index, tri in enumerate(room["triangles"]):
            add(f"floor_{room['id']}_{index}", [(x, y, 0) for x, y in tri])
    for box in geometry["boxes"] + geometry.get("parts", []):
        add(
            box["id"],
            [(x, y, z) for x, y in box["polygon"] for z in (box["z0"], box["z1"])],
        )
    return expected


def _skp_readback(path: Path, dll_path: Path, geometry):
    if dll_path.name.lower() != "sketchupapi.dll" or not dll_path.is_file():
        raise ValueError("Supply the installed SketchUpAPI.dll")
    expected = _expected_groups(geometry)
    # The API receives only an isolated copy of the user's model.
    temp = tempfile.TemporaryDirectory(prefix="dd-skp-read-")
    shadow = Path(temp.name) / path.name
    shutil.copyfile(path, shadow)
    handle = os.add_dll_directory(str(dll_path.parent))
    sdk = c.CDLL(str(dll_path))
    ref, ptr, size = c.c_void_p, c.byref, c.c_size_t
    sdk.SUGroupToDrawingElement.restype = ref

    def call(name, *args):
        code = getattr(sdk, "SU" + name)(*args)
        if code:
            raise RuntimeError(f"SketchUp {name} returned {code}")

    model = ref()
    sdk.SUInitialize()
    try:
        call("ModelCreateFromFile", ptr(model), str(shadow).encode("utf-8"))
        entities = ref()
        call("ModelGetEntities", model, ptr(entities))
        count = size()
        call("EntitiesGetNumGroups", entities, ptr(count))
        if count.value != len(expected):
            raise ValueError(f"SKP group count {count.value}, expected {len(expected)}")
        groups = (ref * count.value)()
        call("EntitiesGetGroups", entities, count, groups, ptr(count))
        seen = set()
        maximum = 0.0
        for raw in groups:
            name_obj = ref()
            call("StringCreate", ptr(name_obj))
            try:
                call("GroupGetName", ref(raw), ptr(name_obj))
                length = size()
                call("StringGetUTF8Length", name_obj, ptr(length))
                buffer = c.create_string_buffer(length.value + 1)
                written = size()
                call("StringGetUTF8", name_obj, len(buffer), buffer, ptr(written))
                name = buffer.value.decode("utf-8")
            finally:
                call("StringRelease", ptr(name_obj))
            if name not in expected or name in seen:
                raise ValueError(f"Unexpected or duplicate SKP group {name}")
            seen.add(name)
            box = (c.c_double * 6)()
            drawing = ref(sdk.SUGroupToDrawingElement(ref(raw)))
            call("DrawingElementGetBoundingBox", drawing, ptr(box))
            actual = [v * 25.4 for v in box]
            wanted = expected[name][0] + expected[name][1]
            error = max(abs(a - b) for a, b in zip(actual, wanted))
            if error > 0.1:
                raise ValueError(f"SKP group {name} differs by {error:.3f} mm")
            maximum = max(maximum, error)
        if seen != set(expected):
            raise ValueError(f"Missing SKP groups {sorted(set(expected) - seen)}")
        return {
            "file": "authoring/model.skp",
            "status": "verified",
            "groups": len(seen),
            "max_bbox_error_mm": maximum,
        }
    finally:
        if model:
            call("ModelRelease", ptr(model))
        sdk.SUTerminate()
        handle.close()
        temp.cleanup()


def _blend_readback(path: Path, blender: Path, root: Path):
    if not blender.is_file():
        raise ValueError(f"Blender executable missing {blender}")
    script = Path(__file__).with_name("blender_reopen.py")
    with tempfile.TemporaryDirectory(prefix="dd-blend-read-") as scratch:
        shadow = Path(scratch) / path.name
        shutil.copyfile(path, shadow)
        result = subprocess.run(
            [
                str(blender),
                "--background",
                "--factory-startup",
                "--disable-autoexec",
                str(shadow),
                "--python-exit-code",
                "1",
                "--python",
                str(script),
                "--",
                str(root),
                path.name,
                str(shadow),
            ],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
    if result.returncode:
        raise ValueError(
            f"Blender reopen failed for {path.name}: "
            + (result.stdout + result.stderr)[-1300:]
        )
    marker = "DD_REOPEN="
    for line in result.stdout.splitlines():
        if line.startswith(marker):
            return json.loads(line[len(marker) :])
    raise ValueError(f"Blender did not report readback for {path.name}")


def plan_entities(path):
    import ezdxf
    from collections import Counter

    def point(p):
        return tuple(round(float(v), 3) for v in list(p)[:2])

    entities = Counter()
    drawing = ezdxf.readfile(path)
    for item in drawing.modelspace():
        kind = item.dxftype()
        layer = item.dxf.layer
        if kind in ("POLYLINE", "LWPOLYLINE"):
            ring = [
                point(v)
                for v in (
                    item.points() if kind == "POLYLINE" else item.get_points("xy")
                )
            ]
            if not item.is_closed:
                raise ValueError("Unclosed plan polygon " + layer)
            feature = (
                "polygon",
                tuple(
                    sorted(
                        tuple(sorted(edge)) for edge in zip(ring, ring[1:] + ring[:1])
                    )
                ),
            )
        elif kind == "LINE":
            feature = (
                "line",
                tuple(sorted((point(item.dxf.start), point(item.dxf.end)))),
            )
        elif kind == "TEXT":
            feature = ("text", item.dxf.text, point(item.dxf.insert))
        else:
            raise ValueError("Unexpected plan entity " + kind)
        entities[(layer, feature)] += 1
    return entities


def dwg_readback(root, name, exe, cache):
    from extensions import session
    from detail_sheets import check_dxf

    with (
        session("dwg", cache, exe) as (binary, mod),
        tempfile.TemporaryDirectory(prefix="dd-dwg-read-") as work,
    ):
        path = Path(work) / "sheet.dwg"
        exported = path.with_suffix(".dxf")
        shutil.copyfile(root / name, path)
        mod.dwg_to_dxf(path, exported, executable=binary)
        if name == "authoring/plan.dwg":
            actual = plan_entities(exported)
            if actual != plan_entities(root / "authoring/plan.dxf"):
                raise ValueError("Reopened DWG layers or geometry differ")
            report = {"entities": sum(actual.values())}
        else:
            report = check_dxf(
                exported,
                _read(root / "input.json"),
                _read(root / "studio/takeoff.json"),
            )
    return dict(file=name, status="verified", **report)


def presentation(root, office):
    name = "release/presentation.pptx"
    with tempfile.TemporaryDirectory(prefix="dd-ppt-read-") as temp:
        copy = Path(temp) / "view.pptx"
        shutil.copyfile(root / name, copy)

        def call(action):
            return subprocess.run(
                [str(office), action, str(copy)], capture_output=True, timeout=180
            )

        try:
            result = call("validate")
            if result.returncode or b"Validation passed" not in result.stdout:
                raise ValueError("OfficeCLI validation failed")
        finally:
            call("close")
    return dict(
        file=name,
        status="verified",
        method="OfficeCLI validation and slide relationships",
    )


def reopen(root: Path, sdk=None, blender=None, dwg=None, office=None, cache=None):
    root = Path(root).resolve(strict=True)
    geometry = _read(root / "authoring/geometry.json")
    revision = _read(root / "input.json")["revision"]
    if geometry["revision"] != revision:
        raise ValueError("Input and geometry revisions differ")
    results = []
    for name in ("authoring/plan.dwg", "technical/details.dwg"):
        if (root / name).is_file():
            if not dwg:
                results.append(
                    dict(
                        file=name,
                        status="unavailable",
                        reason="AutoCAD Core Console not supplied",
                    )
                )
            else:
                try:
                    results.append(dwg_readback(root, name, dwg, cache))
                except FileNotFoundError as exc:
                    if "enable adapter" not in str(exc):
                        raise
                    results.append(
                        dict(
                            file=name,
                            status="unavailable",
                            reason="DWG adapter not installed",
                        )
                    )
    if (root / "release/presentation.pptx").is_file():
        results.append(
            presentation(root, office)
            if office
            else dict(
                file="release/presentation.pptx",
                status="unavailable",
                reason="OfficeCLI not supplied",
            )
        )
    skp = root / "authoring/model.skp"
    if skp.is_file():
        if sdk:
            results.append(_skp_readback(skp, Path(sdk).resolve(strict=True), geometry))
        else:
            results.append(
                {
                    "file": "authoring/model.skp",
                    "status": "unavailable",
                    "reason": "SketchUpAPI.dll was not supplied",
                }
            )
    for name in ("studio.blend", "interior.blend"):
        file = root / "release" / name
        if file.is_file():
            if blender:
                results.append(
                    _blend_readback(file, Path(blender).resolve(strict=True), root)
                )
            else:
                results.append(
                    {
                        "file": "release/" + name,
                        "status": "unavailable",
                        "reason": "Blender executable was not supplied",
                    }
                )
    return results


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--sdk", type=Path)
    p.add_argument("--blender", type=Path)
    args = p.parse_args()
    print(json.dumps(reopen(args.root, args.sdk, args.blender), ensure_ascii=False))
