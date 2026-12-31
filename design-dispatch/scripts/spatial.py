"""Canonical measured project in millimetres. No inferred approval or hidden gross-to-net fallback."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import hashlib
import json
import math
import re

from shapely import LineString, Polygon, Point, union_all, is_valid_reason


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(value):
    data = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(data.encode("utf8")).hexdigest()


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, value):
    with Path(path).open("x", encoding="utf8", newline="\n") as fp:
        json.dump(value, fp, ensure_ascii=False, indent=2, allow_nan=False)


def finite(value):
    return type(value) in (int, float) and math.isfinite(value) and abs(value) <= 1e9


def positive(value):
    return finite(value) and value > 0


def segment(a, b, where):
    for point in (a, b):
        require(
            len(point) == 2 and all(finite(x) for x in point), where + " invalid point"
        )
    line = LineString([a, b])
    require(line.length > 0, where + " zero length")
    return line


def polygon(ring, where, holes=()):
    for points in [ring, *holes]:
        require(
            len(points) >= 3
            and all(len(p) == 2 and all(finite(x) for x in p) for p in points),
            where + " invalid ring",
        )
    result = Polygon(ring, holes)
    require(
        result.is_valid and not result.is_empty and result.area > 0,
        where + " " + is_valid_reason(result),
    )
    return result


def convert_spec(spec, supplement):
    """Map design_spec 1.0 and explicit production choices. Keep original references outside published outputs."""
    import jsonschema

    schema = load(
        Path(__file__).resolve().parents[1] / "references/design_spec.schema.json"
    )
    jsonschema.Draft202012Validator(schema).validate(spec)
    project = spec["project"]
    doc = {
        k: deepcopy(v)
        for k, v in supplement.items()
        if k not in ("spaces", "walls", "openings", "project", "project_id", "units")
    }
    doc.update(
        project=project["title"],
        project_id=project["projectId"],
        units=spec["units"],
        origin=dict(kind="design_spec", sha256=digest(spec)),
        spaces=[],
        walls=[],
        openings=[],
    )
    doc.setdefault("revision", spec.get("revision", "R1"))
    doc["constraints"] = deepcopy(spec["constraints"])
    doc["concept"] = deepcopy(spec["concept"])
    doc["deliverableScope"] = deepcopy(spec["deliverableScope"])
    heights = {r["ceilingHeightMm"] for r in spec["spaces"]} | {
        w["heightMm"] for w in spec["walls"]
    }
    if "height" not in doc and len(heights) == 1:
        doc["height"] = next(iter(heights))
    levels = {level["elevation"]: level["id"] for level in doc.get("levels", [])}

    def floor(z):
        if not levels and z == 0:
            return "L1"
        require(z in levels, f"Provide levels for elevation {z}")
        return levels[z]

    extra = supplement.get("spaces", {})
    require(isinstance(extra, dict), "supplement.spaces must be keyed by room id")
    diagnostics = []
    for i, room in enumerate(spec["spaces"]):
        choices = extra.get(room["id"], {})
        require(
            set(choices)
            <= {
                "use",
                "seats",
                "floor",
                "wet",
                "inside",
                "holes",
                "basis",
                "column_inventory_complete",
                "finish_mm",
            },
            f"/spaces/{i}: production choices cannot replace source geometry",
        )
        item = dict(
            id=room["id"],
            name=room["name"],
            polygon=room["polygonMm"],
            level=floor(room["floorLevelMm"]),
            floor=room["finishes"]["floorMaterialCode"],
            finishes=room["finishes"],
            declared_area_m2=room["areaSqm"],
            basis="zone",
        )
        item.update(choices)
        for key in ("seats", "use"):
            if key not in item:
                diagnostics.append(f"/spaces/{i}/{key}")
        doc["spaces"].append(item)
    for i, w in enumerate(spec["walls"]):
        if w["status"] == "demolish":
            diagnostics.append(
                f"/walls/{i}/status: demolition requires a separate phase"
            )
            continue
        doc["walls"].append(
            dict(
                id=w["id"],
                a=w["startMm"][:2],
                b=w["endMm"][:2],
                level=floor(w.get("zMm", 0)),
                thickness=w["thicknessMm"],
                height=w["heightMm"],
                locked=w["status"] == "existing",
                source_layer=w["layer"],
                material=w.get("constructionCode"),
            )
        )
    walls = {w["id"]: w for w in doc["walls"]}
    for i, opening in enumerate(spec["openings"]):
        where = f"/openings/{i}"
        host = walls.get(opening["wallId"])
        require(host, where + " unknown or removed host")
        line = segment(host["a"], host["b"], where)
        pt = Point(opening["originMm"][:2])
        require(line.distance(pt) < 0.01, where + "/originMm: not on wall")
        anchor = supplement.get("opening_anchor")
        require(
            anchor in ("start", "center"),
            where + ": specify opening_anchor start or center",
        )
        offset = line.project(pt) - (
            opening["widthMm"] / 2 if anchor == "center" else 0
        )
        doc["openings"].append(
            dict(
                id=opening["id"],
                wall=host["id"],
                type=opening["type"],
                offset=offset,
                width=opening["widthMm"],
                height=opening["heightMm"],
                sill=opening["sillHeightMm"],
            )
        )
    for key in ("furniture", "materials", "constructions"):
        if spec.get(key):
            doc[key] = deepcopy(spec[key])
    doc["unresolved"] = diagnostics
    return doc


def normalize(source, supplement=None):
    if source.get("schemaVersion") == "1.0.0" and isinstance(
        source.get("project"), dict
    ):
        doc = convert_spec(source, supplement or {})
    else:
        require(not supplement, "A supplement is only valid for design_spec")
        doc = deepcopy(source)
    require(doc.get("units") == "mm", "/units: millimetres required")
    require(
        doc.get("project_id") and doc.get("project"), "project and project_id required"
    )
    require(
        re.fullmatch(r"R[1-9][0-9]*", doc.get("revision", "")),
        "revision R1, R2, ... required",
    )
    if "levels" not in doc:
        require(positive(doc.get("height")), "/height required")
        doc["levels"] = [dict(id="L1", name="首层", elevation=0, height=doc["height"])]
    levels = {}
    for i, lvl in enumerate(doc["levels"]):
        key = lvl["id"]
        require(
            key not in levels and positive(lvl["height"]) and finite(lvl["elevation"]),
            f"/levels/{i}",
        )
        levels[key] = lvl
    require(bool(levels), "empty levels")
    first = next(iter(levels))
    doc.setdefault("height", levels[first]["height"])
    require(
        doc["height"] == levels[first]["height"], "/height conflicts with first level"
    )
    ids = set()
    for kind in ("spaces", "walls", "columns", "entrances", "openings"):
        for i, item in enumerate(doc.setdefault(kind, [])):
            key = item["id"]
            require(
                isinstance(key, str) and key.strip() and key not in ids,
                f"/{kind}/{i}/id: duplicate or empty {key}",
            )
            ids.add(key)
            if kind != "openings":
                require(item.setdefault("level", first) in levels, f"/{kind}/{i}/level")
    if "shell" in doc:
        site = polygon(doc["shell"], "/shell", doc.get("holes", []))
        for i, entry in enumerate(doc["entrances"]):
            edge = segment(entry["a"], entry["b"], f"/entrances/{i}")
            require(
                site.exterior.buffer(0.01).covers(edge),
                f"/entrances/{i}: not on exterior",
            )
    walls = {w["id"]: w for w in doc["walls"]}
    for k, w in walls.items():
        segment(w["a"], w["b"], f"/walls/{k}")
        require(positive(w["thickness"]), f"/walls/{k}/thickness")
    spans = {}
    for i, o in enumerate(doc["openings"]):
        w = walls.get(o["wall"])
        where = f"/openings/{i}"
        require(
            w
            and finite(o["offset"])
            and positive(o["width"])
            and positive(o["height"])
            and finite(o.get("sill", 0))
            and o.get("sill", 0) >= 0,
            where + ": host or dimensions",
        )
        a = o["offset"]
        b = a + o["width"]
        require(
            a >= 0
            and b <= math.dist(w["a"], w["b"]) + 1e-5
            and o["height"] + o.get("sill", 0) <= levels[w["level"]]["height"],
            where + ": outside wall",
        )
        require(
            all(a >= v or b <= u for u, v in spans.setdefault(o["wall"], [])),
            where + ": overlapping opening",
        )
        spans[o["wall"]].append((a, b))
    if "survey_faces" in doc:
        from intake import check_survey
        require(isinstance(doc["survey_faces"],dict) and doc["survey_faces"],"Empty survey_faces")
        check_survey(doc)
    return doc


def fixed_index(source):
    doc = normalize(source)
    result = {
        "units": doc["units"],
        "levels": doc["levels"],
        "project_id": doc["project_id"],
    }
    for key in ("shell", "holes", "coordinate_system","survey_faces","intake","quantity_policy","protected_fields"):
        if key in doc:
            result[key] = doc[key]
    for key in doc.get("protected_fields",[]):
        require(key in ("height","style","rates","currency","price_basis","brief","assemblies","column_inventory_complete","rate_sources") and key in doc, "Unsupported protected field")
        result["protected/"+key]=doc[key]
    for kind in ("columns", "entrances", "walls", "openings", "spaces"):
        for item in doc[kind]:
            if (
                kind in ("columns", "entrances")
                or item.get("locked")
                or item.get("fixed")
            ):
                result[kind + "/" + item["id"]] = item
    return result


def check_fixed(baseline, candidate):
    before = fixed_index(baseline)
    after = fixed_index(candidate)
    changed = [key for key, value in before.items() if value != after.get(key)]
    require(not changed, "Locked geometry changed: " + ", ".join(changed))
    return digest(before)


def measure(source):
    doc = normalize(source)
    results = {}
    flags = list(doc.get("unresolved", []))
    shells = {}
    for level in doc["levels"]:
        ring = level.get("shell", doc.get("shell"))
        holes = level.get("holes", doc.get("holes", []))
        if ring:
            shells[level["id"]] = polygon(ring, f"/levels/{level['id']}/shell", holes)
        elif holes:
            raise ValueError(f"/levels/{level['id']}/holes require a shell")
    for level in doc["levels"]:
        key = level["id"]
        walls = [w for w in doc["walls"] if w["level"] == key]
        axes = [LineString((w["a"], w["b"])) for w in walls]
        footprints = union_all(
            [
                axis.buffer(w["thickness"] / 2, cap_style="flat")
                for w, axis in zip(walls, axes)
            ]
        )
        cols = {
            c["id"]: polygon(c["polygon"], "/columns/" + c["id"])
            for c in doc["columns"]
            if c["level"] == key
        }
        column_union = union_all(list(cols.values()))
        rooms = {}
        for r in doc["spaces"]:
            if r["level"] != key:
                continue
            rid = r["id"]
            where = "/spaces/" + rid
            gross = polygon(r["polygon"], where, r.get("holes", []))
            if key in shells:
                site = shells[key]
                require(
                    Polygon(site.exterior).buffer(0.001).covers(gross),
                    where + " outside shell",
                )
                gross = gross.intersection(site)
            require(gross.area > 0, where + " empty")
            for other, area in rooms.items():
                require(
                    gross.intersection(area).area < 0.01, where + " overlaps " + other
                )
            rooms[rid] = gross
            basis = r.get("basis", doc.get("area_basis", "axis"))
            require(basis in ("axis", "zone", "inside"), where + "/basis")
            inside = None
            if "inside" in r:
                inside = polygon(r["inside"], where + "/inside")
                require(
                    gross.buffer(0.001).covers(inside),
                    where + " inside extends outside room",
                )
            elif basis == "inside":
                inside = gross
            elif (
                basis == "axis"
                and axes
                and union_all(axes).buffer(0.01).covers(gross.exterior)
            ):
                inside = gross.difference(footprints)
            finish = r.get("finish_mm", 0)
            require(finite(finish) and finish >= 0, where + "/finish_mm")
            if inside is not None and finish:
                inside = inside.buffer(-finish, join_style="mitre")
            if inside is not None:
                require(inside.area > 0, where + " no interior")
            complete = (
                r.get(
                    "column_inventory_complete",
                    doc.get("column_inventory_complete", False),
                )
                is True
            )
            net = inside.difference(column_union) if inside is not None else None

            def sqm(geom):
                return round(geom.area / 1e6, 8) if geom is not None else None

            data = dict(
                level=key,
                basis=basis,
                zone_m2=sqm(gross),
                axis_m2=sqm(gross) if basis == "axis" else None,
                inside_m2=sqm(inside),
                column_m2=sqm(inside.intersection(column_union))
                if inside is not None
                else None,
                column_ids=sorted(
                    k
                    for k, v in cols.items()
                    if inside is not None and inside.intersection(v).area > 0
                ),
                net_upper_m2=sqm(net),
                net_m2=sqm(net) if complete else None,
                finish_mm=finish,
            )
            if inside is None:
                flags.append(
                    where + "/inside: missing measured ring or complete wall axes"
                )
            if not complete:
                flags.append(where + "/columns: inventory not confirmed")
            if (
                "declared_area_m2" in r
                and abs(float(r["declared_area_m2"]) - data["zone_m2"]) > 0.0001
            ):
                flags.append(where + "/declared_area_m2: disagrees with drawn zone")
            results[rid] = data
    checks = []
    for req in doc.get("requirements", []):
        metric, sep, rid = str(req.get("metric", "")).partition(":")
        field = {
            "space_area_m2": "axis_m2",
            "axis_area_m2": "axis_m2",
            "zone_area_m2": "zone_m2",
            "inside_area_m2": "inside_m2",
            "net_area_m2": "net_m2",
        }.get(metric)
        if not field:
            continue
        actual = results.get(rid, {}).get(field)
        stated = req.get("basis")
        if (stated is not None and stated + "_m2" != field) or (
            field != "net_m2"
            and re.search(
                r"净面积|净使用面积|\bnet\s+area\b", req.get("text", ""), re.I
            )
        ):
            actual = None
        op = req.get("op")
        target = req.get("value")
        status = "uncheckable"
        if actual is not None and finite(target) and op in ("<=", ">=", "="):
            ok = {
                "<=": actual <= target + 1e-8,
                ">=": actual >= target - 1e-8,
                "=": abs(actual - target) < 1e-8,
            }[op]
            status = "met" if ok else "not_met"
        checks.append(
            dict(
                id=req.get("id"),
                metric=req.get("metric"),
                actual=actual,
                op=op,
                target=target,
                status=status,
            )
        )
    return dict(
        revision=doc["revision"],
        units="m2",
        rooms=results,
        checks=checks,
        unresolved=flags,
        level_areas_m2={k: round(v.area / 1e6, 8) for k, v in shells.items()},
        fixed_sha256=digest(fixed_index(doc)),
        status="review" if flags or any(c["status"] != "met" for c in checks) else "ok",
    )
