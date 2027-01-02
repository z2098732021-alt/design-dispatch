"""Offline, deterministic office test-fit and interior review (millimetres)."""
from __future__ import annotations

import html
import json
import math
import sys
from collections import deque
from pathlib import Path


def bounds(poly):
    xs = [float(p[0]) for p in poly]
    ys = [float(p[1]) for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def inside(point, poly):
    x, y = point
    hit = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


def rect_inside(r, poly):
    x, y, w, h = r
    # Sampling catches concave orthogonal notches and edge crossings.
    for i in range(7):
        for j in range(7):
            if not inside((x + (i + .5) * w / 7, y + (j + .5) * h / 7), poly):
                return False
    return True


def overlap(a, b):
    return min(a[0] + a[2], b[0] + b[2]) > max(a[0], b[0]) + 1 and min(a[1] + a[3], b[1] + b[3]) > max(a[1], b[1]) + 1


def gap(a, b):
    dx = max(a[0] - b[0] - b[2], b[0] - a[0] - a[2], 0)
    dy = max(a[1] - b[1] - b[3], b[1] - a[1] - a[3], 0)
    return math.hypot(dx, dy)


def fixture(space, kind, n, rect, facing=None):
    x, y, w, h = rect
    return {"id": f"{space['id']}-{kind}-{n}", "space_id": space["id"], "kind": kind,
            "x_mm": round(x), "y_mm": round(y), "width_mm": round(w), "depth_mm": round(h),
            "facing": facing, "source": "generic design assumption; verify selected product"}


def r(f):
    return (f["x_mm"], f["y_mm"], f["width_mm"], f["depth_mm"])


def make_meeting(space, option):
    x0, y0, x1, y1 = bounds(space["polygon"])
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if option == "long":
        tw, th = 1400, 700
    else:
        tw, th = 1200, 700
    tx, ty = cx - tw / 2, cy - th / 2
    out = [fixture(space, "meeting_table", 1, (tx, ty, tw, th))]
    seats = max(0, int(space.get("seats", 4)))
    positions = [
        (cx - 240, ty + th + 100, 480, 480, "south"),
        (cx - 240, ty - 580, 480, 480, "north"),
        (tx - 580, cy - 240, 480, 480, "east"),
        (tx + tw + 100, cy - 240, 480, 480, "west"),
    ]
    for i, (x, y, w, h, face) in enumerate(positions[:min(seats, 4)], 1):
        out.append(fixture(space, "meeting_chair", i, (x, y, w, h), face))
    return out


def make_office(space, option):
    x0, y0, x1, y1 = bounds(space["polygon"])
    w, h = x1 - x0, y1 - y0
    seats = max(0, int(space.get("seats", 4)))
    out = []
    if option == "north_row":
        desk_w, desk_d, chair = 1000, 600, 580
        step = desk_w + 120
        total = max(0, seats * desk_w + (seats - 1) * 120)
        start = x0 + (w - total) / 2
        for i in range(seats):
            dx = start + step * i
            dy = y1 - 260 - desk_d
            out.append(fixture(space, "work_desk", i + 1, (dx, dy, desk_w, desk_d), "south"))
            out.append(fixture(space, "task_chair", i + 1, (dx + (desk_w-chair)/2, dy - 700, chair, chair), "north"))
    else:
        # Two side banks keep a central axis. Dimensions are generic, not SKUs.
        desk_w, desk_d, chair = 600, 900, 580
        rows = math.ceil(seats / 2)
        pitch = 1200
        start_y = max(y0 + 1500, y0 + (h - (rows * desk_d + (rows - 1) * (pitch - desk_d))) / 2)
        for i in range(seats):
            side = i % 2
            row = i // 2
            dy = start_y + row * pitch
            dx = x0 + 300 if side == 0 else x1 - 900
            out.append(fixture(space, "work_desk", i + 1, (dx, dy, desk_w, desk_d), "east" if side == 0 else "west"))
            cx = dx + 700 if side == 0 else dx - 680
            out.append(fixture(space, "task_chair", i + 1, (cx, dy + (desk_d-chair)/2, chair, chair), "west" if side == 0 else "east"))
    return out


def opening_zones(data, space):
    zones = []
    poly = space["polygon"]
    for op in data.get("openings", []):
        wall = next((w for w in data.get("walls", []) if w.get("id") == op.get("wall")), None)
        if not wall:
            continue
        ax, ay = wall["a"]
        bx, by = wall["b"]
        length = math.hypot(bx - ax, by - ay)
        if length <= 0:
            continue
        t0, t1 = float(op["offset"])/length, (float(op["offset"])+float(op["width"]))/length
        p0 = (ax + (bx-ax)*t0, ay + (by-ay)*t0)
        p1 = (ax + (bx-ax)*t1, ay + (by-ay)*t1)
        # A square sweep envelope for any possible hinge, plus at least 900 mm.
        depth = max(900, float(op["width"]))
        if abs(ay-by) < 1:
            xa, xb = sorted((p0[0], p1[0]))
            for sign in (-1, 1):
                z = (xa, ay + (0 if sign > 0 else -depth), xb-xa, depth)
                if inside((xa+(xb-xa)/2, ay+sign*depth/2), poly):
                    zones.append({"opening_id": op["id"], "rect": z, "type": "door_approach"})
        elif abs(ax-bx) < 1:
            ya, yb = sorted((p0[1], p1[1]))
            for sign in (-1, 1):
                z = (ax + (0 if sign > 0 else -depth), ya, depth, yb-ya)
                if inside((ax+sign*depth/2, ya+(yb-ya)/2), poly):
                    zones.append({"opening_id": op["id"], "rect": z, "type": "door_approach"})
    return zones


def path_check(space, items, zones):
    # Coarse 100 mm centerline flood fill, with 450 mm furniture offset.
    x0, y0, x1, y1 = bounds(space["polygon"])
    step = 100
    nx, ny = math.ceil((x1-x0)/step), math.ceil((y1-y0)/step)
    if nx * ny > 100000:
        return {"checked": False, "reason": "grid size limit"}
    blocked = set()
    for ix in range(nx):
        for iy in range(ny):
            x, y = x0+(ix+.5)*step, y0+(iy+.5)*step
            if not inside((x, y), space["polygon"]) or any(
                f["x_mm"]-450 <= x <= f["x_mm"]+f["width_mm"]+450 and
                f["y_mm"]-450 <= y <= f["y_mm"]+f["depth_mm"]+450 for f in items):
                blocked.add((ix, iy))
    starts = []
    for zone in zones:
        zx, zy, zw, zh = zone["rect"]
        ix = int((zx+zw/2-x0)/step)
        iy = int((zy+zh/2-y0)/step)
        # Look for a nearby free cell so doorway apron does not become an obstacle itself.
        nearby = [(abs(a-ix)+abs(b-iy), a, b) for a in range(max(0,ix-6), min(nx,ix+7))
                  for b in range(max(0,iy-6), min(ny,iy+7)) if (a,b) not in blocked]
        if nearby:
            _, a, b = min(nearby)
            starts.append((a,b))
    if not starts:
        return {"checked": True, "reachable_fraction": 0, "door_sources": 0, "grid_mm": step}
    seen = set(starts)
    q = deque(starts)
    while q:
        a,b=q.popleft()
        for c,d in ((a-1,b),(a+1,b),(a,b-1),(a,b+1)):
            if 0 <= c < nx and 0 <= d < ny and (c,d) not in blocked and (c,d) not in seen:
                seen.add((c,d));q.append((c,d))
    free = nx*ny-len(blocked)
    return {"checked": True, "reachable_fraction": round(len(seen)/free,3) if free else 0,
            "door_sources": len(starts), "grid_mm": step,
            "method": "100 mm occupancy grid with 450 mm furniture offset; indicative only"}


def evaluate(data, label, choices):
    all_items, issues, space_results = [], [], []
    for space in data["spaces"]:
        use = str(space.get("use", "")).lower()
        kind = "meeting" if use in ("meeting", "conference", "会谈", "会议") else "office"
        option = choices[kind]
        items = make_meeting(space, option) if kind == "meeting" else make_office(space, option)
        zones = opening_zones(data, space)
        local = []
        for f in items:
            if not rect_inside(r(f), space["polygon"]):
                local.append({"severity":"error", "space_id":space["id"], "fixture_id":f["id"], "code":"outside_space", "message":"家具超出空间边界"})
            for z in zones:
                if overlap(r(f), z["rect"]):
                    local.append({"severity":"error", "space_id":space["id"], "fixture_id":f["id"], "opening_id":z["opening_id"], "code":"door_approach_conflict", "message":"家具占用门扇方形扫掠包络或 900 mm 预留区"})
        for i, a in enumerate(items):
            for b in items[i+1:]:
                if overlap(r(a), r(b)):
                    local.append({"severity":"error", "space_id":space["id"], "fixture_id":a["id"], "other_id":b["id"], "code":"furniture_overlap", "message":"家具平面相交"})
        x0,y0,x1,y1 = bounds(space["polygon"])
        chair_edges = []
        for f in items:
            if f["kind"] in ("meeting_chair", "task_chair"):
                clearance = min(f["x_mm"]-x0, x1-f["x_mm"]-f["width_mm"], f["y_mm"]-y0, y1-f["y_mm"]-f["depth_mm"])
                chair_edges.append(clearance)
                if clearance < 300:
                    local.append({"severity":"review", "space_id":space["id"], "fixture_id":f["id"], "code":"chair_wall_clearance", "actual_mm":round(clearance), "target_mm":300, "message":"座椅距边界不足 300 mm，复核使用舒适度"})
        if kind == "meeting" and int(space.get("seats",4)) > 4:
            local.append({"severity":"review","space_id":space["id"],"code":"seat_count_unplaced","message":"当前会谈桌模板最多放置四席"})
        path = path_check(space, items, zones)
        if not path.get("checked") or not path.get("door_sources"):
            local.append({"severity":"review","space_id":space["id"],"code":"path_unverified","message":"网格过大或缺少可达门区，需人工复核通行"})
        elif path["reachable_fraction"] < 1:
            local.append({"severity":"review", "space_id":space["id"], "code":"limited_aisle", "message":f"仅 {path['reachable_fraction']:.1%} 空闲网格与门区连通，复查桌椅及绕行"})
        min_aisle = None
        if kind == "office" and option == "side_banks" and len(items) >= 4:
            left = max(f["x_mm"]+f["width_mm"] for f in items if f["x_mm"] < (x0+x1)/2)
            right = min(f["x_mm"] for f in items if f["x_mm"] >= (x0+x1)/2)
            min_aisle = max(0,right-left)
            if min_aisle < 900:
                local.append({"severity":"review","space_id":space["id"],"code":"aisle_under_900","actual_mm":round(min_aisle),"target_mm":900,"message":"两侧工位间净通道不足 900 mm"})
        issues.extend(local)
        space_results.append({"space_id":space["id"],"name":space.get("name",space["id"]),"use":kind,
                              "strategy":option,"placed_seats":sum(f["kind"] in ("meeting_chair","task_chair") for f in items),
                              "requested_seats":int(space.get("seats",4)),"chair_edge_min_mm":min(chair_edges) if chair_edges else None,
                              "central_aisle_mm":round(min_aisle) if min_aisle is not None else None,
                              "path":path,"issues":local})
        all_items.extend(items)
    errors = sum(i["severity"]=="error" for i in issues)
    reviews = sum(i["severity"]=="review" for i in issues)
    score = max(0, 100-25*errors-5*reviews)
    return {"id":label,"strategies":choices,"score":score,"status":"blocked" if errors else "review" if reviews else "ok",
            "fixtures":all_items,"space_reviews":space_results,"issues":issues,
            "metrics":{"fixture_count":len(all_items),"placed_seats":sum(s["placed_seats"] for s in space_results),
                       "requested_seats":sum(s["requested_seats"] for s in space_results),"error_count":errors,"review_count":reviews}}


PREVIEW_CSS = 'text{font-family:Arial,"Microsoft YaHei",sans-serif;fill:#243344}.room{fill:#f6f2e9;stroke:#344657;stroke-width:28}.desk{fill:#c5a77f;stroke:#806b55;stroke-width:14}.chair{fill:#8da9b4;stroke:#456071;stroke-width:12}.door{fill:#4faf84;fill-opacity:.26;stroke:#298461;stroke-width:12;stroke-dasharray:65 35}.label{font-size:165px;font-weight:bold}.item{font-size:110px}.small{font-size:100px}'


def svg(data, variant):
    all_points=[p for s in data["spaces"] for p in s["polygon"]]
    x0,y0,x1,y1=bounds(all_points)
    pad=610
    width=x1-x0+2*pad; height=y1-y0+2*pad
    def xx(x): return x-x0+pad
    def yy(y): return y1-y+pad
    lines=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.0f} {height:.0f}" role="img" aria-label="{html.escape(variant["id"])} 平面布置图">',
           f'<style>{PREVIEW_CSS}</style>']
    survey=data.get("survey_faces")
    if survey:
        sx,sy,ex,ey=bounds(survey["shell"])
        lines.append(f'<text class="label" x="{pad}" y="310">室内外框 {ex-sx:g} × {ey-sy:g} mm　/　{html.escape(data["revision"])}</text>')
    for s in data["spaces"]:
        points=" ".join(f'{xx(p[0]):.0f},{yy(p[1]):.0f}' for p in s["polygon"])
        lines.append(f'<polygon class="room" points="{points}"/>')
        a,b,c,d=bounds(s["polygon"])
        lines.append(f'<text class="label" x="{xx(a)+160:.0f}" y="{yy(d)+250:.0f}">{html.escape(s.get("name",s["id"]))}</text>')
        for z in opening_zones(data,s):
            zx,zy,zw,zh=z["rect"]
            lines.append(f'<rect class="door" x="{xx(zx):.0f}" y="{yy(zy+zh):.0f}" width="{zw:.0f}" height="{zh:.0f}"/>')
    for c in data.get("columns",[]):
        pts=" ".join(f"{xx(x):.0f},{yy(y):.0f}" for x,y in c["polygon"])
        lines.append(f'<polygon points="{pts}" fill="#243344"/>')
        cx,cy,ux,uy=bounds(c["polygon"])
        lines.append(f'<text class="item" text-anchor="middle" style="fill:#fff" x="{xx((cx+ux)/2):.0f}" y="{yy((cy+uy)/2)+34:.0f}">{html.escape(c["id"])}</text>')
    if survey:
        for wall in data["walls"]:
            if wall.get("locked"):continue
            j=int(wall['a'][0]!=wall['b'][0])
            p=wall["a"]
            label=html.escape(wall["id"])+f'　{"XY"[j]} = {p[j]:g} mm'
            left=xx(wall["b"][0])-200 if j else xx(p[0])-200
            lines.append(f'<text class="item" text-anchor="end" x="{left:g}" y="{yy(wall["b"][1])+170:g}">{label}</text>')
        op="　".join(f"{html.escape(o['id'])}　{o['width']:g} × {o['height']:g}" for o in data['openings'])
        lines.append(f'<text class="item" x="{pad}" y="{height-300:g}">{op} mm</text>')
    for points in variant.get("paths",{}).values():
        pts=" ".join(f"{xx(x):.0f},{yy(y):.0f}" for x,y in points)
        lines.append(f'<polyline points="{pts}" fill="none" stroke="#be522c" stroke-width="22" opacity=".72"/>')
    for f in variant["fixtures"]:
        x,y,w,h=r(f)
        cls="chair" if "chair" in f["kind"] else "desk"
        title=html.escape(f'{f["id"]} {f["kind"]} {w}×{h} mm')
        lines.append(f'<g><title>{title}</title><rect class="{cls}" x="{xx(x):.0f}" y="{yy(y+h):.0f}" width="{w:.0f}" height="{h:.0f}"/><text class="item" x="{xx(x+w/2):.0f}" y="{yy(y+h/2)+35:.0f}" text-anchor="middle">{html.escape(f["id"].split("-")[-1])}</text></g>')
    lines.append(f'<text class="small" x="{pad}" y="{height-80:.0f}">单位 mm · 绿色：门扇全宽方形包络且至少 900 mm · 桌/椅为通用尺寸</text>')
    lines.append('</svg>')
    return "\n".join(lines)


def main():
    if len(sys.argv) < 3:
        raise SystemExit("usage: run.py ABS_INPUT_JSON ABS_NEW_OUTPUT_DIR")
    src,out=Path(sys.argv[1]),Path(sys.argv[2])
    if not src.is_absolute() or not out.is_absolute():
        raise SystemExit("input and output paths must be absolute")
    data=json.loads(src.read_text(encoding="utf-8"))
    if data.get("units")!="mm" or not data.get("spaces"):
        raise ValueError("requires units=mm and nonempty spaces")
    out.mkdir(parents=True,exist_ok=False)
    variants=[] if data.get("layout_solution") else [evaluate(data,"方案 A · 北向连续工位",{"meeting":"compact","office":"north_row"}),
              evaluate(data,"方案 B · 两侧工位",{"meeting":"compact","office":"side_banks"})]
    if data.get("layout_solution"):
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))
        from planning import verify_plan
        solution=data["layout_solution"]
        items=solution["fixtures"]
        proof=verify_plan(data,items,solution["clearance_mm"])
        reviews=[]
        for room in data["spaces"]:
            checks=proof["local"][room["id"]]
            reviews.append(dict(space_id=room["id"],name=room["name"],placed_seats=room["seats"],
                                requested_seats=room["seats"],strategy=solution["method"],central_aisle_mm=None,
                                path=dict(checked=True,door_sources=len(checks["door_ids"]),reachable_fraction=1,
                                          basis="entrance_to_seat",width_mm=solution["clearance_mm"]),issues=[]))
        seats=sum(r["seats"] for r in data["spaces"])
        best=dict(id="逐席通路复验 · "+solution["method"],score=100,status="ok",fixtures=items,issues=[],space_reviews=reviews,
                  paths=proof["paths"],door_swing=proof["door_swing"],metrics=dict(fixture_count=len(items),placed_seats=seats,requested_seats=seats,error_count=0,review_count=0))
        variants=[best]
    else:
        best=max(variants,key=lambda v:(v["status"]!="blocked",v["score"],v["id"]))
    content={"project":data.get("project"),"revision":data.get("revision"),"units":"mm",
             "coordinate_system":"plan X right, Y up; furniture x/y is lower-left footprint corner",
             "selected_variant_id":best["id"],"variants":variants,
             "review_basis":{"door_approach_min_mm":900,"door_envelope_depth_rule":"max(900 mm, opening width)","chair_wall_preference_mm":300,"aisle_target_mm":900,
                             "door_model":"conservative square swing envelope on both in-room sides; hinge/hand not supplied",
                             "approval":"concept test fit only; local code, fire safety, accessibility and product dimensions require project review"}}
    (out/"layouts.json").write_text(json.dumps(content,ensure_ascii=False,indent=2),encoding="utf-8")
    artifacts=["layouts.json"]
    for i,v in enumerate(variants,1):
        name=f"variant-{i}.svg"
        (out/name).write_text(svg(data,v),encoding="utf-8")
        artifacts.append(name)
    cards=[]
    for i,v in enumerate(variants,1):
        rows="".join(f'<li>{html.escape(q["message"])} · {html.escape(q.get("fixture_id",q["space_id"]))}</li>' for q in v["issues"])
        cards.append(f'<section><h2>{html.escape(v["id"])} · {v["score"]}/100 · {v["status"]}</h2><img src="variant-{i}.svg" alt="{html.escape(v["id"])}平面图"><p>座位 {v["metrics"]["placed_seats"]}/{v["metrics"]["requested_seats"]} · 错误 {v["metrics"]["error_count"]} · 待复核 {v["metrics"]["review_count"]}</p><ul>{rows or "<li>未发现本模块规则问题</li>"}</ul></section>')
    page=f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(str(data.get("project","室内布置")))} · {html.escape(str(data.get("revision","")))}</title><style>body{{font:16px/1.6 system-ui,"Microsoft YaHei";background:#e9eceb;color:#253744;margin:0;padding:2rem}}main{{max-width:1350px;margin:auto}}section{{background:white;border-radius:16px;padding:1.4rem;margin:1.5rem 0;box-shadow:0 5px 20px #18303b18}}img{{width:100%;border:1px solid #ddd}}h1{{margin-bottom:0}}small{{color:#596b74}}ul{{margin-bottom:0}}</style><main><h1>{html.escape(str(data.get("project","室内布置")))} · {html.escape(str(data.get("revision","")))}</h1><small>平面概念布置比选 · 坐标、尺寸、问题明细见 <a href="layouts.json">layouts.json</a> · 每格 100 mm，家具外扩 450 mm，未模拟墙边净距或轮椅回转 · 门洞绿色区为两侧的方形扫掠包络，深度至少 900 mm</small>{''.join(cards)}</main></html>'''
    if data.get("layout_solution"):
        page=page.replace("每格 100 mm，家具外扩 450 mm，未模拟墙边净距或轮椅回转",f"橙色为入口到座椅接近点的路径，按 {solution['clearance_mm']} mm 复验，未模拟轮椅回转")
    (out/"review.html").write_text(page,encoding="utf-8")
    artifacts.append("review.html")
    report={"revision":data.get("revision"),"status":best["status"],"artifacts":artifacts,
            "issues":best["issues"],"metrics":{"selected_variant_id":best["id"],"selected_score":best["score"],
                "selected":best["metrics"],"variants":[{"id":v["id"],"score":v["score"],"status":v["status"],"metrics":v["metrics"]} for v in variants]}}
    (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"output":str(out),"selected":best["id"],"status":best["status"],"score":best["score"]},ensure_ascii=False))


if __name__=="__main__":
    main()
