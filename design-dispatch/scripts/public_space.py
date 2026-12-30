"""Shared site, exhibit route and merchandising footprint checks. No code-compliance claim."""

from pathlib import Path
import sys
import json
from shapely import LineString, Point, union_all

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spatial import normalize, measure, polygon, require, positive, load


def evaluate(source):
    doc = normalize(source)
    require(
        len(doc["levels"]) == 1 and not doc.get("unresolved"), "Confirm one site level"
    )
    require(doc.get("column_inventory_complete") is True, "Survey incomplete")
    require(
        not doc["walls"] and not doc["openings"] and not doc["spaces"],
        "Supply clear site edge and all obstacles as footprints",
    )
    site = polygon(doc["shell"], "shell", doc.get("holes", []))
    area = measure(doc)["level_areas_m2"][doc["levels"][0]["id"]]
    fixtures = {}
    for item in [*doc["columns"], *doc.get("footprints", [])]:
        k = item["id"]
        require(k and k not in fixtures, "Ambiguous footprint")
        p = polygon(item["polygon"], str(k))
        require(site.covers(p), f"{k} outside usable boundary")
        for other, q in fixtures.items():
            require(p.intersection(q).area < 0.001, f"{k} overlaps {other}")
        fixtures[k] = p
    free = site.difference(union_all(list(fixtures.values())))
    paths = {}
    for route in doc.get("routes", []):
        rid = route["id"]
        require(
            rid and rid not in paths and positive(route["width_mm"]),
            "Route ID and clear width required",
        )
        line = LineString(route["points"])
        require(
            line.is_valid and line.length and line.is_simple,
            "Specify one non-crossing route",
        )
        half = route["width_mm"] / 2
        require(
            free.covers(line) and line.distance(free.boundary) >= half - 0.001,
            f"{rid} clearance",
        )
        last = -1
        for stop in route.get("stops", []):
            p = Point(stop)
            at = line.project(p)
            require(
                line.distance(p) < 0.001 and at > last, "Stops must follow route order"
            )
            last = at
        paths[rid] = dict(
            length_m=round(line.length / 1000, 4),
            width_mm=route["width_mm"],
            stops=len(route.get("stops", [])),
        )
    return dict(
        site_m2=area,
        open_m2=round(free.area / 1e6, 6),
        footprints_m2={k: p.area / 1e6 for k, p in fixtures.items()},
        routes=paths,
    )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("public_space.py cases.json")
    try:
        print(
            json.dumps(
                {item["project_id"]: evaluate(item) for item in load(sys.argv[1])},
                ensure_ascii=False,
                indent=2,
            )
        )
    except (ValueError, KeyError, TypeError, OSError) as exc:
        sys.exit("BLOCKED " + str(exc))
