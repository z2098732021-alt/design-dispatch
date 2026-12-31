"""L1 test fitting and bounded L2 space planning. Only verified candidates may enter production."""

from __future__ import annotations

import argparse
import copy
import itertools
import json
import math
from pathlib import Path
import sys
import tempfile
import time

from shapely import LineString, Point, Polygon, box, union_all
from shapely.ops import substring

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from layout import _path_grid, _rect, _seat_access, solve_room, verify_room
from spatial import (
    check_fixed,
    load,
    measure,
    normalize,
    polygon,
    positive,
    require,
    save,
)
from review_policy import blocked, guard, locate, snapshot, check_home, drift


def opening_line(w, o):
    axis = LineString([w["a"], w["b"]])
    return substring(axis, o["offset"], o["offset"] + o["width"])


def clear_region(doc, fixtures, clearance):
    """Build independent full-floor free space, removing wall solids except the actual door cuts."""
    rooms = [Polygon(s["polygon"], s.get("holes", [])) for s in doc["spaces"]]
    floor = union_all(rooms)
    if doc.get("shell"):
        shell = polygon(doc["shell"], "/shell", doc.get("holes", []))
        require(
            floor.symmetric_difference(shell).area < 0.01,
            "Room boundaries do not tile the fixed shell",
        )
    require(floor.geom_type == "Polygon", "Only one connected floor is supported")
    obstacles = [_rect(f) for f in fixtures] + [
        Polygon(c["polygon"]) for c in doc.get("columns", [])
    ]
    starts = []
    entry_lines = []
    for w in doc["walls"]:
        axis = LineString([w["a"], w["b"]])
        cursor = 0
        for o in sorted(
            (o for o in doc["openings"] if o["wall"] == w["id"]),
            key=lambda o: o["offset"],
        ):
            if (
                o.get("sill")
                or o.get("type", "door") not in ("door", "portal")
                or o["width"] < clearance
            ):
                continue
            cut = opening_line(w, o)
            if o["offset"] > cursor:
                obstacles.append(
                    substring(axis, cursor, o["offset"]).buffer(
                        w["thickness"] / 2, cap_style=2
                    )
                )
            cursor = o["offset"] + o["width"]
            if floor.exterior.buffer(0.001).covers(cut):
                entry_lines.append(cut)
                center = cut.centroid
                dx, dy = [(b - a) / axis.length for a, b in zip(w["a"], w["b"])]
                for sign in (-1, 1):
                    dist = clearance / 2 + w["thickness"] / 2 + 20
                    start = (center.x + sign * dy * dist, center.y - sign * dx * dist)
                    if floor.contains(Point(start)):
                        starts.append(((center.x, center.y), start))
        if cursor < axis.length:
            obstacles.append(
                substring(axis, cursor, axis.length).buffer(
                    w["thickness"] / 2, cap_style=2
                )
            )
    declared = [LineString([e["a"], e["b"]]) for e in doc.get("entrances", [])]
    if declared:
        require(
            len(declared) == len(entry_lines)
            and all(
                any(e.hausdorff_distance(line) < 0.001 for line in entry_lines)
                for e in declared
            ),
            "Entrance no longer matches its opening",
        )
    closed = union_all(obstacles)
    free = floor.buffer(-clearance / 2, join_style=2).difference(
        closed.buffer(clearance / 2, join_style=2)
    )
    valid = {
        p: q
        for q, p in starts
        if free.covers(Point(p))
        and LineString([q, p]).distance(closed) >= clearance / 2 - 0.001
    }
    return free, valid


def verify_plan(doc, fixtures, clearance_mm=None, grid_mm=100):
    """Recompute room fit, hard requirements and an actual entrance-to-seat route for each chair."""
    doc = normalize(doc)
    clearance = (
        clearance_mm if clearance_mm is not None else doc["brief"]["clearance_mm"]
    )
    require(
        positive(clearance) and positive(grid_mm),
        "Positive grid and clearance required",
    )
    require(len(doc["levels"]) == 1, "L2 checks one storey")
    sys.path.insert(0, str(HERE.parent / "modules/studio"))
    from geo import validate

    validate(doc)
    require(not doc.get("unresolved"), "Reconcile the source drawing before verifying")
    require(len({f["id"] for f in fixtures}) == len(fixtures), "Duplicate fixture id")
    require(
        {f["space_id"] for f in fixtures} <= {s["id"] for s in doc["spaces"]},
        "Unknown furniture room",
    )
    areas = measure(doc)
    require(
        all(c["status"] == "met" for c in areas["checks"]),
        "Area requirement unmet or unverified",
    )
    if doc.get("brief", {}).get("program"):
        require(
            clearance >= doc["brief"]["clearance_mm"],
            "Cannot lower agreed circulation width",
        )
        required = {s["id"]: s for s in doc["brief"]["program"]}
        require(set(required) == {s["id"] for s in doc["spaces"]}, "Program differs")
        for r in doc["spaces"]:
            k = r["id"]
            area = areas["rooms"][k]["net_m2"]
            require(
                area is not None and area >= required[k]["min_net_m2"], "Net area " + k
            )
            require(
                all(r[q] == required[k][q] for q in ("use", "seats")) and ("brief" not in doc.get("protected_fields",[]) or all(r.get(q)==v for q,v in required[k].items())),
                "Use or seats changed " + k,
            )
    for req in doc.get("requirements", []):
        if req.get("metric") == "total_seats":
            actual = sum(s["seats"] for s in doc["spaces"])
            require(
                {
                    "=": actual == req["value"],
                    ">=": actual >= req["value"],
                    "<=": actual <= req["value"],
                }.get(req.get("op")),
                "Seat brief",
            )
    local = {}
    for r in doc["spaces"]:
        result = verify_room(
            doc, r["id"], fixtures, clearance_mm=clearance, grid_mm=grid_mm
        )
        require(
            result["valid"],
            f"Room {r['id']}: " + str(result.get("issues") or result["diagnostics"]),
        )
        local[r["id"]] = result["diagnostics"]
    swing={}
    for door in doc["openings"]:
        if door.get("type","door")!="door":continue
        key=door["id"]
        sides=[room for room,result in local.items() if key in result["door_ids"]]
        available=[room for room in sides if key not in local[room]["blocked_swing_ids"]]
        target=door.get("swing_into")
        require(available and (target is None or target in available),"No clear door swing side "+key)
        swing[key]=dict(available=available,blocked=[k for k in sides if k not in available],specified=target)
    free, starts = clear_region(doc, fixtures, clearance)
    require(starts, "No clear exterior entrance")
    chairs = [f for f in fixtures if f["kind"].endswith("_chair")]
    targets = {f["id"]: list(_seat_access(f, free, clearance)) for f in chairs}
    paths, reason = _path_grid(free, list(starts), targets, grid_mm=grid_mm)
    require(
        paths is not None and len(paths) == len(chairs),
        "No continuous entrance route: " + reason,
    )
    for key, points in paths.items():
        require(free.covers(LineString(points)), "Route intersects obstruction: " + key)
        points.insert(0, list(starts[tuple(points[0])]))
    return dict(
        status="feasible",
        clearance_mm=clearance,
        grid_mm=grid_mm,
        paths=paths,
        local=local,
        door_swing=swing,
        areas=areas["rooms"],
    )


def solve_fixed(doc, *, methods=("rules", "cp-sat"), clearance_mm=800, time_limit=6):
    """Existing templates remain eligible under exactly the same independent check."""
    start = time.monotonic()
    reports = []
    for method in methods:
        fixtures = []
        rooms = {}
        status = "feasible"
        if method == "preset":
            import importlib.util

            spec = importlib.util.spec_from_file_location(
                "preset_interiors", HERE.parent / "modules/interiors/run.py"
            )
            preset = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(preset)
            for room in doc["spaces"]:
                if room["use"] == "meeting":
                    items = preset.make_meeting(room, "compact")
                else:
                    items = preset.make_office(room, "north_row")
                fixtures.extend(items)
        else:
            for room in doc["spaces"]:
                budget = (time_limit - (time.monotonic() - start)) / max(
                    1, len(methods) - len(reports)
                )
                if budget <= 0:
                    status = "timeout"
                    break
                result = solve_room(
                    doc,
                    room["id"],
                    method=method,
                    clearance_mm=clearance_mm,
                    time_limit=budget,
                )
                rooms[room["id"]] = dict(
                    status=result["status"], diagnostics=result["diagnostics"]
                )
                if result["status"] != "feasible":
                    status = result["status"]
                    break
                fixtures += result["fixtures"]
        report = dict(method=method, status=status, rooms=rooms)
        if status == "feasible":
            try:
                check = verify_plan(doc, fixtures, clearance_mm)
                report.update(fixtures=fixtures, paths=check["paths"])
            except ValueError as e:
                report.update(status="unknown", reason=str(e))
        reports.append(report)
    return reports


def divider_choices(brief,bounds):
    study=brief.get("divider_study")
    if study is not None:
        require(set(study)=={"axis","flipped","coordinates_mm","door_offsets_mm"} and
                study["axis"] in ("x","y") and type(study["flipped"]) is bool,"Invalid divider study")
        from spatial import finite
        for k in ("coordinates_mm","door_offsets_mm"):
            values=study[k]
            require(isinstance(values,list) and 1<=len(values)<=32 and all(finite(v) for v in values) and len(values)==len(set(values)),"Explicit finite unique values required for "+k)
        for offset in study["door_offsets_mm"]:
            for coord in study["coordinates_mm"]:
                yield study["axis"],study["flipped"],coord,[offset]
        return
    for ratio,orient,flip in itertools.product((0.37,0.43,0.32,0.49,0.27,0.55),("x","y"),(False,True)):
        dim=int(orient=="y")
        lo,hi=bounds[dim],bounds[dim+2]
        position=lo+round((hi-lo)*(1-ratio if flip else ratio)/50)*50
        other=bounds[3-dim]-bounds[1-dim]
        yield orient,flip,position,[round((other-brief["door_mm"])*p/50)*50 for p in (.25,.66,.50,.82)]


def partitions(doc):
    """Enumerate two-room orthogonal subdivisions of a fixed, unpartitioned shell."""
    shell = polygon(doc["shell"], "/shell")
    require(
        shell.equals(box(*shell.bounds)) and not doc.get("holes"),
        "Requires one rectangular shell without voids",
    )
    require(
        len(doc["levels"]) == 1 and len(doc["entrances"]) == 1,
        "Requires a single level with one fixed entrance",
    )
    require(
        not any(doc[k] for k in ("walls", "spaces", "openings")),
        "Use fit on a partitioned drawing",
    )
    b = doc["brief"]
    program = b["program"]
    require(
        len(program) == 2 and len({s["id"] for s in program}) == 2,
        "Two distinct room requests required",
    )
    require(
        all(
            r.get("use") in ("meeting", "office")
            and type(r.get("seats")) == int
            and r["seats"] >= 1
            and positive(r["min_net_m2"])
            for r in program
        ),
        "Room type, seat count and net minimum required",
    )
    require(
        all(
            positive(b[q])
            for q in (
                "wall_mm",
                "partition_mm",
                "door_mm",
                "door_height_mm",
                "clearance_mm",
            )
        ),
        "Wall, door and circulation dimensions required",
    )
    require(
        b["door_mm"] >= b["clearance_mm"] and b["door_height_mm"] <= doc["height"],
        "Door dimensions conflict",
    )
    require(
        doc.get("column_inventory_complete") is True and not doc.get("unresolved"),
        "Unconfirmed survey",
    )
    x0, y0, x1, y1 = shell.bounds
    corners = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    outer = [
        dict(
            id="EXT-" + name,
            a=a,
            b=end,
            thickness=b["wall_mm"],
            locked=True,
            material="existing",
        )
        for a, end, name in zip(corners, corners[1:] + corners[:1], "SENW")
    ]
    entrance = doc["entrances"][0]
    entry = LineString([entrance["a"], entrance["b"]])
    require(entry.length >= b["clearance_mm"], "Entry too narrow")
    host = next((w for w in outer if LineString([w["a"], w["b"]]).covers(entry)), None)
    require(host, "Entrance needs a single exterior edge")
    axis = LineString([host["a"], host["b"]])
    door = dict(
        id="DOOR-ENTRY",
        wall=host["id"],
        width=entry.length,
        height=b["door_height_mm"],
        locked=True,
        offset=min(axis.project(Point(c)) for c in entry.coords),
    )
    pillars = union_all([Polygon(c["polygon"]) for c in doc["columns"]])
    for orient,flip,position,offsets in divider_choices(b,shell.bounds):
        dim = 0 if orient == "x" else 1
        lo, hi = (x0, x1) if dim == 0 else (y0, y1)
        if position <= lo or position >= hi:
            continue
        if dim == 0:
            start, end = [position, y0], [position, y1]
            rectangles = [(x0, y0, position, y1), (position, y0, x1, y1)]
        else:
            start, end = [x0, position], [x1, position]
            rectangles = [(x0, y0, x1, position), (x0, position, x1, y1)]
        divider = LineString([start, end])
        if divider.distance(entry) < b["partition_mm"] / 2 + 50:
            continue
        if not pillars.is_empty and divider.distance(pillars) < b["partition_mm"] / 2:
            continue
        candidate = copy.deepcopy(doc)
        candidate["walls"] = outer + [
            dict(
                id="P",
                a=start,
                b=end,
                material="partition",
                thickness=b["partition_mm"],
            )
        ]
        candidate["spaces"] = []
        for room, bounds in zip(program, rectangles[::-1] if flip else rectangles):
            x, y, u, v = bounds
            candidate["spaces"].append(
                dict(room, basis="axis", polygon=[[x, y], [u, y], [u, v], [x, v]])
            )
        for opt in program:
            candidate.setdefault("requirements", []).append(
                dict(
                    id="NET-" + opt["id"],
                    metric="net_area_m2:" + opt["id"],
                    op=">=",
                    value=opt["min_net_m2"],
                    text=opt["name"] + "最低净面积",
                    source="brief.program",
                    locator=opt["id"] + " / min_net_m2",
                )
            )
        candidate["openings"] = [door]
        area = measure(candidate)
        if any(q["status"] != "met" for q in area["checks"]):
            continue
        for offset in offsets:
            width = b["door_mm"]
            if offset < 200 or offset + width > divider.length - 200:
                continue
            internal = dict(
                id="DOOR-P",
                wall="P",
                offset=offset,
                width=width,
                height=b["door_height_mm"],
            )
            hole = opening_line(candidate["walls"][-1], internal)
            if not pillars.is_empty and hole.distance(pillars) < b["clearance_mm"] / 2:
                continue
            result = copy.deepcopy(candidate)
            result["openings"] = [door, internal]
            check_fixed(doc, result)
            yield (orient, flip, position, offset, result)


def plan(source, *, count=3, time_limit=15, methods=("rules", "cp-sat")):
    start = time.monotonic()
    candidates = []
    trials = []

    def report(status, reason=None):
        return dict(
            status=status,
            reason=reason,
            candidates=candidates,
            trials=trials,
            elapsed_s=round(time.monotonic() - start, 3),
            domain="two rooms, rectangular orthogonal shell, sampled walls and doors",
        )

    try:
        doc = normalize(source)
        stream = partitions(doc)
        require(
            len(doc["brief"]["program"]) == 2
            and all(positive(s["min_net_m2"]) for s in doc["brief"]["program"]),
            "Two valid room requirements required",
        )
        if (
            sum(s["min_net_m2"] for s in doc["brief"]["program"])
            > polygon(doc["shell"], "/shell").area / 1e6
        ):
            return report(
                "infeasible", "Net minimum sum exceeds the entire gross shell"
            )
        seen = set()
        if time_limit <= 0:
            return report("timeout", "No time budget")
        for orient, flip, position, offset, proposal in stream:
            organization = (orient, flip, position, offset) if "divider_study" in doc["brief"] else (orient, flip)
            if organization in seen:
                continue
            remaining = time_limit - (time.monotonic() - start)
            if remaining <= 0:
                return report(
                    "feasible" if candidates else "timeout", "time budget reached"
                )
            clearance = doc["brief"]["clearance_mm"]
            results = solve_fixed(
                proposal,
                methods=methods,
                clearance_mm=clearance,
                time_limit=min(remaining, 1.5),
            )
            trials.append(
                dict(
                    axis=orient,
                    flipped=flip,
                    coordinate=position,
                    offset=offset,
                    solvers=[
                        dict(
                            method=r["method"],
                            status=r["status"],
                            reason=r.get("reason"),
                        )
                        for r in results
                    ],
                )
            )
            choices = [r for r in results if r["status"] == "feasible"]
            if not choices:
                continue

            def distance(r):
                return sum(LineString(p).length for p in r["paths"].values())

            best = min(choices, key=distance)
            proposal["layout_solution"] = dict(
                method=best["method"], fixtures=best["fixtures"], clearance_mm=clearance
            )
            proposal["organization"] = dict(axis=orient, flipped=flip)
            candidate = verify_plan(proposal, best["fixtures"])
            candidate.update(
                id=f"V{len(candidates) + 1}",
                project=proposal,
                method=best["method"],
                trial=len(trials) - 1,
            )
            candidates.append(candidate)
            seen.add(organization)
            if len(candidates) >= count:
                break
        if candidates:
            return report("feasible")
        if trials and all(
            any(s["status"] == "timeout" for s in t["solvers"]) for t in trials
        ):
            return report("timeout", "No fully explored candidate")
        return report("unknown", "Sampled domain exhausted")
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        return report("insufficient_data", str(exc))


def save_plan(source, out, result):
    require(not out.exists(), "Choose a new output directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        folder = Path(tmp) / "proposal"
        folder.mkdir()
        save(folder / "source.json", source)
        for v in result["candidates"]:
            check_fixed(source, v["project"])
            path = folder / (v["id"] + ".json")
            save(path, v["project"])
            verify_plan(load(path), v["project"]["layout_solution"]["fixtures"])
        save(folder / "plans.json", result)
        folder.rename(out)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("fit", "plan", "verify"))
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path, nargs="?")
    p.add_argument("--count", type=int, default=3, choices=(1, 2, 3, 4))
    p.add_argument("--seconds", type=float, default=15)
    p.add_argument("--clearance", type=float)
    p.add_argument("--method", choices=("rules", "cp-sat", "both"), default="both")
    p.add_argument("--state", type=Path)
    a = p.parse_args()
    doc = load(a.source)
    methods = ("rules", "cp-sat") if a.method == "both" else (a.method,)
    state = locate(a.state, a.source, a.output)
    if a.action == "verify":
        result = verify_plan(
            doc,
            doc["layout_solution"]["fixtures"],
            doc["layout_solution"]["clearance_mm"],
        )
    elif a.action == "fit":
        fits = solve_fixed(
            doc,
            methods=("preset", *methods),
            time_limit=a.seconds,
            clearance_mm=a.clearance or 800,
        )
        result = dict(
            status="feasible"
            if any(q["status"] == "feasible" for q in fits)
            else fits[-1]["status"],
            comparisons=fits,
        )
    else:
        require(a.output, "plan requires a new output directory")
        if state:
            check = load(state)
            check_home(check, state)
            require(
                not check.get("local_recheck")
                and not blocked(check, "design")
                and not drift(check)
                and check["tasks"]["design"]["status"] == "running",
                "Start the design task first",
            )
        original = snapshot(a.source)
        result = plan(doc, count=a.count, time_limit=a.seconds, methods=methods)
        if state:
            with guard(state):
                require(
                    load(state) == check
                    and not drift(check)
                    and original == snapshot(a.source),
                    "Plan inputs changed",
                )
                save_plan(doc, a.output, result)
        else:
            require(original == snapshot(a.source), "Source changed")
            save_plan(doc, a.output, result)
        result = dict(
            status=result["status"],
            reason=result["reason"],
            candidates=[c["id"] for c in result["candidates"]],
            trials=len(result["trials"]),
            elapsed_s=result["elapsed_s"],
            directory=str(a.output),
        )
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError) as exc:
        sys.exit("BLOCKED " + str(exc))
