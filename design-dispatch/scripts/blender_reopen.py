"""Trusted read-only Blender helper for native_reopen.py."""

import json
import math
import sys
from pathlib import Path

import bpy

args = sys.argv[sys.argv.index("--") + 1 :]
root = Path(args[0]).resolve(strict=True)
name = args[1]
path = (root / "release" / name).resolve(strict=True)
shadow = Path(args[2]).resolve(strict=True)
if Path(bpy.data.filepath).resolve() != shadow or not path.is_file():
    raise ValueError("Blender opened an unexpected file")


def read(relative):
    return json.loads((root / relative).read_text(encoding="utf-8-sig"))


doc = read("input.json")
geo = read("authoring/geometry.json")
scene = bpy.context.scene
if scene.get("revision") != doc["revision"]:
    raise ValueError("BLEND scene revision differs from input")
if scene.get("design_fixtures") != len(geo["fixtures"]):
    raise ValueError("BLEND furniture count differs from geometry")


def actual_bounds(ob):
    world = [ob.matrix_world @ v.co for v in ob.data.vertices]
    return [
        [min(v[i] for v in world) for i in range(3)],
        [max(v[i] for v in world) for i in range(3)],
    ]


largest_error = 0.0
boxes = geo["boxes"]
for item in boxes:
    ob = scene.objects.get(item["id"])
    if ob is None or ob.type != "MESH":
        raise ValueError(f"BLEND missing structure {item['id']}")
    vertices = [
        (*point, height)
        for point in item["polygon"]
        for height in (item["z0"], item["z1"])
    ]
    expected = [
        [min(v[i] for v in vertices) for i in range(3)],
        [max(v[i] for v in vertices) for i in range(3)],
    ]
    actual_vertices = sorted(tuple(ob.matrix_world @ v.co) for v in ob.data.vertices)
    expected_vertices = sorted(tuple(v) for v in vertices)
    if len(actual_vertices) != len(expected_vertices):
        raise ValueError(f"BLEND structure {item['id']} has a different vertex count")
    error = max(
        abs(actual_vertices[i][j] - expected_vertices[i][j])
        for i in range(len(expected_vertices))
        for j in range(3)
    )
    if error > 0.1:
        raise ValueError(f"BLEND structure {item['id']} differs by {error:.3f} mm")
    largest_error = max(largest_error, error)

ids = {ob.get("fixture") for ob in scene.objects if ob.get("fixture")}
expected_ids = {item["id"] for item in geo["fixtures"]}
if ids != expected_ids:
    raise ValueError(f"BLEND furniture identifiers differ {sorted(expected_ids - ids)}")
for item in geo["fixtures"]:
    suffix = "seat" if "chair" in item["kind"] else "desk"
    ob = scene.objects.get(item["id"] + " " + suffix)
    if ob is None or ob.get("fixture") != item["id"]:
        raise ValueError(f"BLEND missing furniture footprint {item['id']}")
    actual = actual_bounds(ob)
    cx = item["x_mm"] + item["width_mm"] / 2
    cy = item["y_mm"] + item["depth_mm"] / 2
    error = max(
        abs((actual[0][i] + actual[1][i]) / 2 - target)
        for i, target in enumerate((cx, cy))
    )
    if error > 0.1:
        raise ValueError(f"BLEND furniture {item['id']} moved by {error:.3f} mm")
    largest_error = max(largest_error, error)

if name == "interior.blend":
    if (
        scene.get("view") != "meeting"
        or scene.get("drawing_revision") != doc["revision"]
    ):
        raise ValueError("Interior view or revision marker differs")
    if not scene.camera or scene.camera.name != "Meeting eye level":
        raise ValueError("Interior camera missing")
    camera = list(scene.camera.location)
    proof = read("release/interior-readback.json")
    if (
        math.dist(camera, proof["camera"]) > 0.1
        or abs(scene.camera.data.lens - proof["lens"]) > 0.01
    ):
        raise ValueError("Reopened viewpoint differs")
    if not all(math.isfinite(x) for x in camera) or camera[2] < 1000:
        raise ValueError("Interior camera invalid")
else:
    if not scene.camera:
        raise ValueError("Studio camera missing")
    camera = list(scene.camera.location)

print(
    "DD_REOPEN="
    + json.dumps(
        {
            "file": "release/" + name,
            "status": "verified",
            "revision": doc["revision"],
            "structure_count": len(boxes),
            "furniture_count": len(ids),
            "max_position_error_mm": largest_error,
            "camera_mm": camera,
        },
        allow_nan=False,
    )
)
