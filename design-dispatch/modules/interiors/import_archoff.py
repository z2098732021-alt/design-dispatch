"""Read-only Archoff TestFitResponse adapter; never edits local design results."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path


def require(value, message):
    if not value:
        raise ValueError(message)
    return value


def number(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label}: finite number required")
    return float(value)


def bbox(points, label):
    require(isinstance(points, list) and len(points) >= 3, f"{label}: polygon required")
    xs = [number(p["x"], f"{label}.x") for p in points]
    ys = [number(p["y"], f"{label}.y") for p in points]
    box = [min(xs), min(ys), max(xs), max(ys)]
    require(box[2] > box[0] and box[3] > box[1], f"{label}: zero-size envelope")
    return box


def local_bbox(spaces):
    pts = [p for space in spaces for p in space["polygon"]]
    require(pts, "reference: spaces required")
    return [min(number(p[0], "reference.x") for p in pts),
            min(number(p[1], "reference.y") for p in pts),
            max(number(p[0], "reference.x") for p in pts),
            max(number(p[1], "reference.y") for p in pts)]


def internal_segments(walls, outer):
    x0,y0,x1,y1=outer
    result=[]
    for wall in walls:
        a=wall["a"];b=wall["b"]
        if any(abs(a[k]-b[k])<1 and abs(a[k]-v)<1 for k,vals in ((0,(x0,x1)),(1,(y0,y1))) for v in vals):
            continue
        result.append(sorted([[number(a[0],"wall.x"),number(a[1],"wall.y")],
                              [number(b[0],"wall.x"),number(b[1],"wall.y")]]))
    return sorted(result)


def upstream_segments(walls):
    result=[]
    for wall in walls:
        a=wall["start"];b=wall["end"]
        result.append(sorted([[number(a["x"],"interior_wall.x"),number(a["y"],"interior_wall.y")],
                              [number(b["x"],"interior_wall.x"),number(b["y"],"interior_wall.y")]]))
    return sorted(result)


def rect_from_trace(item, index):
    tool = item.get("tool")
    params = item.get("params")
    if not isinstance(params, dict):
        return None
    if tool in ("create_collab_zone", "apply_biophilic_zone") and "bbox_mm" in params:
        coords = params["bbox_mm"]
        field = "bbox_mm"
    elif tool == "create_meeting_room" and "corner1_mm" in params and "corner2_mm" in params:
        coords = [*params["corner1_mm"], *params["corner2_mm"]]
        field = "corner1_mm+corner2_mm"
    else:
        return None
    require(isinstance(coords, list) and len(coords) == 4, f"trace[{index}]: invalid {field}")
    box = [number(c, f"trace[{index}].{field}") for c in coords]
    require(box[2] > box[0] and box[3] > box[1], f"trace[{index}]: invalid rectangle")
    return {"tool":tool,"bbox_mm":box,"source_field":f"variants[].sketchup_trace[{index}].params.{field}",
            "name":str(params.get("name", params.get("style", "")))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archoff_json", type=Path, help="local Archoff TestFitResponse JSON")
    parser.add_argument("reference_json", type=Path, help="local Design Dispatch common plan JSON")
    parser.add_argument("layouts_json", type=Path, help="local interiors layouts.json for comparison")
    parser.add_argument("output_json", type=Path, help="new standalone output file")
    args = parser.parse_args()
    for p in (args.archoff_json,args.reference_json,args.layouts_json,args.output_json):
        require(p.is_absolute(), "all paths must be absolute")
    require(not args.output_json.exists(), "output already exists")
    raw = args.archoff_json.read_bytes()
    source = json.loads(raw.decode("utf-8-sig"))
    reference = json.loads(args.reference_json.read_text(encoding="utf-8-sig"))
    local = json.loads(args.layouts_json.read_text(encoding="utf-8-sig"))
    require(reference.get("units") == "mm" and local.get("units") == "mm", "local reference/layout units must be mm")
    require(reference.get("revision") == local.get("revision"), "local revision mismatch")
    plan = require(source.get("floor_plan"), "Archoff floor_plan missing")
    require(plan.get("scale_unit") == "mm", "Archoff scale_unit must be explicitly mm")
    source_box = bbox(plan["envelope"]["points"], "Archoff envelope")
    reference_box = local_bbox(reference["spaces"])
    require(all(abs(a-b) <= 1 for a,b in zip(source_box, reference_box)),
            f"envelope mismatch (mm): Archoff {source_box} vs reference {reference_box}")
    source_walls=upstream_segments(plan.get("interior_walls",[]))
    reference_walls=internal_segments(reference.get("walls",[]),reference_box)
    require(len(source_walls)==len(reference_walls) and all(
        abs(a-b)<=1 for s,t in zip(source_walls,reference_walls) for p,q in zip(s,t) for a,b in zip(p,q)),
        "interior partition geometry mismatch or missing in Archoff source")
    variants = require(source.get("variants"), "Archoff variants missing")
    require(isinstance(variants,list), "Archoff variants must be list")
    local_variants = require(local.get("variants"), "local variants missing")
    require(isinstance(local_variants,list), "local variants must be list")
    local_summary = [{"id":v["id"],"placed_work_seats":sum(f.get("kind")=="task_chair" for f in v["fixtures"]),
                      "placed_meeting_seats":sum(f.get("kind")=="meeting_chair" for f in v["fixtures"]),
                      "local_rule_status":v["status"]} for v in local_variants]
    verdicts = {v.get("style"):v for v in source.get("verdicts",[]) if isinstance(v,dict)}
    external = []
    for variant in variants:
        require(isinstance(variant,dict), "Archoff variant must be object")
        style = require(variant.get("style"), "Archoff variant style missing")
        metrics = require(variant.get("metrics"), f"{style}: metrics missing")
        count = number(metrics.get("workstation_count"), f"{style}.workstation_count")
        meeting = number(metrics.get("meeting_room_count"), f"{style}.meeting_room_count")
        require(count >= 0 and meeting >= 0 and count.is_integer() and meeting.is_integer(),
                f"{style}: invalid counts")
        trace = require(variant.get("sketchup_trace"), f"{style}: trace missing; no scaled placement to compare")
        require(isinstance(trace,list), f"{style}: trace must be list")
        zones=[]
        for i,item in enumerate(trace):
            require(isinstance(item,dict), f"{style}: invalid trace[{i}]")
            zone=rect_from_trace(item,i)
            if zone:
                zone["source_field"] = f"variants[style={style}]." + zone["source_field"].split("variants[].",1)[1]
                zones.append(zone)
        require(zones, f"{style}: no explicit scaled zone rectangle in trace")
        verdict=verdicts.get(style,{})
        audit=variant.get("adjacency_audit") or {}
        external.append({"style":style,"title":variant.get("title",""),
                         "external_claims":{"workstation_count":int(count),"meeting_room_count":int(meeting),
                                            "adjacency_score":audit.get("score"),"reviewer_verdict":verdict.get("verdict"),
                                            "reviewer_issues":verdict.get("issues",[]),
                                            "geometric_overlaps":variant.get("geometric_overlaps",[]),
                                            "envelope_violations":variant.get("envelope_violations",[])},
                         "external_zones_not_authoritative":zones,
                         "comparison_to_each_local_option":[{"local_variant_id":v["id"],
                             "external_minus_local_work_seats":int(count)-v["placed_work_seats"],
                             "scope_note":"external workstations vs local placed task chairs; programme definitions may differ"}
                             for v in local_summary]})
    result={"status":"ok","revision":reference["revision"],"source_type":"Archoff TestFitResponse",
            "source_repository":"https://github.com/Saadzwak/design-office",
            "source_schema":"backend/app/models.py: TestFitResponse / FloorPlan / VariantOutput / sketchup_trace",
            "source_file":str(args.archoff_json),"source_sha256":hashlib.sha256(raw).hexdigest(),
            "plan_envelope_mm":source_box,"matched_internal_wall_count":len(source_walls),
            "local_selected_variant_id":local.get("selected_variant_id"),
            "local_options":local_summary,"external_variants":external,
            "boundary":"read-only external evidence; no external score or geometry copied into layouts.json or report.json"}
    args.output_json.parent.mkdir(parents=True,exist_ok=True)
    args.output_json.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"status":"ok","revision":result["revision"],"external_variants":len(external),"output":str(args.output_json)},ensure_ascii=False))


if __name__ == "__main__":
    main()
