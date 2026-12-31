"""Compare object fields against a single confirmed revision. No time-based winner."""

from __future__ import annotations

import copy
import math
from pathlib import Path
import sys
import uuid
from shapely import Polygon, LineString, box

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spatial import normalize, require, digest, measure, check_fixed, positive
from planning import verify_plan, opening_line
from dispatch import move, validate


def index(doc, kind):
    return {x["id"]: x for x in doc.get(kind, [])}


def near(a, b, tol=0.01):
    if isinstance(a, (tuple, list)):
        return (
            isinstance(b, (tuple, list))
            and len(a) == len(b)
            and all(near(x, y, tol) for x, y in zip(a, b))
        )
    if isinstance(a, (float, int)) and isinstance(b, (float, int)):
        return math.isfinite(float(a)) and math.isfinite(float(b)) and abs(a - b) <= tol
    return a == b


def same_polygon(a, b):
    p, q = Polygon(a), Polygon(b)
    return (
        p.is_valid
        and q.is_valid
        and p.exterior.hausdorff_distance(q.exterior) < 0.01
        and abs(p.area - q.area) < 0.01 * (p.length + q.length)
    )


def validate_base(source):
    d = normalize(source)
    require(
        len(d["levels"]) == 1 and not d.get("holes") and not d.get("unresolved"),
        "One reconciled level without holes required",
    )
    require(
        all(
            "/" not in item["id"] and "=" not in item["id"]
            for k in ("walls", "openings", "columns", "spaces")
            for item in d[k]
        ),
        "IDs cannot contain / or = in sync",
    )
    require(
        all(
            o.get("sill", 0) == 0 and o.get("type", "door") == "door"
            for o in d["openings"]
        ),
        "Only ground-level doors supported",
    )
    require(
        not any(
            r.get("inside") or r.get("holes") or r.get("basis", "axis") != "axis"
            for r in d["spaces"]
        ),
        "Measured room overrides need independent review",
    )
    require(not any(k.startswith("_") for k in d), "Reserved exchange keys")
    validate(d)
    return d


def evidence(d):
    data = measure(d)
    if d.get("assemblies"):
        from detail_sheets import profiles
        from takeoff import ledger

        profiles(d, ledger(d))
    require(
        all(c["status"] == "met" for c in data["checks"]),
        f"Area check: {data['checks']}",
    )
    result = dict(areas=data["rooms"], notes=data["unresolved"], access="unverified")
    if d.get("layout_solution"):
        f = d["layout_solution"]
        v = verify_plan(d, f["fixtures"], f["clearance_mm"])
        result.update(
            access="verified",
            clearance_mm=v["clearance_mm"],
            door_swing=v["door_swing"],
            path_lengths_m={
                k: round(LineString(path).length / 1000, 4)
                for k, path in v["paths"].items()
            },
        )
    else:
        require(
            not d.get("brief", {}).get("clearance_mm"),
            "Missing layout to recheck circulation",
        )
    return result


def expected_guid(fmt, project, kind, key):
    if fmt in ("dxf", "dwg"):
        from dxf_io import _guid

        return _guid(project, kind, key)
    if fmt == "ifc":
        from ifc_io import _guid

        return _guid(project, kind[:-1], key)
    if fmt == "blend":
        unit = "door" if kind == "openings" else kind[:-1]
        return str(
            uuid.uuid5(
                uuid.NAMESPACE_URL, f"design-dispatch-blender/{project}/{unit}/{key}"
            )
        )
    raise ValueError("Unsupported reader")


def identify(d, result, fmt):
    project = d["project_id"]
    require(result["units"] == "mm", "Drawing units")
    cad = fmt in ("dxf", "dwg")
    diagnostics = result["diagnostics"]
    notes = []
    if cad:
        from managed_update import _safe_diagnostics

        require(not _safe_diagnostics(result), "Ambiguous CAD: " + str(diagnostics[:3]))
        notes.extend(diagnostics)
        require(
            result.get("unit_scale_to_mm") == 1 and result["source_insunits"] == 4,
            "Required DXF INSUNITS=4",
        )
        require(len(result["levels"]) == 1, "Unexpected level")
        stamp = next(iter(result["levels"].values())).get("sync_base")
    else:
        stamp = result.get("sync_base")
        if fmt == "skp":
            require(
                diagnostics.get("status") == "ok",
                "SKP identity/geometry conflict: " + str(diagnostics),
            )
            notes.extend(diagnostics["unmarked_groups"])
        elif fmt == "blend":
            require(
                all(x["code"] == "wall_door_gap_mismatch" for x in diagnostics),
                "Blender identity/geometry conflict: " + str(diagnostics),
            )
            notes.extend(diagnostics)
        else:
            require(
                fmt == "ifc" and not diagnostics, "IFC diagnostics: " + str(diagnostics)
            )
    require(stamp == digest(d), "Missing or stale revision marker")
    if fmt == "ifc":
        from ifc_io import _guid

        require(
            result["project_guid"] == _guid(project, "project", project),
            "IFC project changed",
        )
    elif fmt != "skp":
        require(result["project_id"] == project, "Project ID changed")
    if fmt != "skp":
        require(result["project"] == d["project"], "Project name changed")
        levels = index(d, "levels")
        require(set(result["levels"]) == set(levels), "Unexpected levels")
        for k, lvl in levels.items():
            found = result["levels"][k]
            require(
                all(
                    near(lvl[key], found[key])
                    for key in ("height", "elevation", "name")
                ),
                "Level changed",
            )
            if fmt == "ifc":
                require(
                    near(lvl["elevation"], found["placement_elevation"]),
                    "Level placement",
                )
            if cad:
                require(near(found["origin"], [0, 0]), "Origin changed")
            if fmt != "blend":
                require(
                    found["guid"] == expected_guid(fmt, project, "levels", k),
                    "Level ID lost",
                )
    kinds = ["walls", "openings", "columns"]
    if fmt != "skp":
        kinds.append("spaces")
    if cad:
        kinds.append("entrances")
        require(
            not result["holes"] and bool(result.get("shell")) == bool(d.get("shell")),
            "Shell or holes changed",
        )
        if d.get("shell"):
            require(
                same_polygon(result["shell"]["polygon"], d["shell"])
                and result["shell"]["guid"]
                == expected_guid(fmt, project, "shell", "shell"),
                "Shell changed",
            )
    for section in kinds:
        items = index(d, section)
        actual = result[section]
        require(
            set(items) == set(actual),
            f"{section}: duplicated, split, missing or unrecognized IDs",
        )
        for k, old in items.items():
            a = actual[k]
            require(a.get("id", k) == k, "Reassigned ID " + k)
            if fmt == "skp":
                require(
                    a.get("marker_source") == "attribute",
                    "Name recovery requires manual reconciliation",
                )
            else:
                require(
                    a["guid"] == expected_guid(fmt, project, section, k),
                    "Global identity changed " + k,
                )
            level = old.get("level", d["levels"][0]["id"])
            require(a.get("level", level) == level, "Level changed " + k)
            if "height" in a:
                require(
                    near(a["height"], old.get("height", d["height"])),
                    "Height changed " + k,
                )
            if fmt == "ifc" and "z" in a:
                require(
                    near(a["z"], d["levels"][0]["elevation"]), "Elevation changed " + k
                )
            if section == "columns":
                poly = (
                    list(
                        box(
                            a["x_mm"],
                            a["y_mm"],
                            a["x_mm"] + a["width_mm"],
                            a["y_mm"] + a["depth_mm"],
                        ).exterior.coords
                    )
                    if fmt == "skp"
                    else a["polygon"]
                )
                require(
                    same_polygon(poly, old["polygon"])
                    and a.get("material") == old.get("material")
                    and not a.get("holes"),
                    "Fixed column changed " + k,
                )
            if section == "entrances":
                require(
                    near(old["a"], a["a"]) and near(old["b"], a["b"]),
                    "Fixed entrance moved",
                )
            if section == "spaces":
                require(
                    a.get("name") == old.get("name") and not a.get("holes"),
                    "Unsupported space edit " + k,
                )
                if "floor" in a:
                    require(a["floor"] == old.get("floor"), "Unsupported floor change")
    return notes


def changes(d, result, fmt):
    notes = identify(d, result, fmt)
    events = {}

    def record(k, field, old, new):
        path = f"{k['id']}/{field}"
        require(not (k.get("locked") or k.get("fixed")), "Locked component " + path)
        events[path] = dict(before=old, after=new)

    for k, w in index(d, "walls").items():
        other = result["walls"][k]
        require(near(w["thickness"], other["thickness"]), "Wall thickness changed " + k)
        axis = 0 if w["a"][0] == w["b"][0] else 1
        delta = other["a"][axis] - w["a"][axis]
        for key in ("a", "b"):
            require(
                near(other[key][axis] - w[key][axis], delta)
                and near(other[key][1 - axis], w[key][1 - axis]),
                "Wall rotation, split or extension " + k,
            )
        if not near(delta, 0):
            require(
                not any(
                    o["wall"] == k and (o.get("locked") or o.get("fixed"))
                    for o in d["openings"]
                ),
                "Locked opening on " + k,
            )
            record(w, "move", w["a"][axis], round(w["a"][axis] + delta, 3))
        material = other["material"]
        if material != w.get("material"):
            require(
                isinstance(material, str) and material.strip() and len(material) < 100,
                "Missing wall finish " + k,
            )
            record(w, "material", w.get("material"), material)
    for k, o in index(d, "openings").items():
        a = result["openings"][k]
        require(
            a["wall"] == o["wall"]
            and positive(a["width"])
            and near(o["height"], a["height"]),
            "Door detached or height changed " + k,
        )
        if fmt in ("dxf", "dwg"):
            expected = opening_line(result["walls"][o["wall"]], a)
            require(
                near(list(expected.coords), [a["a"], a["b"]]), "Door outside host " + k
            )
        if fmt == "ifc":
            from ifc_io import _guid

            require(
                a["door_guid"] == _guid(d["project_id"], "door", k)
                and near(a["opening_position"], a["door_position"])
                and all(
                    near(a[key], a[target])
                    for key, target in [
                        ("door_width", "width"),
                        ("door_solid_width", "width"),
                        ("door_height", "height"),
                        ("door_solid_height", "height"),
                    ]
                ),
                "Inconsistent IFC door " + k,
            )
        if fmt in ("skp", "blend") and "material" in a:
            require(
                a.get("material")
                == o.get("material", "door" if fmt == "blend" else None),
                "Door finish requires review " + k,
            )
        old = [o["width"], o["offset"]]
        updated = [round(a["width"], 3), round(a["offset"], 3)]
        if not near(old, updated):
            require(
                not near(old[0], updated[0])
                and (
                    near(old[1], updated[1])
                    or near(old[1] + old[0] / 2, updated[1] + updated[0] / 2)
                ),
                "Door shift or unknown width anchor " + k,
            )
            record(o, "width", old, updated)
    if fmt == "blend" and result["diagnostics"]:
        require(any(k.endswith("/width") for k in events), "Unresolved mesh gap")
    return events, notes


def revise(d, events):
    result = copy.deepcopy(d)
    affected = {
        index(d, "openings")[k.split("/")[0]]["wall"]
        if k.endswith("/width")
        else k.split("/")[0]
        for k in events
    }
    require(len(affected) <= 1, "Review edits to multiple walls separately")
    shifts = [k for k in events if k.endswith("/move")]
    require(len(shifts) <= 1, "Only one partition translation per revision")
    if shifts:
        event = events[shifts[0]]
        move(result, shifts[0].split("/")[0], event["after"] - event["before"])
    for name, event in events.items():
        key, field = name.split("/")
        if field == "width":
            o = index(result, "openings")[key]
            o["width"], o["offset"] = event["after"]
        elif field == "material":
            index(result, "walls")[key]["material"] = event["after"]
    if events:
        result["revision"] = "R" + str(int(d["revision"][1:]) + 1)
    check_fixed(d, result)
    validate(result)
    for w in result["walls"]:
        if w["id"] + "/move" in events:
            for col in d["columns"]:
                require(
                    LineString([w["a"], w["b"]]).distance(Polygon(col["polygon"]))
                    >= w["thickness"] / 2 - 0.001,
                    "Partition intersects column",
                )
    for a in result["openings"]:
        w = index(result, "walls")[a["wall"]]
        if w.get("locked") or w.get("fixed"):
            require(index(d, "openings")[a["id"]] == a, "Locked host changed")
    return result


def assess(base, observations, choices=None):
    d = validate_base(base)
    require(observations, "At least one registered source required")
    decisions = choices or {}
    report = dict(
        project=d["project_id"],
        revision=d["revision"],
        baseline=digest(d),
        sources={},
        conflicts={},
        blocked={},
        before=evidence(d),
        decisions=decisions,
    )
    all_edits = {}
    for fmt, observed in observations.items():
        try:
            events, notes = changes(d, observed, fmt)
            source = report["sources"][fmt] = dict(changes=events, notes=notes)
            for k, v in events.items():
                all_edits.setdefault(k, {})[fmt] = v
            variant = revise(d, events)
            for k, r in observed.get("spaces", {}).items():
                require(
                    any(
                        same_polygon(r["polygon"], index(proj, "spaces")[k]["polygon"])
                        for proj in (d, variant)
                    ),
                    "Unexpected room geometry " + k,
                )
            try:
                source["impact"] = evidence(variant)
            except ValueError as exc:
                source["constraint_error"] = str(exc)
        except (KeyError, ValueError, TypeError, IndexError, StopIteration) as exc:
            report["blocked"][fmt] = str(exc)
    selected = {}
    used = set()
    for path, edits in all_edits.items():
        first = next(iter(edits.values()))
        if all(near(v["after"], first["after"]) for v in edits.values()):
            selected[path] = first
        elif path in decisions and decisions[path] in edits:
            selected[path] = edits[decisions[path]]
            used.add(path)
        else:
            report["conflicts"][path] = edits
    require(
        set(decisions) == used,
        "Only resolve reported conflicts using current source names",
    )
    report.update(changes=selected)
    if report["blocked"] or report["conflicts"]:
        report["status"] = "blocked" if report["blocked"] else "conflict"
        return report, None
    if not selected:
        report["status"] = "unchanged"
        return report, None
    try:
        result = revise(d, selected)
        report.update(after=evidence(result), target=digest(result), status="ready")
        return report, result
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        report["status"] = "blocked"
        report["blocked"]["combined"] = str(exc)
        return report, None
