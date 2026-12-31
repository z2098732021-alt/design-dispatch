"""Design Dispatch Blender 5.3 local exchange. Run inside Blender with --python.

One Blender unit is one millimetre. Source IDs are UUIDv5 custom properties,
while readback geometry comes from actual evaluated object meshes/transforms.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import uuid
from pathlib import Path

import bpy
from mathutils import Vector

PREFIX = "DD_"
TOL = 0.01  # Blender mesh coordinates use float32; 0.01 mm at this scene size.


def _guid(project, kind, key):
    return str(
        uuid.uuid5(
            uuid.NAMESPACE_URL, f"design-dispatch-blender/{project}/{kind}/{key}"
        )
    )


def _xy(value):
    p = [float(value[0]), float(value[1])]
    if not all(math.isfinite(x) for x in p):
        raise ValueError("non-finite coordinate")
    return p


def _levels(doc):
    raw = doc.get("levels") or [
        {"id": "L1", "name": "首层", "elevation": 0, "height": doc.get("height", 3000)}
    ]
    result = {}
    for item in raw:
        key = str(item["id"])
        if key in result:
            raise ValueError(f"/levels/{key}: duplicate")
        result[key] = {
            "id": key,
            "name": str(item.get("name", key)),
            "elevation": float(item["elevation"]),
            "height": float(item["height"]),
        }
        if result[key]["height"] <= 0:
            raise ValueError(f"/levels/{key}/height: must be positive")
    return result


def _source(doc):
    if doc.get("units") != "mm":
        raise ValueError("/units: expected mm")
    levels = _levels(doc)
    first = next(iter(levels))
    result = {
        "project_id": str(doc.get("project_id", doc.get("project", "project"))),
        "project": str(doc.get("project", "Project")),
        "levels": levels,
        "walls": {},
        "openings": {},
        "columns": {},
        "spaces": {},
    }
    for kind in ("walls", "openings", "columns", "spaces"):
        for i, raw in enumerate(doc.get(kind, [])):
            item = dict(raw)
            key = str(item["id"])
            if key in result[kind]:
                raise ValueError(f"/{kind}/{i}/id: duplicate {key}")
            if kind != "openings":
                item["level"] = str(item.get("level", first))
                if item["level"] not in levels:
                    raise ValueError(f"/{kind}/{i}/level: unknown")
            result[kind][key] = item
    for key, op in result["openings"].items():
        wall = result["walls"].get(str(op["wall"]))
        if not wall:
            raise ValueError(f"/openings/{key}/wall: unknown")
        length = math.dist(_xy(wall["a"]), _xy(wall["b"]))
        start, end = float(op["offset"]), float(op["offset"]) + float(op["width"])
        if (
            length <= 0
            or float(op["height"]) <= 0
            or start < 0
            or end > length
            or end <= start
        ):
            raise ValueError(f"/openings/{key}: outside host")
    return result


def _box(x0, x1, y0, y1, z0, z1):
    verts = [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
    faces = [
        (0, 2, 3, 1),
        (4, 5, 7, 6),
        (0, 1, 5, 4),
        (1, 3, 7, 5),
        (3, 2, 6, 7),
        (2, 0, 4, 6),
    ]
    return verts, faces


def _prism(poly, height):
    pts = [_xy(p) for p in poly]
    if len(pts) < 3:
        raise ValueError("polygon requires 3 points")
    n = len(pts)
    vertices = [(x, y, z) for z in (0, height) for x, y in pts]
    faces = [tuple(reversed(range(n))), tuple(range(n, 2 * n))]
    faces += [(i, (i + 1) % n, (i + 1) % n + n, i + n) for i in range(n)]
    return vertices, faces


def _mesh_object(name, vertices, faces, collection):
    mesh = bpy.data.meshes.new(name + "_mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    return obj


def _material(obj, name):
    label = "DD_MAT_" + (str(name) if name is not None else "~NONE~")
    material = bpy.data.materials.get(label) or bpy.data.materials.new(label)
    obj.data.materials.append(material)


def _tag(obj, project, kind, key, level, **metadata):
    obj["dd_kind"] = kind
    obj["dd_id"] = str(key)
    obj["dd_guid"] = _guid(project, kind, str(key))
    obj["dd_level"] = str(level)
    for name, value in metadata.items():
        obj["dd_" + name] = (
            json.dumps(value, ensure_ascii=False)
            if isinstance(value, (dict, list, tuple))
            else value
        )


def _meta(obj, key):
    value = obj.get("dd_" + key)
    if isinstance(value, str) and value[:1] in ("[", "{"):
        return json.loads(value)
    return value


def _collection():
    collection = bpy.data.collections.new("Design Dispatch Components")
    bpy.context.scene.collection.children.link(collection)
    return collection


def _build(doc):
    data = _source(doc)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 0.001
    scene["dd_project_id"] = data["project_id"]
    scene["dd_sync_base"] = doc.get("_sync_base", "")
    scene["dd_project"] = data["project"]
    scene["dd_levels"] = json.dumps(data["levels"], ensure_ascii=False)
    collection = bpy.data.collections.get("Design Dispatch Components") or _collection()
    changes = doc.get("_rebuild") if doc.get("_sync_base") else None
    current = [
        (obj.get("dd_kind"), obj.get("dd_id"), obj.get("dd_part"))
        for obj in scene.objects
        if obj.get("dd_kind")
    ]
    manifest = [list(obj) for obj in current]

    def mark(kind, key, part=None):
        manifest.append([kind, str(key), part])

    for key, wall in data["walls"].items():
        a, b = _xy(wall["a"]), _xy(wall["b"])
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        if length <= 0 or float(wall["thickness"]) <= 0:
            raise ValueError(f"/walls/{key}: invalid length or thickness")
        level = wall["level"]
        height = data["levels"][level]["height"]
        gaps = sorted(
            [
                (float(op["offset"]), float(op["offset"]) + float(op["width"]), oid)
                for oid, op in data["openings"].items()
                if str(op["wall"]) == key
            ]
        )
        spans, cursor = [], 0.0
        for start, end, oid in gaps:
            if start < cursor - TOL:
                raise ValueError(f"/walls/{key}: overlapping openings at {oid}")
            if start > cursor + TOL:
                spans.append((cursor, start))
            cursor = end
        if cursor < length - TOL:
            spans.append((cursor, length))
        if not spans:
            raise ValueError(f"/walls/{key}: openings consume entire wall")
        angle = math.atan2(dy, dx)
        if changes is not None and key not in changes["walls"]:
            continue
        for part, (x0, x1) in enumerate(spans):
            verts, faces = _box(
                x0,
                x1,
                -float(wall["thickness"]) / 2,
                float(wall["thickness"]) / 2,
                0,
                height,
            )
            obj = _mesh_object(f"DD_WALL_{key}_P{part:03d}", verts, faces, collection)
            obj.location = (a[0], a[1], data["levels"][level]["elevation"])
            obj.rotation_euler.z = angle
            _material(obj, wall.get("material"))
            _tag(
                obj,
                data["project_id"],
                "wall",
                key,
                level,
                part=part,
                span=[x0, x1],
                a=a,
                b=b,
                thickness=float(wall["thickness"]),
                height=height,
                base_location=list(obj.location),
                base_angle=angle,
            )
            mark("wall", key, part)
    for key, op in data["openings"].items():
        if changes is not None and key not in changes["openings"]:
            continue
        wall = data["walls"][str(op["wall"])]
        a, b = _xy(wall["a"]), _xy(wall["b"])
        length = math.dist(a, b)
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        width, height = float(op["width"]), float(op["height"])
        depth = min(float(wall["thickness"]), 40.0)
        verts, faces = _box(-width / 2, width / 2, -depth / 2, depth / 2, 0, height)
        obj = _mesh_object(f"DD_DOOR_{key}", verts, faces, collection)
        center = float(op["offset"]) + width / 2
        level = wall["level"]
        obj.location = (
            a[0] + ux * center,
            a[1] + uy * center,
            data["levels"][level]["elevation"],
        )
        obj.rotation_euler.z = math.atan2(uy, ux)
        _material(obj, op.get("material", "door"))
        _tag(
            obj,
            data["project_id"],
            "door",
            key,
            level,
            wall=str(op["wall"]),
            base_center=list(obj.location),
            base_angle=obj.rotation_euler.z,
            depth=depth,
            height=height,
            original_width=width,
        )
        mark("door", key)
    for kind in ("columns", "spaces"):
        for key, item in data[kind].items():
            if changes is not None and key not in changes[kind]:
                continue
            level = item["level"]
            height = data["levels"][level]["height"] if kind == "columns" else 0.0
            poly = [_xy(p) for p in item["polygon"]]
            if kind == "columns":
                verts, faces = _prism(poly, height)
            else:
                verts, faces = [(x, y, 0) for x, y in poly], [tuple(range(len(poly)))]
            obj = _mesh_object(
                f"DD_{kind.upper()[:-1]}_{key}", verts, faces, collection
            )
            obj.location.z = data["levels"][level]["elevation"]
            _material(
                obj, item.get("material") if kind == "columns" else item.get("floor")
            )
            _tag(
                obj,
                data["project_id"],
                kind[:-1],
                key,
                level,
                polygon=poly,
                height=height,
                name=item.get("name"),
            )
            mark(kind[:-1], key)
    scene["dd_manifest"] = json.dumps(manifest, ensure_ascii=False)
    return data


def _diag(out, code, obj=None, detail=""):
    out["diagnostics"].append(
        {
            "code": code,
            "object": obj.name if obj else None,
            "kind": obj.get("dd_kind") if obj else None,
            "id": obj.get("dd_id") if obj else None,
            "detail": detail,
        }
    )


def _near(a, b, tol=TOL):
    return abs(float(a) - float(b)) <= tol


def _vecnear(a, b):
    return len(a) == len(b) and all(_near(x, y) for x, y in zip(a, b))


def _world_vertices(obj):
    return [obj.matrix_world @ v.co for v in obj.data.vertices]


def _material_name(obj):
    if len(obj.material_slots) != 1 or obj.material_slots[0].material is None:
        raise ValueError("expected one assigned material")
    name = obj.material_slots[0].material.name
    material = name[len("DD_MAT_") :] if name.startswith("DD_MAT_") else name
    return None if material == "~NONE~" else material


def _read_scene():
    scene = bpy.context.scene
    bpy.context.view_layer.update()
    out = {
        "project_id": scene.get("dd_project_id"),
        "project": scene.get("dd_project"),
        "units": "mm",
        "levels": {},
        "walls": {},
        "openings": {},
        "columns": {},
        "spaces": {},
        "diagnostics": [],
    }
    out["sync_base"] = scene.get("dd_sync_base")
    if scene.unit_settings.system != "METRIC" or not _near(
        scene.unit_settings.scale_length, 0.001, 0.0000001
    ):
        _diag(out, "invalid_scale", detail="Expected metric millimetres")
    if not out["project_id"]:
        _diag(
            out,
            "missing_project_id",
            detail="scene has no Design Dispatch project marker",
        )
    try:
        out["levels"] = json.loads(scene.get("dd_levels", "{}"))
        manifest = json.loads(scene.get("dd_manifest", "[]"))
    except (ValueError, TypeError) as exc:
        _diag(out, "invalid_scene_manifest", detail=str(exc))
        manifest = []
    indexed = {}
    for obj in scene.objects:
        kind = obj.get("dd_kind")
        if kind is None:
            if obj.name.startswith(PREFIX):
                _diag(
                    out, "missing_marker", obj, "DD-named object has no dd_kind marker"
                )
            continue
        if (
            obj.modifiers
            or obj.constraints
            or obj.animation_data
            or obj.parent
            or obj.children
            or getattr(obj.data, "shape_keys", None)
        ):
            _diag(
                out,
                "unsupported_custom_object",
                obj,
                "Keep custom detail outside managed meshes",
            )
            continue
        key = obj.get("dd_id")
        part = obj.get("dd_part") if kind == "wall" else None
        signature = (kind, str(key), part)
        if kind not in ("wall", "door", "column", "space") or not key:
            _diag(out, "unrecognized_marker", obj, f"kind={kind}, id={key}")
            continue
        if signature in indexed:
            _diag(
                out,
                "duplicate_component",
                obj,
                f"same marker as {indexed[signature].name}",
            )
            continue
        indexed[signature] = obj
        if obj.get("dd_guid") != _guid(out["project_id"], kind, key):
            _diag(out, "unstable_id", obj, "GUID does not match project/kind/id")
    for kind, key, part in manifest:
        if (kind, str(key), part) not in indexed:
            _diag(out, "missing_component", detail=f"kind={kind} id={key} part={part}")
    for signature, obj in indexed.items():
        if list(signature) not in manifest:
            _diag(
                out,
                "unmanifested_component",
                obj,
                "tagged object absent from scene manifest",
            )
        if obj.type != "MESH":
            _diag(out, "non_mesh_component", obj, f"object type {obj.type}")
    wall_parts = {}
    for (kind, key, part), obj in indexed.items():
        if kind != "wall" or obj.type != "MESH":
            continue
        try:
            a, b = _meta(obj, "a"), _meta(obj, "b")
            span = _meta(obj, "span")
            thick, height = float(_meta(obj, "thickness")), float(_meta(obj, "height"))
            baseline = _meta(obj, "base_location")
            angle = float(_meta(obj, "base_angle"))
            if len(obj.data.vertices) != 8 or len(obj.data.polygons) != 6:
                raise ValueError("wall box topology changed")
            if any(
                not _near(obj.rotation_euler[i], angle if i == 2 else 0)
                for i in range(3)
            ):
                raise ValueError("wall rotated")
            direction = (math.cos(angle), math.sin(angle))
            normal = (-direction[1], direction[0])
            local, _ = _box(span[0], span[1], -thick / 2, thick / 2, 0, height)
            world = _world_vertices(obj)
            expected = [
                (
                    baseline[0] + x * direction[0] + y * normal[0],
                    baseline[1] + x * direction[1] + y * normal[1],
                    baseline[2] + z,
                )
                for x, y, z in local
            ]
            deltas = [
                tuple(w[i] - e[i] for i in range(3)) for w, e in zip(world, expected)
            ]
            if not all(_vecnear(delta, deltas[0]) for delta in deltas):
                raise ValueError(
                    "wall mesh changed shape or rotated; only rigid translation is recognized"
                )
            material = _material_name(obj)
            wall_parts.setdefault(key, []).append(
                {
                    "obj": obj,
                    "a": a,
                    "b": b,
                    "span": span,
                    "part": part,
                    "delta": deltas[0],
                    "thickness": thick,
                    "height": height,
                    "level": obj.get("dd_level"),
                    "material": material,
                    "guid": obj.get("dd_guid"),
                }
            )
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            _diag(out, "invalid_wall_part", obj, str(exc))
    wall_delta = {}
    for key, parts in wall_parts.items():
        first = parts[0]
        if any(
            not _vecnear(p["delta"], first["delta"])
            or p["a"] != first["a"]
            or p["b"] != first["b"]
            or not _near(p["thickness"], first["thickness"])
            or p["level"] != first["level"]
            or p["material"] != first["material"]
            for p in parts[1:]
        ):
            _diag(
                out,
                "inconsistent_wall_parts",
                first["obj"],
                "wall segments disagree in translation, baseline, thickness, level or material",
            )
            continue
        numbers = [p["part"] for p in parts]
        if len(set(numbers)) != len(numbers) or sorted(numbers) != list(
            range(len(numbers))
        ):
            _diag(
                out, "inconsistent_wall_parts", first["obj"], f"part sequence {numbers}"
            )
            continue
        delta = first["delta"]
        if abs(delta[2]) > TOL:
            _diag(out, "wall_vertical_move", first["obj"], f"delta Z={delta[2]}")
        wall_delta[key] = delta
        out["walls"][key] = {
            "a": [first["a"][i] + delta[i] for i in range(2)],
            "b": [first["b"][i] + delta[i] for i in range(2)],
            "thickness": first["thickness"],
            "height": first["height"],
            "level": first["level"],
            "material": first["material"],
            "guid": first["guid"],
            "parts": len(parts),
            "objects": [p["obj"].name for p in sorted(parts, key=lambda p: p["part"])],
        }
    for (kind, key, part), obj in indexed.items():
        if kind != "door" or obj.type != "MESH":
            continue
        try:
            wall_key = str(_meta(obj, "wall"))
            host = out["walls"].get(wall_key)
            if host is None:
                raise ValueError(f"host wall {wall_key} missing or inconsistent")
            angle = float(_meta(obj, "base_angle"))
            if any(
                not _near(obj.rotation_euler[i], angle if i == 2 else 0)
                for i in range(3)
            ):
                raise ValueError("door rotated")
            if len(obj.data.vertices) != 8 or len(obj.data.polygons) != 6:
                raise ValueError("door box topology changed")
            world = _world_vertices(obj)
            u, v = (
                (math.cos(angle), math.sin(angle)),
                (-math.sin(angle), math.cos(angle)),
            )
            center0 = _meta(obj, "base_center")
            projected = [
                (
                    sum((p[i] - center0[i]) * u[i] for i in range(2)),
                    sum((p[i] - center0[i]) * v[i] for i in range(2)),
                    p.z,
                )
                for p in world
            ]

            def two(values):
                values = sorted(values)
                lo, hi = values[0], values[-1]
                if hi - lo <= TOL or any(
                    not (_near(x, lo) or _near(x, hi)) for x in values
                ):
                    raise ValueError("door has nonrectangular or degenerate mesh")
                return lo, hi

            x0, x1 = two([p[0] for p in projected])
            y0, y1 = two([p[1] for p in projected])
            z0, z1 = two([p[2] for p in projected])
            width, depth, height = x1 - x0, y1 - y0, z1 - z0
            if not _near(depth, float(_meta(obj, "depth"))) or not _near(
                height, float(_meta(obj, "height"))
            ):
                raise ValueError("door depth or height changed")
            center = [
                center0[i] + u[i] * (x0 + x1) / 2 + v[i] * (y0 + y1) / 2
                for i in range(2)
            ]
            base_d = [center[i] - center0[i] for i in range(2)]
            delta = wall_delta[wall_key]
            if any(abs(delta[i]) > TOL for i in range(2)) and not _vecnear(
                base_d, delta[:2]
            ):
                _diag(
                    out,
                    "ambiguous_door_follow",
                    obj,
                    f"wall moved {list(delta[:2])}, door center moved {base_d}; intent cannot be inferred",
                )
            a, b = host["a"], host["b"]
            length = math.dist(a, b)
            direction = [(b[i] - a[i]) / length for i in range(2)]
            offset = (
                sum((center[i] - a[i]) * direction[i] for i in range(2)) - width / 2
            )
            offaxis = abs(
                (center[0] - a[0]) * direction[1] - (center[1] - a[1]) * direction[0]
            )
            if offaxis > TOL:
                _diag(
                    out,
                    "door_off_wall",
                    obj,
                    f"center is {offaxis:.3f} mm off host axis",
                )
            out["openings"][key] = {
                "material": _material_name(obj),
                "wall": wall_key,
                "offset": offset,
                "width": width,
                "height": height,
                "level": obj.get("dd_level"),
                "guid": obj.get("dd_guid"),
                "object": obj.name,
            }
        except (ValueError, TypeError, KeyError, IndexError, ZeroDivisionError) as exc:
            _diag(out, "invalid_door", obj, str(exc))
    for (kind, key, part), obj in indexed.items():
        if kind not in ("column", "space") or obj.type != "MESH":
            continue
        try:
            original = _meta(obj, "polygon")
            n = len(original)
            expected_count = n * 2 if kind == "column" else n
            if len(obj.data.vertices) != expected_count:
                raise ValueError("polygon vertex count changed")
            if any(not _near(obj.rotation_euler[i], 0) for i in range(3)):
                raise ValueError("polygon object rotated")
            if any(not _near(obj.scale[i], 1) for i in range(3)):
                raise ValueError("polygon object scaled")
            world = _world_vertices(obj)
            poly = [[p.x, p.y] for p in world[:n]]
            zbase = out["levels"].get(obj.get("dd_level"), {}).get("elevation")
            if zbase is None or any(not _near(p.z, zbase) for p in world[:n]):
                raise ValueError("polygon base elevation differs from level")
            if kind == "column":
                height = float(_meta(obj, "height"))
                if any(
                    not _vecnear(
                        [world[i + n].x, world[i + n].y, world[i + n].z],
                        [world[i].x, world[i].y, world[i].z + height],
                    )
                    for i in range(n)
                ):
                    raise ValueError("column no longer a vertical prism")
                out["columns"][key] = {
                    "polygon": poly,
                    "height": height,
                    "level": obj.get("dd_level"),
                    "material": _material_name(obj),
                    "guid": obj.get("dd_guid"),
                    "object": obj.name,
                }
            else:
                out["spaces"][key] = {
                    "floor": _material_name(obj),
                    "polygon": poly,
                    "level": obj.get("dd_level"),
                    "name": _meta(obj, "name"),
                    "guid": obj.get("dd_guid"),
                    "object": obj.name,
                }
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            _diag(out, "invalid_" + kind, obj, str(exc))
    # Stale wall gaps after a door width edit are explicit, while the edited
    # door geometry remains available to the synchronization caller.
    for key, wall in out["walls"].items():
        parts = sorted(wall_parts.get(key, []), key=lambda p: p["span"][0])
        gaps = [
            (parts[i]["span"][1], parts[i + 1]["span"][0])
            for i in range(len(parts) - 1)
        ]
        doors = [
            (v["offset"], v["offset"] + v["width"], k)
            for k, v in out["openings"].items()
            if v["wall"] == key
        ]
        if len(gaps) != len(doors) or any(
            not any(_near(g[0], d[0]) and _near(g[1], d[1]) for g in gaps)
            for d in doors
        ):
            if gaps or doors:
                _diag(
                    out,
                    "wall_door_gap_mismatch",
                    detail=f"wall={key} gaps={gaps} doors={doors}; rebuild wall parts on merge",
                )
    return out


def _write_json(path, value):
    text = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with Path(path).open("x", encoding="utf8") as stream:
            stream.write(text + "\n")
    else:
        print(text)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Design Dispatch Blender local exchange"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("export", "read", "merge"):
        p = sub.add_parser(command)
        if command in ("export", "merge"):
            p.add_argument("--json", required=True)
        if command in ("read", "merge"):
            p.add_argument("--blend", required=True)
        if command in ("export", "merge"):
            p.add_argument("--output-blend", required=True)
        p.add_argument("--output-json")
    args = parser.parse_args(argv)
    if args.output_json and Path(args.output_json).exists():
        raise FileExistsError(args.output_json)
    if args.command == "export":
        bpy.ops.wm.read_factory_settings(use_empty=True)
    if args.command in ("read", "merge"):
        bpy.ops.wm.open_mainfile(
            filepath=str(Path(args.blend).resolve()), load_ui=False
        )
    if args.command == "read":
        result = _read_scene()
        _write_json(args.output_json, result)
        return 0 if not result["diagnostics"] else 2
    doc = json.loads(Path(args.json).read_text(encoding="utf-8-sig"))
    if args.command == "merge":
        existing = _read_scene()
        recoverable = {"wall_door_gap_mismatch"}
        if any(d["code"] not in recoverable for d in existing["diagnostics"]):
            _write_json(args.output_json, existing)
            return 2
        if existing["project_id"] != str(
            doc.get("project_id", doc.get("project", "project"))
        ):
            _write_json(
                args.output_json,
                {
                    "diagnostics": [
                        {
                            "code": "project_mismatch",
                            "detail": "merge input project differs from blend",
                        }
                    ]
                },
            )
            return 2
        if existing["diagnostics"]:
            proposed = _source(doc)
            mismatches = []
            for key, observed in existing["openings"].items():
                target = proposed["openings"].get(key)
                if target is None or any(
                    not _near(observed[field], target[field])
                    for field in ("offset", "width", "height")
                ):
                    mismatches.append(key)
            if mismatches:
                _diag(
                    existing,
                    "unreconciled_door_edit",
                    detail=f"updated JSON must contain measured opening edits: {mismatches}",
                )
                _write_json(args.output_json, existing)
                return 2
        for obj in list(bpy.context.scene.objects):
            if obj.get("dd_kind") is not None:
                changes = doc.get("_rebuild")
                section = {
                    "wall": "walls",
                    "door": "openings",
                    "column": "columns",
                    "space": "spaces",
                }[obj["dd_kind"]]
                if changes is None or obj["dd_id"] in changes[section]:
                    bpy.data.objects.remove(obj, do_unlink=True)
        for collection in list(bpy.data.collections):
            if (
                collection.name == "Design Dispatch Components"
                and not collection.objects
            ):
                bpy.data.collections.remove(collection)
    built = _build(doc)
    result = _read_scene()
    if result["diagnostics"]:
        _write_json(args.output_json, result)
        return 2
    target = Path(args.output_blend).resolve()
    if args.command == "merge" and target == Path(args.blend).resolve():
        raise ValueError("merge output must be a new .blend path")
    if target.exists():
        raise FileExistsError(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(target), compress=False)
    result["file"] = str(target)
    result["source_counts"] = {
        k: len(built[k]) for k in ("walls", "openings", "columns", "spaces")
    }
    _write_json(args.output_json, result)
    return 0


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    try:
        code = main(args)
    except Exception as exc:
        report_path = (
            args[args.index("--output-json") + 1]
            if "--output-json" in args and args.index("--output-json") + 1 < len(args)
            else None
        )
        if report_path and Path(report_path).exists():
            report_path = None
        _write_json(
            report_path,
            {"diagnostics": [{"code": "command_error", "detail": str(exc)}]},
        )
        code = 1
    raise SystemExit(code)
