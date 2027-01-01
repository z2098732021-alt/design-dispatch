"""Small IFC4 exchange for the Design Dispatch studio JSON schema.

Coordinates and all linear dimensions are millimetres. No source-project data is
embedded in property strings: verification reads IFC entities and geometry.
"""

from __future__ import annotations

import math
import uuid
from pathlib import Path

import ifcopenshell
import ifcopenshell.guid


def _guid(project, kind, key):
    return ifcopenshell.guid.compress(
        uuid.uuid5(
            uuid.NAMESPACE_URL, f"design-dispatch-ifc4/{project}/{kind}/{key}"
        ).hex
    )


def _point(f, xyz):
    return f.createIfcCartesianPoint(tuple(float(v) for v in xyz))


def _dir(f, xyz):
    return f.createIfcDirection(tuple(float(v) for v in xyz))


def _axis(f, xyz=(0, 0, 0), x=(1, 0, 0)):
    return f.createIfcAxis2Placement3D(_point(f, xyz), _dir(f, (0, 0, 1)), _dir(f, x))


def _place(f, parent=None, xyz=(0, 0, 0), x=(1, 0, 0)):
    return f.createIfcLocalPlacement(parent, _axis(f, xyz, x))


def _rect_solid(f, context, length, width, height):
    prof = f.createIfcRectangleProfileDef(
        "AREA",
        None,
        f.createIfcAxis2Placement2D(_point(f, (0, 0)), None),
        float(length),
        float(width),
    )
    solid = f.createIfcExtrudedAreaSolid(
        prof, _axis(f), _dir(f, (0, 0, 1)), float(height)
    )
    shape = f.createIfcShapeRepresentation(context, "Body", "SweptSolid", [solid])
    return f.createIfcProductDefinitionShape(None, None, [shape])


def _poly_solid(f, context, polygon, height, holes=()):
    pts = [tuple(map(float, p)) for p in polygon]
    if len(pts) < 3 or any(len(p) != 2 for p in pts):
        raise ValueError("column polygon must contain at least three 2D points")
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    curve = f.createIfcPolyline([_point(f, p) for p in pts])
    if holes:
        voids = []
        for ring in holes:
            vertices = list(ring)
            if vertices[-1] != vertices[0]:
                vertices.append(vertices[0])
            voids.append(f.createIfcPolyline([_point(f, p) for p in vertices]))
        prof = f.createIfcArbitraryProfileDefWithVoids("AREA", None, curve, voids)
    else:
        prof = f.createIfcArbitraryClosedProfileDef("AREA", None, curve)
    solid = f.createIfcExtrudedAreaSolid(
        prof, _axis(f), _dir(f, (0, 0, 1)), float(height)
    )
    shape = f.createIfcShapeRepresentation(context, "Body", "SweptSolid", [solid])
    return f.createIfcProductDefinitionShape(None, None, [shape])


def _levels(doc):
    raw = doc.get("levels") or [
        {"id": "L1", "name": "首层", "elevation": 0, "height": doc.get("height", 3000)}
    ]
    levels = {}
    for i, item in enumerate(raw):
        key = str(item["id"])
        if key in levels:
            raise ValueError(f"levels[{i}].id: duplicate {key}")
        levels[key] = {
            "id": key,
            "name": str(item.get("name", key)),
            "elevation": float(item["elevation"]),
            "height": float(item["height"]),
        }
        if levels[key]["height"] <= 0:
            raise ValueError(f"levels[{i}].height: must be positive")
    if not levels:
        raise ValueError("levels: empty")
    return levels


def _normalized(doc):
    if doc.get("units") != "mm":
        raise ValueError("units: only mm is supported")
    levels = _levels(doc)
    first = next(iter(levels))
    out = {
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
            key = str(raw["id"])
            if key in out[kind]:
                raise ValueError(f"{kind}[{i}].id: duplicate {key}")
            item = dict(raw)
            if kind != "openings":
                item["level"] = str(item.get("level", first))
                if item["level"] not in levels:
                    raise ValueError(f"{kind}[{i}].level: unknown {item['level']}")
            out[kind][key] = item
    for key, opening in out["openings"].items():
        if str(opening["wall"]) not in out["walls"]:
            raise ValueError(f"openings[{key}].wall: unknown wall")
    return out


def _unmapped(doc):
    known = {
        "project",
        "project_id",
        "units",
        "height",
        "levels",
        "walls",
        "openings",
        "columns",
        "spaces",
    }
    fields = {
        "levels": {"id", "name", "elevation", "height"},
        "walls": {"id", "a", "b", "thickness", "level", "material"},
        "openings": {"id", "wall", "offset", "width", "height"},
        "columns": {"id", "polygon", "level", "material"},
        "spaces": {"id", "name", "polygon", "holes", "level", "floor", "use", "seats"},
    }
    result = [f"/{k}" for k in doc if k not in known]
    for kind, allowed in fields.items():
        for i, item in enumerate(doc.get(kind, [])):
            result.extend(f"/{kind}/{i}/{k}" for k in item if k not in allowed)
    result.extend(
        f"/spaces/{i}/{k}"
        for i, s in enumerate(doc.get("spaces", []))
        for k in ("floor", "use", "seats")
        if k in s
    )
    return sorted(result)


def export_ifc(doc, path):
    """Write IFC4; return {'path': str, 'unmapped': JSON-pointer paths}."""
    n = _normalized(doc)
    f = ifcopenshell.file(schema="IFC4")
    owner = f.createIfcPersonAndOrganization(
        f.createIfcPerson(None, "Design Dispatch"),
        f.createIfcOrganization(None, "Design Dispatch"),
        None,
    )
    app = f.createIfcApplication(
        owner.TheOrganization, "0.4.2", "Design Dispatch IFC exchange", "DD-IFC"
    )
    history = f.createIfcOwnerHistory(owner, app, None, "ADDED", None, None, None, 0)
    length = f.createIfcSIUnit(None, "LENGTHUNIT", "MILLI", "METRE")
    area = f.createIfcSIUnit(None, "AREAUNIT", None, "SQUARE_METRE")
    volume = f.createIfcSIUnit(None, "VOLUMEUNIT", None, "CUBIC_METRE")
    units = f.createIfcUnitAssignment([length, area, volume])
    context = f.createIfcGeometricRepresentationContext(
        None, "Model", 3, 1.0e-5, _axis(f), None
    )
    project = f.createIfcProject(
        _guid(n["project_id"], "project", n["project_id"]),
        history,
        n["project"],
        "DesignDispatch:"+doc["_sync_base"] if doc.get("_sync_base") else None,
        None,
        None,
        None,
        [context],
        units,
    )
    site = f.createIfcSite(
        _guid(n["project_id"], "site", "site"),
        history,
        "Site",
        None,
        None,
        _place(f),
        None,
        None,
        "ELEMENT",
        None,
        None,
        None,
        None,
        None,
    )
    building = f.createIfcBuilding(
        _guid(n["project_id"], "building", "building"),
        history,
        "Building",
        None,
        None,
        _place(f, site.ObjectPlacement),
        None,
        None,
        "ELEMENT",
        None,
        None,
        None,
    )
    f.createIfcRelAggregates(
        _guid(n["project_id"], "aggregate", "site"),
        history,
        None,
        None,
        project,
        [site],
    )
    f.createIfcRelAggregates(
        _guid(n["project_id"], "aggregate", "building"),
        history,
        None,
        None,
        site,
        [building],
    )
    storeys = {}
    contained = {}
    for key, lvl in n["levels"].items():
        st = f.createIfcBuildingStorey(
            _guid(n["project_id"], "level", key),
            history,
            key,
            lvl["name"],
            None,
            _place(f, building.ObjectPlacement, (0, 0, lvl["elevation"])),
            None,
            None,
            "ELEMENT",
            lvl["elevation"],
        )
        storeys[key] = st
        contained[key] = []
        quantity = f.createIfcQuantityLength(
            "StoreyHeight", None, None, lvl["height"], None
        )
        quantities = f.createIfcElementQuantity(
            _guid(n["project_id"], "quantity", key),
            history,
            "BaseQuantities",
            None,
            None,
            [quantity],
        )
        f.createIfcRelDefinesByProperties(
            _guid(n["project_id"], "defines-height", key),
            history,
            None,
            None,
            [st],
            quantities,
        )
    f.createIfcRelAggregates(
        _guid(n["project_id"], "aggregate", "storeys"),
        history,
        None,
        None,
        building,
        list(storeys.values()),
    )
    materials = {}

    def attach_material(product, name, key):
        if not name:
            return
        name = str(name)
        if name not in materials:
            materials[name] = f.createIfcMaterial(name)
        f.createIfcRelAssociatesMaterial(
            _guid(n["project_id"], "material", key),
            history,
            None,
            None,
            [product],
            materials[name],
        )

    walls = {}
    lengths = {}
    for key, w in n["walls"].items():
        a, b = [tuple(map(float, w[p])) for p in ("a", "b")]
        dx, dy = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(dx, dy)
        thick = float(w["thickness"])
        if ln <= 0 or thick <= 0:
            raise ValueError(f"walls[{key}]: length and thickness must be positive")
        level = w["level"]
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, 0)
        wall = f.createIfcWall(
            _guid(n["project_id"], "wall", key),
            history,
            key,
            None,
            None,
            _place(f, storeys[level].ObjectPlacement, mid, (dx / ln, dy / ln, 0)),
            _rect_solid(f, context, ln, thick, n["levels"][level]["height"]),
            None,
            "STANDARD",
        )
        walls[key], lengths[key] = wall, ln
        contained[level].append(wall)
        attach_material(wall, w.get("material"), f"wall:{key}")
    for key, op in n["openings"].items():
        if op.get("type", "door") != "door" or op.get("sill", 0):
            raise ValueError(f"openings[{key}]: only floor-level doors are supported")
        wallkey = str(op["wall"])
        wall = walls[wallkey]
        width, height, offset = (
            float(op["width"]),
            float(op["height"]),
            float(op["offset"]),
        )
        thick = float(n["walls"][wallkey]["thickness"])
        if (
            width <= 0
            or height <= 0
            or offset < 0
            or offset + width > lengths[wallkey]
            or height > n["levels"][n["walls"][wallkey]["level"]]["height"]
        ):
            raise ValueError(f"openings[{key}]: outside host wall")
        x = -lengths[wallkey] / 2 + offset + width / 2
        placement = _place(f, wall.ObjectPlacement, (x, 0, 0))
        opening = f.createIfcOpeningElement(
            _guid(n["project_id"], "opening", key),
            history,
            key,
            None,
            None,
            placement,
            _rect_solid(f, context, width, thick + 2, height),
            None,
            "OPENING",
        )
        f.createIfcRelVoidsElement(
            _guid(n["project_id"], "void", key), history, None, None, wall, opening
        )
        door = f.createIfcDoor(
            _guid(n["project_id"], "door", key),
            history,
            key,
            None,
            None,
            _place(f, wall.ObjectPlacement, (x, 0, 0)),
            _rect_solid(f, context, width, min(40, thick), height),
            None,
            height,
            width,
            "DOOR",
            "NOTDEFINED",
            None,
        )
        f.createIfcRelFillsElement(
            _guid(n["project_id"], "fill", key), history, None, None, opening, door
        )
        contained[n["walls"][wallkey]["level"]].append(door)
    for key, c in n["columns"].items():
        level = c["level"]
        col = f.createIfcColumn(
            _guid(n["project_id"], "column", key),
            history,
            key,
            None,
            None,
            _place(f, storeys[level].ObjectPlacement),
            _poly_solid(f, context, c["polygon"], n["levels"][level]["height"]),
            None,
            "COLUMN",
        )
        contained[level].append(col)
        attach_material(col, c.get("material"), f"column:{key}")
    for key, s in n["spaces"].items():
        level = s["level"]
        sp = f.createIfcSpace(
            _guid(n["project_id"], "space", key),
            history,
            key,
            s.get("name"),
            None,
            _place(f, storeys[level].ObjectPlacement),
            _poly_solid(
                f,
                context,
                s["polygon"],
                n["levels"][level]["height"],
                s.get("holes", ()),
            ),
            None,
            "ELEMENT",
            None,
            None,
        )
        f.createIfcRelAggregates(
            _guid(n["project_id"], "aggregate-space", key),
            history,
            None,
            None,
            storeys[level],
            [sp],
        )
    for key, products in contained.items():
        if products:
            f.createIfcRelContainedInSpatialStructure(
                _guid(n["project_id"], "contain", key),
                history,
                None,
                None,
                products,
                storeys[key],
            )
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(target)
    f.write(str(target))
    return {"path": str(target), "unmapped": _unmapped(doc)}


def _xyz(placement):
    loc = tuple(float(v) for v in placement.RelativePlacement.Location.Coordinates)
    x = placement.RelativePlacement.RefDirection
    xv = tuple(float(v) for v in x.DirectionRatios) if x else (1.0, 0.0, 0.0)
    axis = placement.RelativePlacement.Axis
    if (
        (axis and tuple(axis.DirectionRatios) != (0.0, 0.0, 1.0))
        or len(xv) != 3
        or abs(xv[2]) > 1e-6
        or math.hypot(*xv) == 0
    ):
        raise ValueError(f"#{placement.id()}: unsupported placement axes")
    xv = tuple(x / math.hypot(*xv) for x in xv)
    parent = placement.PlacementRelTo
    if parent:
        pl, px = _xyz(parent)
        # IFC exchange here uses rotations about vertical only.
        return (
            pl[0] + loc[0] * px[0] - loc[1] * px[1],
            pl[1] + loc[0] * px[1] + loc[1] * px[0],
            pl[2] + loc[2],
        ), (px[0] * xv[0] - px[1] * xv[1], px[1] * xv[0] + px[0] * xv[1], 0.0)
    return loc, xv


def _solid(product):
    reps = product.Representation.Representations if product.Representation else []
    solids = [
        item for rep in reps for item in rep.Items if item.is_a("IfcExtrudedAreaSolid")
    ]
    if len(solids) != 1:
        raise ValueError(
            f"#{product.id()} {product.is_a()}: expected one extruded solid, found {len(solids)}"
        )
    solid = solids[0]
    pos = solid.Position
    if (
        pos
        and (
            tuple(pos.Location.Coordinates) != (0.0, 0.0, 0.0)
            or (pos.Axis and tuple(pos.Axis.DirectionRatios) != (0.0, 0.0, 1.0))
            or (
                pos.RefDirection
                and tuple(pos.RefDirection.DirectionRatios) != (1.0, 0.0, 0.0)
            )
        )
    ) or tuple(solid.ExtrudedDirection.DirectionRatios) != (0.0, 0.0, 1.0):
        raise ValueError(f"#{product.id()}: unsupported local body transformation")
    profile_pos = getattr(solid.SweptArea, "Position", None)
    if profile_pos and (
        tuple(profile_pos.Location.Coordinates) != (0.0, 0.0)
        or (
            profile_pos.RefDirection
            and tuple(profile_pos.RefDirection.DirectionRatios) != (1.0, 0.0)
        )
    ):
        raise ValueError(f"#{product.id()}: unsupported local profile transformation")
    return solid


def _polygon(solid):
    profile = solid.SweptArea
    if not profile.is_a("IfcArbitraryClosedProfileDef") or not profile.OuterCurve.is_a(
        "IfcPolyline"
    ):
        raise ValueError(f"#{solid.id()}: unsupported polygon profile")
    return [[float(v) for v in p.Coordinates] for p in profile.OuterCurve.Points][:-1]


def _material(product):
    rels = product.HasAssociations or []
    names = [
        r.RelatingMaterial.Name
        for r in rels
        if r.is_a("IfcRelAssociatesMaterial") and r.RelatingMaterial.is_a("IfcMaterial")
    ]
    if len(names) > 1:
        raise ValueError(f"#{product.id()}: multiple materials")
    return names[0] if names else None


def read_ifc(path):
    """Reopen and decode native IFC4 entities; unsupported products are located in diagnostics."""
    f = ifcopenshell.open(str(path))
    if f.schema != "IFC4":
        raise ValueError(f"schema: expected IFC4, got {f.schema}")
    projects = f.by_type("IfcProject")
    if len(projects) != 1:
        raise ValueError(f"projects: expected one, found {len(projects)}")
    unit = [
        u
        for u in projects[0].UnitsInContext.Units
        if u.is_a("IfcSIUnit") and u.UnitType == "LENGTHUNIT"
    ]
    if len(unit) != 1 or unit[0].Name != "METRE" or unit[0].Prefix != "MILLI":
        raise ValueError("units: expected millimetres")
    result = {
        "schema": f.schema,
        "units": "mm",
        "project": projects[0].Name,
        "project_guid": projects[0].GlobalId,
        "sync_base": (projects[0].Description or "").removeprefix("DesignDispatch:") if (projects[0].Description or "").startswith("DesignDispatch:") else None,
        "levels": {},
        "walls": {},
        "openings": {},
        "columns": {},
        "spaces": {},
        "diagnostics": [],
    }
    storeys = f.by_type("IfcBuildingStorey")
    for st in storeys:
        if st.Name in result["levels"]:
            raise ValueError(f"#{st.id()} IfcBuildingStorey: duplicate id {st.Name}")
        heights = [
            q.LengthValue
            for rel in st.IsDefinedBy
            if rel.is_a("IfcRelDefinesByProperties")
            and rel.RelatingPropertyDefinition.is_a("IfcElementQuantity")
            for q in rel.RelatingPropertyDefinition.Quantities
            if q.is_a("IfcQuantityLength") and q.Name == "StoreyHeight"
        ]
        if len(heights) != 1:
            raise ValueError(f"#{st.id()}: expected one native StoreyHeight quantity")
        pos, _ = _xyz(st.ObjectPlacement)
        result["levels"][st.Name] = {
            "name": st.Description,
            "elevation": float(st.Elevation),
            "placement_elevation": pos[2],
            "height": float(heights[0]),
            "guid": st.GlobalId,
            "step": st.id(),
        }

    def level_of(product):
        rel = getattr(product, "ContainedInStructure", None) or []
        if rel:
            return rel[0].RelatingStructure.Name
        if product.is_a("IfcSpace"):
            rel = product.Decomposes or []
            if rel:
                return rel[0].RelatingObject.Name
        raise ValueError(f"#{product.id()} {product.is_a()}: no storey")

    for wall in f.by_type("IfcWall"):
        if wall.Name in result["walls"]:
            raise ValueError(f"#{wall.id()} IfcWall: duplicate id {wall.Name}")
        solid = _solid(wall)
        profile = solid.SweptArea
        if not profile.is_a("IfcRectangleProfileDef"):
            raise ValueError(f"#{wall.id()}: unsupported wall profile")
        pos, x = _xyz(wall.ObjectPlacement)
        ln = float(profile.XDim)
        result["walls"][wall.Name] = {
            "z": pos[2],
            "a": [pos[0] - x[0] * ln / 2, pos[1] - x[1] * ln / 2],
            "b": [pos[0] + x[0] * ln / 2, pos[1] + x[1] * ln / 2],
            "thickness": float(profile.YDim),
            "height": float(solid.Depth),
            "level": level_of(wall),
            "material": _material(wall),
            "guid": wall.GlobalId,
            "step": wall.id(),
        }
    for opening in f.by_type("IfcOpeningElement"):
        if opening.Name in result["openings"]:
            raise ValueError(
                f"#{opening.id()} IfcOpeningElement: duplicate id {opening.Name}"
            )
        voids = opening.VoidsElements or []
        fills = opening.HasFillings or []
        if (
            len(voids) != 1
            or len(fills) != 1
            or not fills[0].RelatedBuildingElement.is_a("IfcDoor")
        ):
            raise ValueError(
                f"#{opening.id()}: opening requires one host wall and one door"
            )
        wall = voids[0].RelatingBuildingElement
        door = fills[0].RelatedBuildingElement
        if not wall.is_a("IfcWall") or wall.Name not in result["walls"]:
            raise ValueError(f"#{opening.id()}: host is not a recognized wall")
        solid = _solid(opening)
        if not solid.SweptArea.is_a("IfcRectangleProfileDef"):
            raise ValueError(f"#{opening.id()}: unsupported opening profile")
        dsolid = _solid(door)
        wsolid = _solid(wall)
        _, wx = _xyz(wall.ObjectPlacement)
        wpos, _ = _xyz(wall.ObjectPlacement)
        opos, ox = _xyz(opening.ObjectPlacement)
        if (
            abs((opos[0] - wpos[0]) * wx[1] - (opos[1] - wpos[1]) * wx[0]) > 1e-5
            or abs(opos[2] - wpos[2]) > 1e-5
            or math.dist(wx, ox) > 1e-5
            or math.dist(_xyz(door.ObjectPlacement)[1], wx) > 1e-5
            or solid.SweptArea.YDim < wsolid.SweptArea.YDim
            or level_of(door) != level_of(wall)
        ):
            raise ValueError(
                f"#{opening.id()}: opening offset, direction, depth or level"
            )
        center = (opos[0] - wpos[0]) * wx[0] + (opos[1] - wpos[1]) * wx[1]
        width = float(solid.SweptArea.XDim)
        result["openings"][opening.Name] = {
            "wall": wall.Name,
            "offset": float(wsolid.SweptArea.XDim) / 2 + center - width / 2,
            "width": width,
            "height": float(solid.Depth),
            "guid": opening.GlobalId,
            "door_guid": door.GlobalId,
            "door_width": float(door.OverallWidth),
            "door_height": float(door.OverallHeight),
            "door_solid_width": float(dsolid.SweptArea.XDim),
            "door_solid_height": float(dsolid.Depth),
            "step": opening.id(),
            "door_step": door.id(),
            "door_position": _xyz(door.ObjectPlacement)[0],
            "opening_position": opos,
        }
    for kind, cls in (("columns", "IfcColumn"), ("spaces", "IfcSpace")):
        for obj in f.by_type(cls):
            if obj.Name in result[kind]:
                raise ValueError(f"#{obj.id()} {cls}: duplicate id {obj.Name}")
            solid = _solid(obj)
            pos, x = _xyz(obj.ObjectPlacement)
            poly = _polygon(solid)
            poly = [
                [pos[0] + p[0] * x[0] - p[1] * x[1], pos[1] + p[0] * x[1] + p[1] * x[0]]
                for p in poly
            ]
            holes = []
            for void in getattr(solid.SweptArea, "InnerCurves", []):
                ring = [p.Coordinates for p in void.Points][:-1]
                holes.append(
                    [
                        [
                            pos[0] + p[0] * x[0] - p[1] * x[1],
                            pos[1] + p[0] * x[1] + p[1] * x[0],
                        ]
                        for p in ring
                    ]
                )
            result[kind][obj.Name] = {
                "holes": holes,
                "z": pos[2],
                "polygon": poly,
                "height": float(solid.Depth),
                "level": level_of(obj),
                "material": _material(obj) if kind == "columns" else None,
                "guid": obj.GlobalId,
                "step": obj.id(),
                "name": obj.Description,
            }
    recognized = {"IfcWall", "IfcOpeningElement", "IfcDoor", "IfcColumn", "IfcSpace"}
    used_doors = {
        rel.RelatedBuildingElement.id()
        for op in f.by_type("IfcOpeningElement")
        for rel in (op.HasFillings or [])
    }
    for door in f.by_type("IfcDoor"):
        if door.id() not in used_doors:
            result["diagnostics"].append(
                f"#{door.id()} IfcDoor: not filling a recognized opening"
            )
    for obj in f.by_type("IfcProduct"):
        if obj.is_a() in ("IfcSite", "IfcBuilding", "IfcBuildingStorey"):
            continue
        if obj.is_a() not in recognized:
            result["diagnostics"].append(
                f"#{obj.id()} {obj.is_a()}: unsupported product"
            )
    return result


def verify_ifc(doc, path):
    """Raise ValueError with localized differences; return decoded IFC on success."""
    n = _normalized(doc)
    got = read_ifc(path)
    errors = list(got["diagnostics"])

    def close(a, b):
        return math.isclose(float(a), float(b), rel_tol=0, abs_tol=1e-5)

    def compare(kind, expected):
        actual = got[kind]
        if set(actual) != set(expected):
            errors.append(
                f"/{kind}: ids expected {sorted(expected)}, got {sorted(actual)}"
            )
        return set(actual) & set(expected)

    project = n["project_id"]
    if (
        got["project_guid"] != _guid(project, "project", project)
        or got["project"] != n["project"]
    ):
        errors.append("/project: name or GlobalId differs")
    for key in compare("levels", n["levels"]):
        a, b = got["levels"][key], n["levels"][key]
        if (
            a["name"] != b["name"]
            or any(
                not close(a[p], b[q])
                for p, q in (
                    ("elevation", "elevation"),
                    ("placement_elevation", "elevation"),
                    ("height", "height"),
                )
            )
            or a["guid"] != _guid(project, "level", key)
        ):
            errors.append(
                f"/levels/{key}: name, elevation, height or GlobalId differs (#{a['step']})"
            )
    for key in compare("walls", n["walls"]):
        a, b = got["walls"][key], n["walls"][key]
        fields = ("a", "b")
        if (
            not close(a["z"], n["levels"][b["level"]]["elevation"])
            or any(not close(a[p][i], b[p][i]) for p in fields for i in (0, 1))
            or not close(a["thickness"], b["thickness"])
            or not close(a["height"], n["levels"][b["level"]]["height"])
            or a["level"] != b["level"]
            or a["material"] != b.get("material")
            or a["guid"] != _guid(project, "wall", key)
        ):
            errors.append(
                f"/walls/{key}: geometry, level, material or GlobalId differs (#{a['step']})"
            )
    for key in compare("openings", n["openings"]):
        a, b = got["openings"][key], n["openings"][key]
        if (
            a["wall"] != str(b["wall"])
            or any(not close(a[p], b[p]) for p in ("offset", "width", "height"))
            or any(
                not close(a[p], b[q])
                for p, q in (
                    ("door_width", "width"),
                    ("door_height", "height"),
                    ("door_solid_width", "width"),
                    ("door_solid_height", "height"),
                )
            )
            or any(
                not close(x, y)
                for x, y in zip(a["door_position"], a["opening_position"])
            )
            or a["guid"] != _guid(project, "opening", key)
            or a["door_guid"] != _guid(project, "door", key)
        ):
            errors.append(
                f"/openings/{key}: host, geometry, door or GlobalId differs (#{a['step']}, door #{a['door_step']})"
            )
    for kind, tag in (("columns", "column"), ("spaces", "space")):
        for key in compare(kind, n[kind]):
            a, b = got[kind][key], n[kind][key]
            poly = b["polygon"]
            if (
                not close(a["z"], n["levels"][b["level"]]["elevation"])
                or len(a["holes"]) != len(b.get("holes", []))
                or any(
                    len(h1) != len(h2)
                    or any(
                        not close(u, v) for p, q in zip(h1, h2) for u, v in zip(p, q)
                    )
                    for h1, h2 in zip(a["holes"], b.get("holes", []))
                )
            ):
                errors.append(f"/{kind}/{key}: placement or holes (#{a['step']})")
            if (
                len(a["polygon"]) != len(poly)
                or any(
                    not close(x, y)
                    for p, q in zip(a["polygon"], poly)
                    for x, y in zip(p, q)
                )
                or not close(a["height"], n["levels"][b["level"]]["height"])
                or a["level"] != b["level"]
                or a["guid"] != _guid(project, tag, key)
                or (kind == "columns" and a["material"] != b.get("material"))
                or (kind == "spaces" and a["name"] != b.get("name"))
            ):
                errors.append(
                    f"/{kind}/{key}: geometry, level, material or GlobalId differs (#{a['step']})"
                )
    if errors:
        raise ValueError("IFC verification failed:\n" + "\n".join(errors))
    return got
