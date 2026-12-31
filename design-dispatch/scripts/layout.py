"""Conservative, local office and meeting-room test fit (coordinates in mm).

`infeasible` is only a proof about the finite candidate domain described in
diagnostics.  Path checks are independent of the search engine.
"""

from __future__ import annotations

import math
import time
from collections import deque

from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union
from ortools.sat.python import cp_model


def _shape(space):
    p = space.get("polygon")
    if isinstance(p, dict):
        outer, holes = p.get("outer") or p.get("shell"), p.get("holes", [])
    else:
        outer, holes = p, space.get("holes", [])
    if not outer or len(outer) < 3:
        raise ValueError("space polygon needs at least three points")
    poly = Polygon(outer, holes)
    if not poly.is_valid or poly.area <= 0:
        raise ValueError("invalid space polygon or holes")
    return poly


def _rect(f):
    return box(
        f["x_mm"], f["y_mm"], f["x_mm"] + f["width_mm"], f["y_mm"] + f["depth_mm"]
    )


def _fixture(space_id, kind, n, x, y, w, h, facing):
    return {
        "id": f"{space_id}-{kind}-{n}",
        "space_id": space_id,
        "kind": kind,
        "x_mm": int(round(x)),
        "y_mm": int(round(y)),
        "width_mm": int(w),
        "depth_mm": int(h),
        "facing": facing,
        "source": "generic design assumption; verify selected product",
    }


def _columns(doc, space):
    result = []
    for c in [*doc.get("columns", []), *space.get("columns", [])]:
        if "bbox" in c:
            b = c["bbox"]
            if isinstance(b, dict):
                b = b.get("localMm") or b.get("local_mm")
            if b and len(b) == 2:
                result.append(box(*b[0], *b[1]))
                continue
        if "polygon" in c:
            result.append(Polygon(c["polygon"]))
            continue
        x = c.get("x_mm", c.get("x"))
        y = c.get("y_mm", c.get("y"))
        w = c.get("width_mm", c.get("w"))
        h = c.get("depth_mm", c.get("h"))
        if None not in (x, y, w, h):
            result.append(box(x, y, x + w, y + h))
    return result


def _interior_walls(doc, poly):
    """Treat wall lengths inside a room as solid, except explicit openings."""
    result = []
    for w in doc.get("walls", []):
        try:
            a, b = w["a"], w["b"]
            length = math.dist(a, b)
            thickness = float(w.get("thickness", 100))
            if length <= 0 or thickness <= 0:
                continue
            cuts = [(0.0, length)]
            intervals = sorted(
                (float(o["offset"]), float(o["offset"]) + float(o["width"]))
                for o in doc.get("openings", [])
                if o.get("wall") == w.get("id")
            )
            for lo, hi in intervals:
                cuts = [
                    part
                    for left, right in cuts
                    for part in (
                        ([(left, min(lo, right))] if lo > left else [])
                        + ([(max(hi, left), right)] if hi < right else [])
                    )
                    if part[1] > part[0] + 1
                ]
            for lo, hi in cuts:
                u0 = lo / length
                u1 = hi / length
                seg = LineString(
                    [
                        (a[0] + (b[0] - a[0]) * u0, a[1] + (b[1] - a[1]) * u0),
                        (a[0] + (b[0] - a[0]) * u1, a[1] + (b[1] - a[1]) * u1),
                    ]
                )
                # Boundary walls are already handled by the room inset.
                inside = seg.intersection(poly.buffer(-1))
                if not inside.is_empty and inside.length > 2:
                    result.append(
                        inside.buffer(thickness / 2, cap_style=2, join_style=2)
                    )
        except (KeyError, TypeError, ValueError):
            continue
    return result


def _door_data(doc, poly, clearance):
    walls = {w.get("id"): w for w in doc.get("walls", [])}
    doors, errors = [], []
    for op in doc.get("openings", []):
        if op.get("type", "door") not in ("door", "portal") or op.get("sill", 0):
            continue
        w = walls.get(op.get("wall"))
        if w is None:
            continue
        try:
            a, b = w["a"], w["b"]
            v = (b[0] - a[0], b[1] - a[1])
            length = math.hypot(*v)
            off, width = float(op["offset"]), float(op["width"])
            if length <= 0 or off < 0 or width <= 0 or off + width > length + 1:
                errors.append(f"invalid opening {op.get('id')}")
                continue
            u = (v[0] / length, v[1] / length)
            c = (a[0] + u[0] * (off + width / 2), a[1] + u[1] * (off + width / 2))
            if poly.boundary.distance(Point(c)) > max(
                1, float(w.get("thickness", 0)) / 2 + 1
            ):
                continue
            if width + 1 < clearance:
                errors.append(f"opening {op.get('id')} narrower than clearance")
                continue
            normal = (-u[1], u[0])
            depth = max(width, clearance, 900)
            for sign in (-1, 1):
                n = (normal[0] * sign, normal[1] * sign)
                start = (
                    c[0]
                    + n[0] * (clearance / 2 + float(w.get("thickness", 0)) / 2 + 20),
                    c[1]
                    + n[1] * (clearance / 2 + float(w.get("thickness", 0)) / 2 + 20),
                )
                if not poly.contains(Point(start)):
                    continue
                # Full-width, conservative door approach, clipped to this room.
                p0 = (a[0] + u[0] * off, a[1] + u[1] * off)
                p1 = (a[0] + u[0] * (off + width), a[1] + u[1] * (off + width))
                apron = Polygon(
                    [
                        p0,
                        p1,
                        (p1[0] + n[0] * depth, p1[1] + n[1] * depth),
                        (p0[0] + n[0] * depth, p0[1] + n[1] * depth),
                    ]
                ).intersection(poly)
                doors.append(
                    {
                        "id": op.get("id", "door"),
                        "start": start,
                        "apron": apron,
                        "width_mm": width,
                    }
                )
        except (KeyError, TypeError, ValueError):
            errors.append(f"invalid opening {op.get('id')}")
    return doors, errors


def _context(doc, space_id, clearance):
    if doc.get("units") != "mm":
        raise ValueError("requires units=mm")
    space = next((s for s in doc.get("spaces", []) if s.get("id") == space_id), None)
    if space is None:
        raise ValueError(f"space {space_id!r} missing")
    poly = _shape(space)
    seats = space.get("seats")
    if not isinstance(seats, int) or seats < 0:
        raise ValueError("nonnegative integer seats required")
    use = str(space.get("use", "")).lower()
    if use in ("meeting", "conference", "会谈", "会议"):
        kind = "meeting"
    elif use in ("office", "work", "工作", "办公"):
        kind = "office"
    else:
        raise ValueError("supported use: meeting or office")
    if not math.isfinite(clearance) or clearance <= 0:
        raise ValueError("positive clearance required")
    first = (doc.get("levels") or [{"id": "L1"}])[0]["id"]
    level = space.get("level", first)
    walls = [w for w in doc.get("walls", []) if w.get("level", first) == level]
    local = dict(
        doc,
        walls=walls,
        columns=[c for c in doc.get("columns", []) if c.get("level", first) == level],
    )
    doors, errors = _door_data(local, poly, clearance)
    columns = _columns(local, space) + _interior_walls(local, poly)
    if space.get("inside"):
        poly = poly.intersection(Polygon(space["inside"]))
    elif space.get("basis", doc.get("area_basis", "axis")) == "axis":
        for wall in walls:
            edge = LineString([wall["a"], wall["b"]])
            if edge.intersection(poly.boundary).length > 0:
                poly = poly.difference(edge.buffer(wall["thickness"] / 2, cap_style=2))
    if space.get("finish_mm", 0):
        poly = poly.buffer(-space["finish_mm"], join_style=2)
    if poly.is_empty:
        raise ValueError("empty usable room")
    return space, poly, seats, kind, columns, doors, errors


def _seat_access(chair, free, clearance):
    r = _rect(chair)
    cx, cy = r.centroid.x, r.centroid.y
    d = clearance / 2 + 30
    for x, y in (
        (r.bounds[0] - d, cy),
        (r.bounds[2] + d, cy),
        (cx, r.bounds[1] - d),
        (cx, r.bounds[3] + d),
    ):
        if free.covers(Point(x, y)):
            yield (x, y)


def _path_grid(free, starts, targets, *, grid_mm=100, max_cells=120000):
    """Return line-validated polylines, or None. A grid miss is never a proof."""
    if free.is_empty or grid_mm <= 0:
        return None, "empty_free_space"
    x0, y0, x1, y1 = free.bounds
    nx = math.ceil((x1 - x0) / grid_mm)
    ny = math.ceil((y1 - y0) / grid_mm)
    if nx * ny > max_cells:
        return None, "grid_limit"
    if nx <= 0 or ny <= 0:
        return None, "empty_free_space"
    from shapely import prepare

    prepare(free)
    cells = set()
    for i in range(nx):
        x = x0 + (i + 0.5) * grid_mm
        for j in range(ny):
            y = y0 + (j + 0.5) * grid_mm
            if free.covers(Point(x, y)):
                cells.add((i, j))

    def attach(point):
        i = int((point[0] - x0) / grid_mm)
        j = int((point[1] - y0) / grid_mm)
        out = []
        for ii in range(max(0, i - 2), min(nx, i + 3)):
            for jj in range(max(0, j - 2), min(ny, j + 3)):
                q = (x0 + (ii + 0.5) * grid_mm, y0 + (jj + 0.5) * grid_mm)
                if (ii, jj) in cells and free.covers(LineString([point, q])):
                    out.append((math.dist(point, q), (ii, jj)))
        return [v for _, v in sorted(out)[:5]]

    seed = {}
    for s in starts:
        if not free.covers(Point(s)):
            continue
        for cell in attach(s):
            seed.setdefault(cell, s)
    if not seed:
        return None, "no_door_center"
    prev = {c: None for c in seed}
    q = deque(seed)
    while q:
        i, j = q.popleft()
        for nxt in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
            if nxt in cells and nxt not in prev:
                a = (x0 + (i + 0.5) * grid_mm, y0 + (j + 0.5) * grid_mm)
                b = (x0 + (nxt[0] + 0.5) * grid_mm, y0 + (nxt[1] + 0.5) * grid_mm)
                if free.covers(LineString([a, b])):
                    prev[nxt] = (i, j)
                    q.append(nxt)
    paths = {}
    for key, points in targets.items():
        hit = None
        for p in points:
            for cell in attach(p):
                if cell in prev:
                    hit = (p, cell)
                    break
            if hit:
                break
        if not hit:
            return None, f"seat_unreachable:{key}"
        target, cell = hit
        nodes = []
        cur = cell
        while cur is not None:
            nodes.append((x0 + (cur[0] + 0.5) * grid_mm, y0 + (cur[1] + 0.5) * grid_mm))
            cur = prev[cur]
        nodes.reverse()
        # Walk back to the actual seed for this target.
        root = cell
        while prev[root] is not None:
            root = prev[root]
        source = seed[root]
        points_out = [source, *nodes, target]
        compact = [points_out[0]]
        for p in points_out[1:]:
            if p != compact[-1]:
                compact.append(p)
        straight = [compact[0]]
        i = 0
        while i < len(compact) - 1:
            j = len(compact) - 1
            while j > i + 1 and not free.covers(LineString([compact[i], compact[j]])):
                j -= 1
            straight.append(compact[j])
            i = j
        paths[key] = [list(p) for p in straight]
    return paths, "ok"


def verify_room(doc, space_id, fixtures, *, clearance_mm=800, grid_mm=100):
    """Recompute geometry, collisions, door access and each seat path from scratch."""
    issues = []
    diagnostics = {"clearance_mm": clearance_mm, "grid_mm": grid_mm}
    try:
        space, poly, seats, kind, columns, doors, errors = _context(
            doc, space_id, clearance_mm
        )
    except ValueError as e:
        return {
            "status": "insufficient_data",
            "valid": False,
            "paths": {},
            "diagnostics": {"reason": str(e)},
            "issues": [],
        }
    if errors:
        diagnostics["opening_warnings"] = errors
    restricted = [door["id"] for door in doors if any(door["apron"].intersection(c).area>1 for c in columns)]
    diagnostics["blocked_swing_ids"] = restricted
    for op in doc.get("openings", []):
        if op.get("swing_into")==space_id and op["id"] in restricted:
            issues.append("column_in_door_approach:"+op["id"])
    if not doors:
        return {
            "status": "insufficient_data",
            "valid": False,
            "paths": {},
            "diagnostics": {
                **diagnostics,
                "reason": "no valid accessible door for room",
            },
            "issues": [],
        }
    own = [f for f in fixtures if f.get("space_id") == space_id]
    if len({f.get("id") for f in own}) != len(own) or any(not f.get("id") for f in own):
        issues.append("fixture_id")
    chairs = [f for f in own if f.get("kind") in ("meeting_chair", "task_chair")]
    expected = "meeting_chair" if kind == "meeting" else "task_chair"
    if len(chairs) != seats or any(f.get("kind") != expected for f in chairs):
        issues.append("seat_count_or_type")
    if kind == "meeting" and sum(f.get("kind") == "meeting_table" for f in own) != (
        1 if seats else 0
    ):
        issues.append("meeting_table_count")
    if kind == "office" and sum(f.get("kind") == "work_desk" for f in own) != seats:
        issues.append("desk_count")
    rects = []
    for f in own:
        try:
            r = _rect(f)
            if (
                f["width_mm"] <= 0
                or f["depth_mm"] <= 0
                or r.area <= 0
                or not poly.covers(r)
            ):
                issues.append(f"outside:{f.get('id')}")
            if any(r.intersection(c).area > 1 for c in columns):
                issues.append(f"column:{f.get('id')}")
            if any(r.intersection(d["apron"]).area > 1 for d in doors):
                issues.append(f"door_approach:{f.get('id')}")
            for g, s in rects:
                if r.intersection(s).area > 1:
                    issues.append(f"collision:{f.get('id')}:{g.get('id')}")
            rects.append((f, r))
        except (KeyError, TypeError, ValueError):
            issues.append(f"bad_fixture:{f.get('id')}")
    if issues:
        return {
            "status": "invalid",
            "valid": False,
            "paths": {},
            "diagnostics": diagnostics,
            "issues": issues,
        }
    free = poly.buffer(-clearance_mm / 2, join_style=2)
    obstacles = unary_union([*columns, *[r for _, r in rects]])
    if not obstacles.is_empty:
        free = free.difference(obstacles.buffer(clearance_mm / 2, join_style=2))
    targets = {c["id"]: list(_seat_access(c, free, clearance_mm)) for c in chairs}
    if any(not x for x in targets.values()):
        return {
            "status": "invalid",
            "valid": False,
            "paths": {},
            "diagnostics": {**diagnostics, "reason": "no chair access point"},
            "issues": ["seat_access"],
        }
    paths, reason = _path_grid(
        free, [d["start"] for d in doors], targets, grid_mm=grid_mm
    )
    if paths is None:
        return {
            "status": "unknown" if reason == "grid_limit" else "invalid",
            "valid": False,
            "paths": {},
            "diagnostics": {**diagnostics, "reason": reason},
            "issues": [reason],
        }
    diagnostics["door_ids"] = [d["id"] for d in doors]
    diagnostics["navigable_area_m2"] = round(free.area / 1e6, 3)
    return {
        "status": "feasible",
        "valid": True,
        "paths": paths,
        "diagnostics": diagnostics,
        "issues": [],
    }


def _candidate_ok(fixtures, poly, columns, doors):
    rs = [_rect(f) for f in fixtures]
    return all(
        poly.covers(r)
        and all(r.intersection(c).area <= 1 for c in columns)
        and all(r.intersection(d["apron"]).area <= 1 for d in doors)
        for r in rs
    ) and all(
        rs[i].intersection(rs[j]).area <= 1
        for i in range(len(rs))
        for j in range(i + 1, len(rs))
    )


def _meeting_candidates(space, poly, seats, columns, doors, step):
    if seats > 6:
        return []
    sid = space["id"]
    x0, y0, x1, y1 = poly.bounds
    # Local table and chairs are one assembly. Placement and rotation vary.
    templates = []
    for angle in (0, 90):
        tw, th = (1200, 700) if angle == 0 else (700, 1200)
        # Long-side pairs admit a shared rear aisle in compact rooms.
        if angle == 0:
            spots = [
                (60, th + 100, "south"),
                (60, -580, "north"),
                (660, th + 100, "south"),
                (660, -580, "north"),
                (-580, th / 2 - 240, "east"),
                (tw + 100, th / 2 - 240, "west"),
            ]
        else:
            spots = [
                (-580, 60, "east"),
                (tw + 100, 60, "west"),
                (-580, 660, "east"),
                (tw + 100, 660, "west"),
                (tw / 2 - 240, -580, "north"),
                (tw / 2 - 240, th + 100, "south"),
            ]
        templates.append((tw, th, spots))
    out = []
    for tw, th, spots in templates:
        for x in range(math.floor(x0), math.ceil(x1 - tw) + 1, step):
            for y in range(math.floor(y0), math.ceil(y1 - th) + 1, step):
                fs = [_fixture(sid, "meeting_table", 1, x, y, tw, th, None)]
                fs += [
                    _fixture(
                        sid, "meeting_chair", i + 1, x + sx, y + sy, 480, 480, face
                    )
                    for i, (sx, sy, face) in enumerate(spots[:seats])
                ]
                if _candidate_ok(fs, poly, columns, doors):
                    out.append(fs)
    # Prefer a central table but never certify no solution from this ordering.
    out.sort(
        key=lambda fs: (
            abs(_rect(fs[0]).centroid.x - poly.centroid.x)
            + abs(_rect(fs[0]).centroid.y - poly.centroid.y)
        )
    )
    return out


def _office_candidates(space, poly, columns, doors, step):
    sid = space["id"]
    x0, y0, x1, y1 = poly.bounds
    out = []
    for x in range(math.floor(x0), math.ceil(x1 - 1000) + 1, step):
        for y in range(math.floor(y0), math.ceil(y1 - 1260) + 1, step):
            fs = [
                _fixture(sid, "work_desk", 1, x, y + 660, 1000, 600, "south"),
                _fixture(sid, "task_chair", 1, x + 210, y, 580, 580, "north"),
            ]
            if _candidate_ok(fs, poly, columns, doors):
                out.append(fs)
    # Keep both perimeter rows in the finite domain when one cannot seat the brief.
    overflow = space["seats"] * 1000 > x1 - x0
    if overflow:
        for x in range(math.ceil(x0), math.floor(x1 - 1000) + 1, step):
            y = math.ceil(y0)
            group = [
                _fixture(sid, "work_desk", 1, x, y, 1000, 600, "north"),
                _fixture(sid, "task_chair", 1, x + 210, y + 680, 580, 580, "south"),
            ]
            if _candidate_ok(group, poly, columns, doors):
                out.append(group)

    def priority(fs):
        desk = fs[0]
        edge = y1 - desk["y_mm"] - 600
        if desk["facing"] == "north":
            edge = desk["y_mm"] - y0 + step
        return (edge, abs(desk["x_mm"] + 500 - (x0 + x1) / 2))

    out.sort(key=priority)
    return out


def _conflict(a, b):
    for f in a:
        for g in b:
            dx = min(f["x_mm"] + f["width_mm"], g["x_mm"] + g["width_mm"]) - max(
                f["x_mm"], g["x_mm"]
            )
            dy = min(f["y_mm"] + f["depth_mm"], g["y_mm"] + g["depth_mm"]) - max(
                f["y_mm"], g["y_mm"]
            )
            if dx > 0 and dy > 0 and dx * dy > 1:
                return True
    return False


def solve_room(
    doc,
    space_id,
    *,
    method="cp-sat",
    time_limit=3,
    clearance_mm=800,
    grid_mm=100,
    candidate_step_mm=250,
    max_candidates=120,
    max_path_retries=30,
):
    """Search a finite placement grid, then independently verify every seat path.

    Optional knobs bound CPU/memory. Truncation and timeout never imply infeasible.
    """
    started = time.monotonic()
    base = {"status": "unknown", "fixtures": [], "paths": {}, "diagnostics": {}}
    if (
        method not in ("cp-sat", "rules")
        or time_limit <= 0
        or candidate_step_mm <= 0
        or max_candidates <= 0
    ):
        return {
            **base,
            "status": "insufficient_data",
            "diagnostics": {"reason": "invalid solver options"},
        }
    try:
        space, poly, seats, kind, columns, doors, errors = _context(
            doc, space_id, clearance_mm
        )
    except ValueError as e:
        return {
            **base,
            "status": "insufficient_data",
            "diagnostics": {"reason": str(e)},
        }
    if not doors:
        return {
            **base,
            "status": "insufficient_data",
            "diagnostics": {
                "reason": "no valid accessible door",
                "opening_warnings": errors,
            },
        }
    if seats == 0:
        v = verify_room(doc, space_id, [], clearance_mm=clearance_mm, grid_mm=grid_mm)
        return {
            **base,
            "status": v["status"],
            "paths": v["paths"],
            "diagnostics": v["diagnostics"],
        }
    if kind == "meeting" and seats > 6:
        return {
            **base,
            "status": "insufficient_data",
            "diagnostics": {"reason": "meeting template supports at most 6 seats"},
        }
    xmin, ymin, xmax, ymax = poly.bounds
    if (xmax - xmin) * (ymax - ymin) / candidate_step_mm**2 > 25000:
        return {
            **base,
            "status": "unknown",
            "diagnostics": {"reason": "candidate grid limit"},
        }
    cands = (
        _meeting_candidates(space, poly, seats, columns, doors, candidate_step_mm)
        if kind == "meeting"
        else _office_candidates(space, poly, columns, doors, candidate_step_mm)
    )
    generated = len(cands)
    truncated = generated > max_candidates
    cands = cands[:max_candidates]
    diag = {
        "method": method,
        "space_id": space_id,
        "requested_seats": seats,
        "candidate_step_mm": candidate_step_mm,
        "generated_candidates": generated,
        "searched_candidates": len(cands),
        "truncated": truncated,
        "proof_scope": "finite candidate grid only; never continuous geometric infeasibility",
        "opening_warnings": errors,
        "path_retries": 0,
    }
    if time.monotonic() - started >= time_limit:
        return {**base, "status": "timeout", "diagnostics": diag}
    if not cands:
        return {
            **base,
            "status": "infeasible",
            "diagnostics": {
                **diag,
                "reason": "empty complete discrete candidate domain",
            },
        }

    def renumber(groups):
        out = []
        for i, group in enumerate(groups, 1):
            for f in group:
                g = dict(f)
                if kind == "office":
                    g["id"] = f"{space_id}-{g['kind']}-{i}"
                out.append(g)
        return out

    if kind == "meeting":
        diag["engine"] = "assembly enumeration"
        for group in cands:
            if time.monotonic() - started >= time_limit:
                return {
                    **base,
                    "status": "timeout",
                    "diagnostics": {
                        **diag,
                        "elapsed_s": round(time.monotonic() - started, 3),
                    },
                }
            fs = renumber([group])
            v = verify_room(
                doc, space_id, fs, clearance_mm=clearance_mm, grid_mm=grid_mm
            )
            diag["path_retries"] += 1
            if v["valid"]:
                return {
                    "status": "feasible",
                    "fixtures": fs,
                    "paths": v["paths"],
                    "diagnostics": {
                        **diag,
                        **v["diagnostics"],
                        "elapsed_s": round(time.monotonic() - started, 3),
                    },
                }
        return {
            **base,
            "status": "unknown",
            "diagnostics": {
                **diag,
                "reason": "no independently verified candidate",
                "elapsed_s": round(time.monotonic() - started, 3),
            },
        }
    diag["engine"] = method
    if method == "rules":
        # Deterministic depth-first search over the same candidate domain.
        chosen = []
        visits = 0
        limited = False

        def dfs(pos):
            nonlocal visits, limited
            if visits >= max_path_retries:
                limited = True
                return None
            if time.monotonic() - started >= time_limit:
                return None
            if len(chosen) == seats:
                visits += 1
                fs = renumber([cands[k] for k in chosen])
                v = verify_room(
                    doc, space_id, fs, clearance_mm=clearance_mm, grid_mm=grid_mm
                )
                if v["valid"]:
                    return fs, v
                return False
            for k in range(pos, len(cands)):
                if all(not _conflict(cands[k], cands[j]) for j in chosen):
                    chosen.append(k)
                    r = dfs(k + 1)
                    chosen.pop()
                    if r:
                        return r
                    if r is None:
                        return None
            return False

        result = dfs(0)
        diag["tested_layouts"] = visits
        diag["elapsed_s"] = round(time.monotonic() - started, 3)
        if result is None:
            return {
                **base,
                "status": "unknown" if limited else "timeout",
                "diagnostics": diag,
            }
        if result:
            fs, v = result
            return {
                "status": "feasible",
                "fixtures": fs,
                "paths": v["paths"],
                "diagnostics": {**diag, **v["diagnostics"]},
            }
        return {
            **base,
            "status": "unknown" if truncated or visits else "infeasible",
            "diagnostics": diag,
        }
    model = cp_model.CpModel()
    xs = [model.NewBoolVar(f"c{i}") for i in range(len(cands))]
    model.Add(sum(xs) == seats)
    for i in range(len(cands)):
        for j in range(i + 1, len(cands)):
            if _conflict(cands[i], cands[j]):
                model.Add(xs[i] + xs[j] <= 1)
    model.Maximize(sum((len(cands) - i) * xs[i] for i in range(len(cands))))
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    for retry in range(max_path_retries):
        remaining = time_limit - (time.monotonic() - started)
        if remaining <= 0:
            return {
                **base,
                "status": "timeout",
                "diagnostics": {
                    **diag,
                    "elapsed_s": round(time.monotonic() - started, 3),
                },
            }
        solver.parameters.max_time_in_seconds = remaining
        status = solver.Solve(model)
        if status == cp_model.INFEASIBLE:
            return {
                **base,
                "status": "unknown"
                if truncated or diag["path_retries"]
                else "infeasible",
                "diagnostics": {
                    **diag,
                    "reason": "CP-SAT proved discrete domain exhausted",
                    "elapsed_s": round(time.monotonic() - started, 3),
                },
            }
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return {
                **base,
                "status": "timeout"
                if time.monotonic() - started >= time_limit - 0.01
                else "unknown",
                "diagnostics": {
                    **diag,
                    "cp_sat_status": solver.StatusName(status),
                    "elapsed_s": round(time.monotonic() - started, 3),
                },
            }
        selected = [i for i, x in enumerate(xs) if solver.Value(x)]
        fs = renumber([cands[i] for i in selected])
        v = verify_room(doc, space_id, fs, clearance_mm=clearance_mm, grid_mm=grid_mm)
        if v["valid"]:
            return {
                "status": "feasible",
                "fixtures": fs,
                "paths": v["paths"],
                "diagnostics": {
                    **diag,
                    **v["diagnostics"],
                    "elapsed_s": round(time.monotonic() - started, 3),
                },
            }
        diag["path_retries"] += 1
        model.Add(sum(xs[i] for i in selected) <= seats - 1)
    return {
        **base,
        "status": "unknown",
        "diagnostics": {
            **diag,
            "reason": "path retry cap; candidates remain",
            "elapsed_s": round(time.monotonic() - started, 3),
        },
    }
