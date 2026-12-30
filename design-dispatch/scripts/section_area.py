"""Read an explicitly mapped rectangular survey from DXF. Coordinates and entity handles are retained."""

import argparse
import json
import sys
from pathlib import Path

import ezdxf
from shapely import box

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spatial import measure, polygon, require, load
from review_policy import snapshot


def rectangular_room(path, config):
    source = snapshot(path)
    drawing = ezdxf.readfile(path)
    require(drawing.units == 4, "Require a millimetre DXF")
    evidence = {}

    def shape(handle):
        entity = drawing.entitydb[handle]
        require(
            entity.dxftype() == "LWPOLYLINE"
            and (entity.closed or tuple(entity[0][:2]) == tuple(entity[-1][:2]))
            and not entity.has_arc
            and tuple(entity.dxf.extrusion) == (0, 0, 1),
            handle + " requires straight closed polyline in XY",
        )
        poly = polygon([list(map(float, p)) for p in entity.get_points("xy")], handle)
        evidence[handle] = dict(layer=entity.dxf.layer, bounds=poly.bounds)
        return poly

    zone = shape(config["zone"])
    require(zone.equals(box(*zone.bounds)), "A rectangular zone is required")
    faces = []
    for index, key in enumerate(("west", "south", "east", "north")):
        selected = config["inside_faces"][key]
        require(selected, "Specify a wall-face reference or zone for " + key)
        vals = []
        for ref in selected:
            if ref == "zone":
                vals.append(zone.bounds[index])
            else:
                poly = shape(ref)
                require(poly.intersects(zone), ref + " does not touch room")
                vals.append(poly.bounds[(index + 2) % 4])
        require(max(vals) - min(vals) < 0.01, key + " faces are not aligned")
        faces.append(vals[0])
    require(faces[2] > faces[0] and faces[3] > faces[1], "Empty inside")
    ring = lambda poly: [list(p) for p in list(poly.exterior.coords)[:-1]]
    room = dict(
        id="room",
        name="Survey",
        basis="zone",
        polygon=ring(zone),
        inside=ring(box(*faces)),
    )
    columns = [dict(id="col-" + h, polygon=ring(shape(h))) for h in config["columns"]]
    doc = dict(
        project="Survey",
        project_id="survey",
        revision="R1",
        height=config["height"],
        units="mm",
        column_inventory_complete=config.get("column_inventory_complete", False),
        spaces=[room],
        columns=columns,
    )
    report = measure(doc)
    if "adjacent" in config:
        adjacent = shape(config["adjacent"])
        report["adjacent_zone_depth_mm"] = adjacent.intersection(
            box(faces[0], zone.bounds[3], faces[2], adjacent.bounds[3])
        ).area / (faces[2] - faces[0])
    require(snapshot(path) == source, "Drawing changed while measuring")
    return dict(
        sha256=source["sha256"], inside_faces=faces, evidence=evidence, **report
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("drawing", type=Path)
    p.add_argument("map", type=Path)
    a = p.parse_args()
    print(
        json.dumps(
            rectangular_room(a.drawing, load(a.map)), ensure_ascii=False, indent=2
        )
    )
