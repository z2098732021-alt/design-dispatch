"""Create comparable, evidence-linked design studies. No approval or project change is inferred."""

from __future__ import annotations

import argparse
import json
from contextlib import nullcontext
from pathlib import Path
import random
import sys
import tempfile

from shapely import LineString, Polygon, union_all

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from planning import opening_line, verify_plan
from layout import _rect
from spatial import check_fixed, digest, load, normalize, require, save
from review_policy import blocked, guard, locate, check_home, drift, snapshot


def evidence(source):
    b = source["brief"]
    require(b.get("site") and b.get("intent"), "Site and intent required")
    require(
        b.get("north") == [0, 1] and b.get("daylight") == "north",
        "Confirm north (+Y) and a northern daylight edge",
    )
    refs = b.get("references") or []
    require(
        all(r.get("title") and r.get("observation") for r in refs)
        and {"visitor_distance", "north_frontage"}
        <= {r.get("criterion") for r in refs},
        "Provide observations on visitor route and north frontage",
    )
    require(
        sorted(x["use"] for x in b["program"]) == ["meeting", "office"],
        "One meeting and one office room required",
    )
    return b


def walls_with_cuts(d):
    for w in d["walls"]:
        axis = LineString([w["a"], w["b"]])
        for o in d["openings"]:
            if o["wall"] == w["id"]:
                axis = axis.difference(opening_line(w, o))
        for part in getattr(axis, "geoms", [axis]):
            if part.length:
                yield w, part


def finish(room):
    code = room["floor"]
    return dict(
        code=code,
        surface={
            "oak": "哑光浅橡木，沿桌长边铺设，入口加耐磨保护",
            "carpet": "低绒方块毯，沿工位模数排缝，磨损处单片更换",
        }.get(code, str(code) + "，先核样板再定铺法"),
        check="与相邻地面齐平收口，核对燃烧性能、维护及色样",
    )


def concept(source, project):
    b = evidence(source)
    d = normalize(project)
    base = normalize(source)
    check_fixed(base, d)
    for k in (
        "brief",
        "revision",
        "column_inventory_complete",
        "columns",
        "entrances",
        "style",
        "rates",
        "price_basis",
        "currency",
    ):
        require(d.get(k) == base.get(k), "Inconsistent input " + k)
    for q in base.get("requirements", []):
        require(q in d.get("requirements", []), "Requirement removed")
    require(
        len(d["walls"]) == 5 and len(d["openings"]) == 2 and len(d["entrances"]) == 1,
        "Expected L2 wall and door set",
    )
    shells = Polygon(d["shell"])
    fixed = [w for w in d["walls"] if w.get("locked")]
    require(
        len(fixed) == 4
        and all(w["thickness"] == b["wall_mm"] for w in fixed)
        and union_all([LineString([w["a"], w["b"]]) for w in fixed]).equals(
            shells.exterior
        ),
        "Exterior differs from surveyed shell",
    )
    part = next(w for w in d["walls"] if not w.get("locked"))
    require(part["thickness"] == b["partition_mm"], "Partition thickness changed")
    for o in d["openings"]:
        require(
            o["height"] == b["door_height_mm"]
            and (o["wall"] != part["id"] or o["width"] == b["door_mm"]),
            "Opening differs from brief",
        )
    rooms = {r["use"]: r for r in d["spaces"]}
    for r in b["program"]:
        require(
            all(rooms[r["use"]].get(k) == v for k, v in r.items()),
            "Room program changed",
        )
    meet, work = [Polygon(rooms[u]["polygon"]) for u in ("meeting", "office")]
    require(
        meet.intersection(work).equals(LineString([part["a"], part["b"]])),
        "Partition is not shared",
    )
    require(
        all(
            r.get("basis") == "axis" and "inside" not in r and not r.get("holes")
            for r in rooms.values()
        ),
        "Only measured L2 axis geometry is supported",
    )
    fixtures = d["layout_solution"]["fixtures"]
    report = verify_plan(d, fixtures)
    routes = report["paths"]
    clearance = report["clearance_mm"]

    def group(kind):
        return {
            f["id"]: LineString(routes[f["id"]]) for f in fixtures if f["kind"] == kind
        }

    visitors = group("meeting_chair")
    staff = group("task_chair")
    require(visitors and staff, "Verified visitor and staff routes required")
    x0, y0, x1, y1 = shells.bounds
    north = LineString([(x0, y1), (x1, y1)])
    entry = d["entrances"][0]
    gate = LineString([entry["a"], entry["b"]])
    available = north.intersection(work).difference(gate)
    if d.get("survey_faces"):
        x,y,u,v=Polygon(d["survey_faces"]["shell"]).bounds
        available=available.intersection(LineString([(x,y1),(u,y1)]))
    segments = [
        list(p.coords) for p in getattr(available, "geoms", [available]) if p.length > 0
    ]
    edge = max((LineString(p).length for p in segments), default=0)
    dx, dy = meet.centroid.x - work.centroid.x, meet.centroid.y - work.centroid.y
    side = (
        ("东" if dx > 0 else "西") if abs(dx) > abs(dy) else ("北" if dy > 0 else "南")
    )
    direct = meet.boundary.distance(gate.centroid) < 0.001
    key = max(visitors, key=lambda k: visitors[k].length)
    employee = max(staff, key=lambda k: staff[k].length)
    longroute = visitors[key]
    cross = longroute.intersection(work).length
    shared = longroute.intersection(
        union_all(list(staff.values())).buffer(clearance / 2)
    ).length
    traverse = max(r.intersection(meet).length for r in staff.values())

    def m(mm):
        return round(mm / 1000, 3)

    metrics = dict(
        visitor_m=m(longroute.length),
        staff_m=m(staff[employee].length),
        visitor_in_office_m=m(cross),
        staff_in_meeting_m=m(traverse),
        visitor_near_staff_routes_m=m(shared),
        office_north_continuous_m=m(edge),
        clearance_mm=clearance,
        doors_mm=[o["width"] for o in d["openings"]],
        seats=len(routes),
    )
    decision = (
        "进门先到访谈区，来访者不必绕过办公桌。"
        if direct
        else "访谈区退到入口另一侧，来访者需经过办公区。"
    )
    issue = (
        f"员工到工位最多穿行访谈区 {m(traverse):.2f} m，开会时要另核私密性。"
        if direct
        else f"最远访客路线有 {m(cross):.2f} m 位于办公区，要核工位干扰。"
    )
    form = (
        (
            "沿南侧入口预留独立员工通道，调整隔墙前须重验净面积。"
            if side == "南" and gate.centroid.y == y0
            else "用内门旁的吸声实墙遮挡视线，门口保留无高差过渡。"
        )
        if direct
        else "以连续低柜界定访客边界，桌后留出候行带。新增柜体须重新验算通路。"
    )
    lights = []

    def place(layer, p, z, kelvin, aim):
        lights.append(
            dict(
                layer=layer,
                xyz_mm=[round(p.x, 1), round(p.y, 1), z],
                kelvin=kelvin,
                aim=aim,
            )
        )

    z = d["height"] - 150
    require(
        z > max(o["height"] for o in d["openings"]),
        "Confirm ceiling and fixture clearance",
    )
    for r in (meet, work):
        floor = r.difference(union_all([Polygon(c["polygon"]) for c in d["columns"]]))
        place(
            "ambient", floor.representative_point(), z, 3500, "漫射基础光，按两室分控"
        )
    for f in fixtures:
        if f["kind"] in ("work_desk", "meeting_table"):
            table = f["kind"] == "meeting_table"
            place(
                "task",
                _rect(f).centroid,
                z - 100,
                3000 if table else 4000,
                "桌面柔光，核对屏幕反射"
                if not table
                else "桌面与人脸柔光，核对视频眩光",
            )
    inner = next((o for o in d["openings"] if o["wall"] == part["id"]), None)
    require(inner, "Missing internal door")
    portal = opening_line(part, inner).centroid
    guide = LineString([portal, meet.centroid]).interpolate(
        min(450, portal.distance(meet.centroid) / 2)
    )
    require(
        all(not Polygon(c["polygon"]).covers(guide) for c in d["columns"]),
        "Review light at column",
    )
    place("accent", guide, z, 3000, "洗亮门侧饰面，引导转向")
    return dict(
        revision=d["revision"],
        project_sha256=digest(project),
        organization=side + "侧访谈",
        concept=("入门会客" if direct else "内向会客"),
        strategy=decision,
        form=form,
        tradeoff=issue,
        metrics=metrics,
        areas={u: report["areas"][r["id"]]["net_m2"] for u, r in rooms.items()},
        rooms=rooms,
        finishes={u: finish(r) for u, r in rooms.items()},
        lights=lights,
        key_routes=dict(
            visitor=list(longroute.coords), staff=list(staff[employee].coords)
        ),
        routes=routes,
        route_ids=[key, employee],
        frontage=segments,
    )


def compare(source, candidates, seed=None):
    require(2 <= len(candidates) <= 4, "Compare two to four alternatives")
    order = list(candidates)
    if seed is not None:
        random.Random(seed).shuffle(order)
    results = {}
    seen = set()
    for label, item in zip("ABCD", order):
        row = concept(source, item["project"])
        if "divider_study" in source.get("brief",{}):
            wall=next(w for w in item["project"]["walls"] if w["id"]=="P")
            opening=next(o for o in item["project"]["openings"] if o["wall"]=="P")
            dim=int(wall["a"][1]==wall["b"][1])
            row["organization"]+=f" · {'XY'[dim]} {wall['a'][dim]:g} · 门偏距 {opening['offset']:g}"
        require(row["organization"] not in seen, "Duplicate organization")
        seen.add(row["organization"])
        results[label] = dict(row, source_id=item["id"])
    require(
        len({r["source_id"] for r in results.values()}) == len(results),
        "Duplicate source ID",
    )
    return results, order


def render(folder, out, seed=None, state=None):
    from concept_board import board

    folder = Path(folder)
    out = Path(out)
    require(not out.exists(), "New output folder required")
    paths = [folder / "source.json", folder / "plans.json"]
    state = locate(state, folder, out)
    if state:
        current = load(state)
        check_home(current, state)
        require(
            not current.get("local_recheck")
            and not drift(current)
            and not blocked(current, "design")
            and current["tasks"]["design"]["status"] == "running",
            "Start design after clearing reviews",
        )
    stamps = [snapshot(p) for p in paths]
    source, report = map(load, paths)
    choices = report["candidates"]
    for v in choices:
        require(v["id"] in ("V1", "V2", "V3", "V4"), "Invalid candidate ID")
        path = folder / (v["id"] + ".json")
        require(path.resolve().parent == folder.resolve(), "Candidate outside study")
        paths.append(path)
        stamps.append(snapshot(path))
        require(
            digest(load(path)) == digest(v["project"]),
            "Candidate changed since planning",
        )
    rows, order = compare(source, choices, seed)
    html = board(source, rows, [item["project"] for item in order], seed is not None)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        draft = Path(tmp) / "study"
        draft.mkdir()
        (draft / "review.html").write_text(html, encoding="utf8")
        save(
            draft / "trace.json",
            dict(source_sha256=digest(source), alternatives=rows, approved=False),
        )
        with guard(state) if state else nullcontext():
            require(
                stamps == [snapshot(p) for p in paths],
                "Study changed during review export",
            )
            if state:
                require(current == load(state) and not drift(current), "Review changed")
            draft.rename(out)
    return out / "review.html"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plans", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--blind", type=int, metavar="SEED")
    parser.add_argument("--state", type=Path)
    a = parser.parse_args()
    try:
        print(render(a.plans, a.output, a.blind, a.state))
    except (ValueError, KeyError, OSError, TypeError, StopIteration) as exc:
        sys.exit("BLOCKED " + str(exc))
