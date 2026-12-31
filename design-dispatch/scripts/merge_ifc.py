"""Preserving IFC4 local merge for the Design Dispatch IFC exchange profile.

Import `ifc_io` via PYTHONPATH. This module never regenerates the whole project:
it opens the source IFC, mutates selected native entities, and writes a new IFC.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

import ifcopenshell
import ifcopenshell.guid
from ifcopenshell.validate import json_logger, validate

import ifc_io

TOL = 1e-5


def _close(a, b):
    return math.isclose(float(a), float(b), rel_tol=0, abs_tol=TOL)


def _points(a, b):
    return len(a) == len(b) and all(
        _close(x, y) for p, q in zip(a, b) for x, y in zip(p, q)
    )


def _on_segment(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length <= TOL:
        return False
    cross = abs((p[0] - a[0]) * dy - (p[1] - a[1]) * dx)
    dot = (p[0] - a[0]) * dx + (p[1] - a[1]) * dy
    return cross <= TOL * length and -TOL <= dot <= length * length + TOL


def _shares_edge(poly, a, b):
    return any(
        _on_segment(p, a, b) and _on_segment(q, a, b) and math.dist(p, q) > TOL
        for p, q in zip(poly, poly[1:] + poly[:1])
    )


def _delta(base, updated):
    return [float(updated["a"][i]) - float(base["a"][i]) for i in (0, 1)]


def _validate_changes(baseline, updated):
    old, new = ifc_io._normalized(baseline), ifc_io._normalized(updated)
    for key in (
        "height",
        "shell",
        "holes",
        "entrances",
        "coordinate_system",
        "area_basis",
    ):
        if baseline.get(key) != updated.get(key):
            raise ValueError(f"/{key}: change is outside this IFC local merge scope")
    if old["project_id"] != new["project_id"] or old["project"] != new["project"]:
        raise ValueError("/project: identity cannot change in a local merge")
    for kind in ("levels", "walls", "openings", "columns", "spaces"):
        if set(old[kind]) != set(new[kind]):
            raise ValueError(f"/{kind}: component IDs cannot change")
    if old["levels"] != new["levels"] or old["columns"] != new["columns"]:
        raise ValueError("/levels or /columns: change is outside this merge scope")
    changed_walls = []
    for key, before in old["walls"].items():
        after = new["walls"][key]
        if {k: v for k, v in before.items() if k not in ("a", "b", "material")} != {
            k: v for k, v in after.items() if k not in ("a", "b", "material")
        }:
            raise ValueError(f"/walls/{key}: only a, b and material may change")
        motion = _delta(before, after)
        if any(
            not _close(float(after["b"][i]) - float(before["b"][i]), motion[i])
            for i in (0, 1)
        ):
            raise ValueError(f"/walls/{key}: only rigid translation is supported")
        if any(abs(v) > TOL for v in motion) or before.get("material") != after.get(
            "material"
        ):
            changed_walls.append(key)
    if len(changed_walls) > 1:
        raise ValueError("/walls: at most one wall may change")
    candidates = set(changed_walls)
    changed_space_ids = [
        key
        for key in old["spaces"]
        if not _points(old["spaces"][key]["polygon"], new["spaces"][key]["polygon"])
    ]
    for key, before in old["openings"].items():
        after = new["openings"][key]
        if {k: v for k, v in before.items() if k not in ("width", "offset")} != {
            k: v for k, v in after.items() if k not in ("width", "offset")
        }:
            raise ValueError(f"/openings/{key}: only width may change")
        if not _close(before["offset"], after["offset"]) and not _close(
            before["offset"] + before["width"] / 2, after["offset"] + after["width"] / 2
        ):
            raise ValueError("Door width change must preserve start or center")
        if not _close(before["width"], after["width"]):
            candidates.add(str(before["wall"]))
    if not candidates:
        for key in changed_space_ids:
            before_poly, after_poly = (
                old["spaces"][key]["polygon"],
                new["spaces"][key]["polygon"],
            )
            changed = [
                i
                for i, (p, q) in enumerate(zip(before_poly, after_poly))
                if not _points([p], [q])
            ]
            matches = [
                wid
                for wid, wall in new["walls"].items()
                if _shares_edge(after_poly, wall["a"], wall["b"])
                and all(
                    _on_segment(after_poly[i], wall["a"], wall["b"]) for i in changed
                )
            ]
            if len(matches) != 1:
                raise ValueError(
                    f"/spaces/{key}: cannot uniquely identify its updated shared wall"
                )
            candidates.add(matches[0])
    if len(candidates) > 1:
        raise ValueError(
            f"/walls: changes point to multiple walls {sorted(candidates)}"
        )
    wall_key = next(iter(candidates), None)
    motion = (
        _delta(old["walls"][wall_key], new["walls"][wall_key])
        if wall_key
        else [0.0, 0.0]
    )
    if wall_key:
        before_wall, after_wall = old["walls"][wall_key], new["walls"][wall_key]
        a, b = before_wall["a"], before_wall["b"]
        direction = [(b[i] - a[i]) / math.dist(a, b) for i in (0, 1)]
        if (
            any(abs(v) > TOL for v in motion)
            and abs(sum(motion[i] * direction[i] for i in (0, 1))) > TOL
        ):
            raise ValueError(
                f"/walls/{wall_key}: motion along the wall axis is ambiguous"
            )
    else:
        a = b = None
    touched_spaces = []
    for key, before in old["spaces"].items():
        after = new["spaces"][key]
        if {k: v for k, v in before.items() if k != "polygon"} != {
            k: v for k, v in after.items() if k != "polygon"
        }:
            raise ValueError(f"/spaces/{key}: only polygon vertices may change")
        before_poly, after_poly = before["polygon"], after["polygon"]
        if len(before_poly) != len(after_poly):
            raise ValueError(f"/spaces/{key}: polygon topology changed")
        changed = [
            i
            for i, (p, q) in enumerate(zip(before_poly, after_poly))
            if not _points([p], [q])
        ]
        if changed:
            if not wall_key or not _shares_edge(
                after_poly, after_wall["a"], after_wall["b"]
            ):
                raise ValueError(
                    f"/spaces/{key}: updated space does not share the selected wall"
                )
            on_new_wall = [
                i
                for i, p in enumerate(after_poly)
                if _on_segment(p, after_wall["a"], after_wall["b"])
            ]
            if len(on_new_wall) < 2 or any(i not in on_new_wall for i in changed):
                raise ValueError(f"/spaces/{key}: only common-edge vertices may move")
            displacements = [
                [float(after_poly[i][j]) - float(before_poly[i][j]) for j in (0, 1)]
                for i in changed
            ]
            if any(not _points([d], [displacements[0]]) for d in displacements[1:]):
                raise ValueError(f"/spaces/{key}: common edge must move rigidly")
            if abs(sum(displacements[0][i] * direction[i] for i in (0, 1))) > TOL:
                raise ValueError(f"/spaces/{key}: common edge moved along wall axis")
            touched_spaces.append(key)
        elif (
            wall_key
            and any(abs(v) > TOL for v in motion)
            and _shares_edge(before_poly, a, b)
            and not _shares_edge(after_poly, after_wall["a"], after_wall["b"])
        ):
            raise ValueError(f"/spaces/{key}: common edge did not follow moved wall")
    return old, new, wall_key, motion, touched_spaces


def _entities(f, cls, key):
    matches = [obj for obj in f.by_type(cls) if obj.Name == key]
    if len(matches) != 1:
        raise ValueError(
            f"{cls} {key}: expected one native entity, found {len(matches)}"
        )
    return matches[0]


def _set_location(placement, xyz):
    point = placement.RelativePlacement.Location
    point.Coordinates = tuple(float(v) for v in xyz)


def _material_for_wall(f, wall, name, project):
    rels = [
        r for r in (wall.HasAssociations or []) if r.is_a("IfcRelAssociatesMaterial")
    ]
    if len(rels) > 1:
        raise ValueError(f"wall #{wall.id()}: multiple material associations")
    current = rels[0].RelatingMaterial.Name if rels else None
    if current == name:
        return
    if rels:
        rel = rels[0]
        if len(rel.RelatedObjects) == 1:
            if name is None:
                f.remove(rel)
                return
            rel.RelatingMaterial = f.createIfcMaterial(str(name))
            return
        rel.RelatedObjects = tuple(x for x in rel.RelatedObjects if x.id() != wall.id())
    if name is not None:
        material = f.createIfcMaterial(str(name))
        rel_guid = ifc_io._guid(project, "material", f"wall:{wall.Name}")
        if any(obj.GlobalId == rel_guid for obj in f.by_type("IfcRoot")):
            rel_guid = ifcopenshell.guid.new()
        f.createIfcRelAssociatesMaterial(
            rel_guid, wall.OwnerHistory, None, None, [wall], material
        )


def _set_polygon(obj, polygon):
    solid = ifc_io._solid(obj)
    profile = solid.SweptArea
    if not profile.is_a("IfcArbitraryClosedProfileDef") and not profile.is_a(
        "IfcArbitraryProfileDefWithVoids"
    ):
        raise ValueError(f"space #{obj.id()}: unsupported profile")
    points = list(profile.OuterCurve.Points)
    if len(points) != len(polygon) + 1:
        raise ValueError(f"space #{obj.id()}: vertex count changed")
    for point, xy in zip(points, list(polygon) + [polygon[0]]):
        point.Coordinates = (float(xy[0]), float(xy[1]))


def validate_schema(path):
    logger = json_logger()
    validate(str(path), logger, express_rules=False)
    if logger.statements:
        raise ValueError("IFC4 schema validation failed: " + str(logger.statements[:3]))
    return {"schema": "IFC4", "issues": 0}


def merge_ifc(source_path, new_path, baseline, updated):
    """Return a short report after an in-place entity merge and native reopen.

    Source and destination paths must differ; destination must not exist.
    `baseline` and `updated` are the project dictionaries accepted by ifc_io.
    """
    source, target = Path(source_path).resolve(), Path(new_path).resolve()
    if not source.is_file() or source.suffix.lower() != ".ifc":
        raise ValueError("source_path must be an existing IFC file")
    if target.suffix.lower() != ".ifc" or target.exists() or target == source:
        raise FileExistsError("new_path must be a new IFC file")
    old, new, wall_key, motion, spaces = _validate_changes(baseline, updated)
    ifc_io.verify_ifc(baseline, source)
    f = ifcopenshell.open(str(source))
    if f.schema != "IFC4":
        raise ValueError(f"source schema {f.schema} is not IFC4")
    wall = _entities(f, "IfcWall", wall_key) if wall_key else None
    if wall is not None:
        loc = wall.ObjectPlacement.RelativePlacement.Location.Coordinates
        if any(abs(v) > TOL for v in motion):
            _set_location(
                wall.ObjectPlacement, (loc[0] + motion[0], loc[1] + motion[1], loc[2])
            )
        _material_for_wall(
            f, wall, new["walls"][wall_key].get("material"), old["project_id"]
        )
    resized = []
    length = (
        math.dist(old["walls"][wall_key]["a"], old["walls"][wall_key]["b"])
        if wall_key
        else None
    )
    for key, before in old["openings"].items():
        if str(before["wall"]) != wall_key or _close(
            before["width"], new["openings"][key]["width"]
        ):
            continue
        width = float(new["openings"][key]["width"])
        center = -length / 2 + float(new["openings"][key]["offset"]) + width / 2
        opening = _entities(f, "IfcOpeningElement", key)
        voids, fills = opening.VoidsElements or [], opening.HasFillings or []
        if (
            len(voids) != 1
            or voids[0].RelatingBuildingElement.id() != wall.id()
            or len(fills) != 1
            or not fills[0].RelatedBuildingElement.is_a("IfcDoor")
        ):
            raise ValueError(
                f"opening #{opening.id()}: host/fill relationship ambiguous"
            )
        door = fills[0].RelatedBuildingElement
        for obj in (opening, door):
            solid = ifc_io._solid(obj)
            if not solid.SweptArea.is_a("IfcRectangleProfileDef"):
                raise ValueError(f"#{obj.id()}: unsupported door/opening profile")
            solid.SweptArea.XDim = width
            _set_location(obj.ObjectPlacement, (center, 0, 0))
        door.OverallWidth = width
        resized.append(key)
    for key in spaces:
        _set_polygon(_entities(f, "IfcSpace", key), new["spaces"][key]["polygon"])
    project = f.by_type("IfcProject")[0]
    description = project.Description or ""
    if "DesignDispatch:" in description:
        marker = re.search(r"DesignDispatch:[0-9a-fA-F]{64}", description)
        if marker is None:
            raise ValueError(
                "IfcProject.Description has a malformed DesignDispatch digest"
            )
        import spatial

        digest = spatial.digest(spatial.normalize(updated))
        project.Description = (
            description[: marker.start()]
            + "DesignDispatch:"
            + digest
            + description[marker.end() :]
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    f.write(str(target))
    ifc_io.verify_ifc(updated, target)
    schema = validate_schema(target)
    return {
        "path": str(target),
        "wall": wall_key,
        "delta": motion,
        "resized_openings": resized,
        "updated_spaces": spaces,
        "schema": schema,
    }
