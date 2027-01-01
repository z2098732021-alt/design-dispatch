"""Editable millimetre DXF exchange for Design Dispatch 0.4.2.

The drawing geometry is authoritative. XDATA carries stable IDs and dimensions
that 2D entities cannot express; wall/column material is also encoded by layer.
"""

from __future__ import annotations

import base64
import math
import re
import uuid
from pathlib import Path

import ezdxf

APPID = "DD_DISPATCH"
KINDS = (
    "levels",
    "walls",
    "openings",
    "columns",
    "spaces",
    "entrances",
    "shell",
    "holes",
)
PREFIX = {
    "levels": "LEVEL",
    "walls": "WALL",
    "openings": "DOOR",
    "columns": "COLUMN",
    "spaces": "SPACE",
    "entrances": "ENTRANCE",
    "shell": "SHELL",
    "holes": "HOLE",
}


def _token(value):
    raw = str(value).encode("utf-8")
    return base64.b32encode(raw).decode("ascii").rstrip("=")


def _untoken(value):
    return base64.b32decode(value + "=" * (-len(value) % 8)).decode("utf-8")


def _layer(kind, level="L1", material=None):
    name = f"DD_{PREFIX[kind]}_{_token(level)}"
    if kind in ("walls", "columns"):
        name += "_MAT_" + _token(material if material is not None else "~NONE~")
    return name


def _layer_info(layer):
    match = re.fullmatch(r"DD_([A-Z]+)_([A-Z2-7]+?)(?:_MAT_([A-Z2-7]+))?", layer)
    if not match:
        return None
    reverse = {v: k for k, v in PREFIX.items()}
    kind = reverse.get(match.group(1))
    if not kind:
        return None
    try:
        level = _untoken(match.group(2))
        material = _untoken(match.group(3)) if match.group(3) else None
    except (ValueError, UnicodeError):
        return None
    if kind in ("walls", "columns"):
        if material is None:
            return None
        material = None if material == "~NONE~" else material
    elif material is not None:
        return None
    return kind, level, material


def _guid(project_id, kind, key):
    return str(
        uuid.uuid5(uuid.NAMESPACE_URL, f"design-dispatch-dxf/{project_id}/{kind}/{key}")
    )


def _xy(value):
    if len(value) < 2:
        raise ValueError("point requires x,y")
    point = [float(value[0]), float(value[1])]
    if not all(math.isfinite(x) for x in point):
        raise ValueError("non-finite coordinate")
    return point


def _ring(points, location):
    result = [_xy(p) for p in points]
    if len(result) > 3 and result[0] == result[-1]:
        result.pop()
    if len(result) < 3:
        raise ValueError(f"{location}: polygon needs at least 3 vertices")
    return result


def _levels(doc):
    raw = doc.get("levels") or [
        {"id": "L1", "name": "首层", "elevation": 0, "height": doc.get("height", 3000)}
    ]
    result = {}
    for i, item in enumerate(raw):
        key = str(item["id"])
        if key in result:
            raise ValueError(f"/levels/{i}/id: duplicate")
        result[key] = {
            "id": key,
            "name": str(item.get("name", key)),
            "elevation": float(item["elevation"]),
            "height": float(item["height"]),
        }
        if (
            not math.isfinite(result[key]["elevation"])
            or not math.isfinite(result[key]["height"])
            or result[key]["height"] <= 0
        ):
            raise ValueError(f"/levels/{i}: invalid elevation or height")
    return result


def _source(doc):
    if doc.get("units") != "mm":
        raise ValueError("/units: only mm is supported")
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
        "entrances": {},
        "shell": None,
        "holes": [],
    }
    for kind in ("walls", "openings", "columns", "spaces", "entrances"):
        for i, original in enumerate(doc.get(kind, [])):
            item = dict(original)
            key = str(item["id"])
            if key in result[kind]:
                raise ValueError(f"/{kind}/{i}/id: duplicate {key}")
            if kind != "openings":
                item["level"] = str(item.get("level", first))
                if item["level"] not in levels:
                    raise ValueError(f"/{kind}/{i}/level: unknown {item['level']}")
            if kind in ("columns", "spaces"):
                item["polygon"] = _ring(item["polygon"], f"/{kind}/{i}/polygon")
            if kind in ("walls", "entrances"):
                item["a"], item["b"] = _xy(item["a"]), _xy(item["b"])
            result[kind][key] = item
    for key, op in result["openings"].items():
        wall = result["walls"].get(str(op["wall"]))
        if not wall:
            raise ValueError(f"/openings/{key}/wall: unknown host")
        length = math.dist(wall["a"], wall["b"])
        if (
            length <= 0
            or float(op["width"]) <= 0
            or float(op["offset"]) < 0
            or float(op["offset"]) + float(op["width"]) > length
        ):
            raise ValueError(f"/openings/{key}: invalid width or offset")
    if "shell" in doc and doc["shell"] is not None:
        result["shell"] = _ring(doc["shell"], "/shell")
    for i, h in enumerate(doc.get("holes", [])):
        result["holes"].append(_ring(h, f"/holes/{i}"))
    if (result["entrances"] or result["holes"]) and result["shell"] is None:
        raise ValueError("/shell: required when entrances or holes are supplied")
    if result["entrances"]:
        ring = result["shell"]

        def on_edge(p, a, b):
            dx, dy = b[0] - a[0], b[1] - a[1]
            return (
                abs((p[0] - a[0]) * dy - (p[1] - a[1]) * dx)
                <= 1e-5 * max(1, math.hypot(dx, dy))
                and -1e-5
                <= (p[0] - a[0]) * dx + (p[1] - a[1]) * dy
                <= dx * dx + dy * dy + 1e-5
            )

        for key, item in result["entrances"].items():
            if not any(
                on_edge(item["a"], a, b) and on_edge(item["b"], a, b)
                for a, b in zip(ring, ring[1:] + ring[:1])
            ):
                raise ValueError(
                    f"/entrances/{key}: both endpoints must lie on one shell edge"
                )
    return result


def _tag(entity, **values):
    entity.set_xdata(
        APPID, [(1000, f"{k}={v}") for k, v in values.items() if v is not None]
    )


def _tags(entity):
    if not entity.has_xdata(APPID):
        return {}
    data = {}
    for tag in entity.get_xdata(APPID):
        if tag.code == 1000 and "=" in tag.value:
            k, v = tag.value.split("=", 1)
            if k in data:
                raise ValueError(f"{_where(entity)}: duplicate XDATA key {k}")
            data[k] = v
    return data


def _where(entity):
    coord = "(location unavailable)"
    point = None
    typ = entity.dxftype()
    if typ == "LWPOLYLINE":
        pts = list(entity.get_points("xy"))
        if pts:
            point = pts[0]
    elif typ == "POLYLINE" and entity.vertices:
        point = entity.vertices[0].dxf.location
    else:
        for attr in ("insert", "center", "start", "location"):
            if entity.dxf.hasattr(attr):
                point = entity.dxf.get(attr)
                break
    if point is not None:
        coord = f"({float(point[0]):.3f},{float(point[1]):.3f})"
    return f"handle={entity.dxf.handle} layer={entity.dxf.layer} at {coord}"


def _geometry(entity):
    typ = entity.dxftype()
    if typ == "LINE":
        return [_xy(entity.dxf.start), _xy(entity.dxf.end)]
    if typ == "LWPOLYLINE":
        if not entity.closed:
            raise ValueError("open LWPOLYLINE")
        points = list(entity.get_points("xyb"))
        if any(abs(p[2]) > 1e-10 for p in points):
            raise ValueError("arc bulge in LWPOLYLINE")
        return _ring([p[:2] for p in points], "LWPOLYLINE")
    if typ == "POLYLINE":
        if not entity.is_closed:
            raise ValueError("open POLYLINE")
        if not entity.is_2d_polyline:
            raise ValueError("3D or mesh POLYLINE")
        if any(v.dxf.get("bulge", 0) for v in entity.vertices):
            raise ValueError("arc bulge in POLYLINE")
        return _ring([v.dxf.location for v in entity.vertices], "POLYLINE")
    raise ValueError(f"unsupported {typ}")


def _entity_z(entity):
    if entity.dxftype() == "LINE":
        return float(entity.dxf.start.z), float(entity.dxf.end.z)
    if entity.dxftype() == "LWPOLYLINE":
        return (float(entity.dxf.get("elevation", 0)),)
    if entity.dxftype() == "POLYLINE":
        return tuple(float(v.dxf.location.z) for v in entity.vertices)
    return ()


def export_dxf(doc, path):
    """Write editable R2013 DXF. Return the path and unmapped source JSON paths."""
    data = _source(doc)
    drawing = ezdxf.new("R2013", setup=True)
    drawing.header["$INSUNITS"] = 4
    drawing.header["$MEASUREMENT"] = 1
    drawing.header["$LUNITS"] = 2
    if APPID not in drawing.appids:
        drawing.appids.new(APPID)
    model = drawing.modelspace()

    def add(kind, level, key, geom, meta=None, material=None):
        layer = _layer(kind, level, material)
        if layer not in drawing.layers:
            drawing.layers.new(layer)
        z = data["levels"][level]["elevation"] if level in data["levels"] else 0
        if kind in ("walls", "openings", "entrances"):
            entity = model.add_line(
                (*geom[0], z), (*geom[1], z), dxfattribs={"layer": layer}
            )
        elif kind == "levels":
            entity = model.add_point((0, 0, z), dxfattribs={"layer": layer})
        else:
            entity = model.add_lwpolyline(
                geom, close=True, dxfattribs={"layer": layer, "elevation": z}
            )
        _tag(
            entity,
            kind=kind,
            id=key,
            guid=_guid(data["project_id"], kind, key),
            level=level,
            **(meta or {}),
        )
        return entity

    for key, level in data["levels"].items():
        add(
            "levels",
            key,
            key,
            None,
            {
                "name": level["name"],
                "height": level["height"],
                "project_id": data["project_id"],
                "sync_base":doc.get("_sync_base"),
                "project": data["project"],
            },
        )
    for key, w in data["walls"].items():
        add(
            "walls",
            w["level"],
            key,
            [w["a"], w["b"]],
            {"thickness": float(w["thickness"])},
            w.get("material"),
        )
    for key, op in data["openings"].items():
        wall = data["walls"][str(op["wall"])]
        a, b = wall["a"], wall["b"]
        length = math.dist(a, b)
        direction = [(b[i] - a[i]) / length for i in range(2)]
        offset, width = float(op["offset"]), float(op["width"])
        p = [
            [a[i] + direction[i] * distance for i in range(2)]
            for distance in (offset, offset + width)
        ]
        add(
            "openings",
            wall["level"],
            key,
            p,
            {"wall": str(op["wall"]), "height": float(op["height"])},
        )
    for kind in ("columns", "spaces"):
        for key, item in data[kind].items():
            add(
                kind,
                item["level"],
                key,
                item["polygon"],
                {"name": item.get("name")},
                item.get("material") if kind == "columns" else None,
            )
    if data["shell"] is not None:
        add("shell", next(iter(data["levels"])), "shell", data["shell"])
    for i, polygon in enumerate(data["holes"]):
        add("holes", next(iter(data["levels"])), str(i), polygon)
    for key, item in data["entrances"].items():
        add("entrances", item["level"], key, [item["a"], item["b"]])
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(target)
    drawing.saveas(target)
    accepted = {
        "project",
        "project_id",
        "units",
        "height",
        "levels",
        "walls",
        "openings",
        "columns",
        "spaces",
        "shell",
        "holes",
        "entrances",
    }
    fields = {
        "walls": {"id", "a", "b", "thickness", "level", "material"},
        "openings": {"id", "wall", "offset", "width", "height"},
        "columns": {"id", "polygon", "level", "material"},
        "spaces": {"id", "name", "polygon", "level"},
        "entrances": {"id", "a", "b", "level"},
        "levels": {"id", "name", "elevation", "height"},
    }
    unmapped = [f"/{k}" for k in doc if k not in accepted]
    for kind, allowed in fields.items():
        for i, item in enumerate(doc.get(kind, [])):
            unmapped.extend(f"/{kind}/{i}/{k}" for k in item if k not in allowed)
    return {"path": str(target), "unmapped": sorted(unmapped)}


def _mapped_kind(layer, mapping):
    for kind, names in mapping.items():
        if kind not in KINDS or kind == "levels":
            raise ValueError(f"layer_map: unsupported kind {kind}")
        if layer in ([names] if isinstance(names, str) else names):
            return kind
    return None


def read_dxf(path, *, layer_map=None, unit_scale_to_mm=None):
    """Read native entities. `layer_map` maps kind to source layer(s).

    Unknown units require an explicit mm-per-drawing-unit factor. Untagged mapped
    entities get provisional IDs and diagnostics; no identity is inferred.
    """
    drawing = ezdxf.readfile(str(path))
    insunits = int(drawing.header.get("$INSUNITS", 0))
    unit_factors = {1: 25.4, 2: 304.8, 4: 1.0, 5: 10.0, 6: 1000.0, 7: 1_000_000.0}
    if unit_scale_to_mm is None:
        if insunits not in unit_factors:
            raise ValueError(
                f"$INSUNITS={insunits}: unknown or unsupported drawing units; pass unit_scale_to_mm explicitly"
            )
        factor = unit_factors[insunits]
    else:
        factor = float(unit_scale_to_mm)
        if not math.isfinite(factor) or factor <= 0:
            raise ValueError("unit_scale_to_mm: must be positive finite")
    result = {
        "units": "mm",
        "source_insunits": insunits,
        "unit_scale_to_mm": factor,
        "project": None,
        "project_id": None,
        "levels": {},
        "walls": {},
        "openings": {},
        "columns": {},
        "spaces": {},
        "entrances": {},
        "shell": None,
        "holes": [],
        "diagnostics": [],
        "handles": {},
    }
    mapping = layer_map or {}
    if (
        layer_map is None
        and drawing.dxfversion == "AC1009"
        and any(e.dxf.layer == "SPACES" for e in drawing.modelspace())
    ):
        mapping = {"spaces": "SPACES", "walls": "WALLS", "openings": "OPENINGS"}
        result["diagnostics"].append(
            "legacy R12 Studio drawing: IDs, wall centreline, host relationships and levels are not verified"
        )
    pending_openings = []
    seen_guid = {}
    for entity in drawing.modelspace():
        layer = entity.dxf.layer
        built = _layer_info(layer)
        mapped = _mapped_kind(layer, mapping)
        location = _where(entity)
        if built and mapped and built[0] != mapped:
            result["diagnostics"].append(
                f"{location}: layer_map conflicts with DD layer type"
            )
            continue
        if built:
            kind, level, material = built
        elif mapped:
            kind, level, material = mapped, None, None
        else:
            result["diagnostics"].append(
                f"{location}: unmapped {entity.dxftype()} entity"
            )
            continue
        try:
            tags = _tags(entity)
            if tags and tags.get("kind") != kind:
                raise ValueError(
                    f"XDATA kind {tags.get('kind')} conflicts with layer kind {kind}"
                )
            if tags and level is not None and tags.get("level") != level:
                raise ValueError("XDATA level conflicts with layer")
            key = tags.get("id")
            if not key:
                key = f"unidentified_{entity.dxf.handle}"
                result["diagnostics"].append(
                    f"{location}: no stable entity id; provisional {key}"
                )
            guid = tags.get("guid")
            if guid:
                if guid in seen_guid:
                    raise ValueError(
                        f"duplicate stable GUID, also at handle={seen_guid[guid]}"
                    )
                seen_guid[guid] = entity.dxf.handle
            elif built:
                result["diagnostics"].append(f"{location}: missing stable GUID")
            if kind == "levels":
                if entity.dxftype() != "POINT":
                    raise ValueError("level marker must be POINT")
                if key in result["levels"]:
                    raise ValueError(f"duplicate level id {key}")
                pos = entity.dxf.location
                result["levels"][key] = {
                    "id": key,
                    "name": tags.get("name"),
                    "sync_base":tags.get("sync_base"),
                    "origin": [float(pos.x) * factor, float(pos.y) * factor],
                    "elevation": float(pos.z) * factor,
                    "height": float(tags["height"]) * factor
                    if "height" in tags
                    else None,
                    "guid": guid,
                    "handle": entity.dxf.handle,
                }
                if result["project_id"] is None:
                    result["project_id"], result["project"] = (
                        tags.get("project_id"),
                        tags.get("project"),
                    )
                elif result["project_id"] != tags.get("project_id") or result[
                    "project"
                ] != tags.get("project"):
                    raise ValueError("project metadata differs between level markers")
                continue
            geometry = _geometry(entity)
            if (
                kind in ("walls", "openings", "entrances")
                and entity.dxftype() != "LINE"
            ):
                raise ValueError(f"{kind} must be LINE")
            if kind in (
                "columns",
                "spaces",
                "shell",
                "holes",
            ) and entity.dxftype() not in ("LWPOLYLINE", "POLYLINE"):
                raise ValueError(f"{kind} must be closed polyline")
            geometry = [[p[0] * factor, p[1] * factor] for p in geometry]
            # Layer identity is authoritative for material; changing to another DD
            # material layer is a normal CAD edit and must be visible on readback.
            item = {
                "id": key,
                "level": level or tags.get("level"),
                "guid": guid,
                "handle": entity.dxf.handle,
                "layer": layer,
                "z": tuple(v * factor for v in _entity_z(entity)),
            }
            if item["level"] is None:
                result["diagnostics"].append(f"{location}: no level identity")
            if kind == "walls":
                item.update(
                    a=geometry[0],
                    b=geometry[1],
                    thickness=float(tags["thickness"]) * factor
                    if "thickness" in tags
                    else None,
                    material=material,
                )
            elif kind == "openings":
                item.update(
                    a=geometry[0],
                    b=geometry[1],
                    width=math.dist(*geometry),
                    wall=tags.get("wall"),
                    height=float(tags["height"]) * factor if "height" in tags else None,
                )
                pending_openings.append(item)
            elif kind == "entrances":
                item.update(a=geometry[0], b=geometry[1])
            else:
                item.update(polygon=geometry)
                if kind == "columns":
                    item["material"] = material
                if kind == "spaces":
                    item["name"] = tags.get("name")
            if kind in ("shell", "holes"):
                if kind == "shell":
                    if result["shell"] is not None:
                        raise ValueError("multiple shell entities")
                    result["shell"] = item
                else:
                    result["holes"].append(item)
            else:
                if key in result[kind]:
                    raise ValueError(
                        f"duplicate id {key}, also at handle={result[kind][key]['handle']}"
                    )
                result[kind][key] = item
            result["handles"][entity.dxf.handle] = {
                "kind": kind,
                "id": key,
                "layer": layer,
            }
        except (ValueError, KeyError, TypeError) as exc:
            result["diagnostics"].append(f"{location}: {exc}")
    for item in pending_openings:
        host = result["walls"].get(item["wall"])
        if host:
            a, b = host["a"], host["b"]
            length = math.dist(a, b)
            if length > 0:
                direction = [(b[i] - a[i]) / length for i in range(2)]
                start = sum((item["a"][i] - a[i]) * direction[i] for i in range(2))
                end = sum((item["b"][i] - a[i]) * direction[i] for i in range(2))
                item["offset"] = min(start, end)
                off_axis = [
                    abs((p[0] - a[0]) * direction[1] - (p[1] - a[1]) * direction[0])
                    for p in (item["a"], item["b"])
                ]
                if max(off_axis) > 1e-5:
                    result["diagnostics"].append(
                        f"handle={item['handle']} layer={item['layer']} at ({item['a'][0]:.3f},{item['a'][1]:.3f}): opening is off host wall"
                    )
            else:
                result["diagnostics"].append(
                    f"handle={item['handle']}: zero-length host wall"
                )
        else:
            result["diagnostics"].append(
                f"handle={item['handle']} layer={item['layer']} at ({item['a'][0]:.3f},{item['a'][1]:.3f}): opening host wall is unknown"
            )
    for kind in ("walls", "openings", "columns", "spaces", "entrances"):
        for item in result[kind].values():
            if item["level"] is not None and item["level"] not in result["levels"]:
                result["diagnostics"].append(
                    f"handle={item['handle']} layer={item['layer']}: referenced level {item['level']} has no verified marker"
                )
            elif item["level"] is not None and any(
                abs(z - result["levels"][item["level"]]["elevation"]) > 1e-5
                for z in item["z"]
            ):
                result["diagnostics"].append(
                    f"handle={item['handle']} layer={item['layer']}: geometry Z differs from level elevation"
                )
    for item in ([result["shell"]] if result["shell"] is not None else []) + result[
        "holes"
    ]:
        if item["level"] in result["levels"] and any(
            abs(z - result["levels"][item["level"]]["elevation"]) > 1e-5
            for z in item["z"]
        ):
            result["diagnostics"].append(
                f"handle={item['handle']} layer={item['layer']}: geometry Z differs from level elevation"
            )
    return result


def verify_dxf(doc, path):
    """Reopen and compare against source; raise with paths, handles and diagnostics."""
    expected = _source(doc)
    got = read_dxf(path)
    errors = list(got["diagnostics"])

    def near(a, b):
        try:
            return math.isclose(float(a), float(b), rel_tol=0, abs_tol=1e-5)
        except (TypeError, ValueError):
            return False

    def points(a, b):
        return len(a) == len(b) and all(
            near(x, y) for p, q in zip(a, b) for x, y in zip(p, q)
        )

    if (
        got["unit_scale_to_mm"] != 1
        or got["project_id"] != expected["project_id"]
        or got["project"] != expected["project"]
    ):
        errors.append("/units or /project: drawing unit or identity differs")
    for kind in ("levels", "walls", "openings", "columns", "spaces", "entrances"):
        actual = got[kind]
        source = expected[kind]
        if set(actual) != set(source):
            errors.append(
                f"/{kind}: IDs expected {sorted(source)}, got {sorted(actual)}"
            )
        for key in set(actual) & set(source):
            a, b = actual[key], source[key]
            bad = a["guid"] != _guid(expected["project_id"], kind, key)
            if kind == "levels":
                bad |= (
                    a["name"] != b["name"]
                    or not near(a["elevation"], b["elevation"])
                    or not near(a["height"], b["height"])
                    or not points([a["origin"]], [[0, 0]])
                )
            else:
                bad |= a["level"] != (
                    b["level"]
                    if kind != "openings"
                    else expected["walls"][str(b["wall"])]["level"]
                )
                if kind in ("walls", "entrances"):
                    bad |= not points([a["a"], a["b"]], [b["a"], b["b"]])
                if kind == "walls":
                    bad |= not near(a["thickness"], b["thickness"]) or a[
                        "material"
                    ] != b.get("material")
                if kind == "openings":
                    wall = expected["walls"][str(b["wall"])]
                    length = math.dist(wall["a"], wall["b"])
                    direction = [
                        (wall["b"][i] - wall["a"][i]) / length for i in range(2)
                    ]
                    p = [
                        [wall["a"][i] + direction[i] * distance for i in range(2)]
                        for distance in (
                            float(b["offset"]),
                            float(b["offset"]) + float(b["width"]),
                        )
                    ]
                    bad |= (
                        not points([a["a"], a["b"]], p)
                        or not near(a["width"], b["width"])
                        or not near(a["height"], b["height"])
                        or a["wall"] != str(b["wall"])
                        or not near(a.get("offset"), b["offset"])
                    )
                if kind in ("columns", "spaces"):
                    bad |= not points(a["polygon"], b["polygon"])
                if kind == "columns":
                    bad |= a["material"] != b.get("material")
                if kind == "spaces":
                    bad |= a["name"] != b.get("name")
            if bad:
                errors.append(
                    f"/{kind}/{key}: DXF content differs, handle={a['handle']} layer={a.get('layer', 'level marker')}"
                )
    if (got["shell"] is None) != (expected["shell"] is None):
        errors.append("/shell: presence differs")
    elif got["shell"] is not None:
        a = got["shell"]
        if not points(a["polygon"], expected["shell"]) or a["guid"] != _guid(
            expected["project_id"], "shell", "shell"
        ):
            errors.append(f"/shell: geometry or ID differs, handle={a['handle']}")
    if len(got["holes"]) != len(expected["holes"]):
        errors.append(
            f"/holes: count expected {len(expected['holes'])}, got {len(got['holes'])}"
        )
    for i, (a, b) in enumerate(zip(got["holes"], expected["holes"])):
        if not points(a["polygon"], b) or a["guid"] != _guid(
            expected["project_id"], "holes", str(i)
        ):
            errors.append(f"/holes/{i}: geometry or ID differs, handle={a['handle']}")
    if errors:
        raise ValueError("DXF verification failed:\n" + "\n".join(errors))
    return got
