"""Convert an explicitly surveyed inside-face rectangle to a linked, locked axis model."""

from __future__ import annotations

import argparse
from copy import deepcopy
from pathlib import Path
from shapely import LineString, box
from spatial import normalize, load, digest, require, polygon, positive


def project_axes(ring, entrances, t):
    face = polygon(ring, "survey_faces/shell")
    require(
        positive(t) and face.equals(box(*face.bounds)),
        "Rectangular inside survey and wall thickness required",
    )
    x, y, u, v = face.bounds
    r = t / 2
    axes = [[x - r, y - r], [u + r, y - r], [u + r, v + r], [x - r, v + r]]
    projected = []
    for e in entrances:
        p = deepcopy(e)
        start, end = e["a"], e["b"]
        line = LineString((start, end))
        require(
            line.length and face.boundary.covers(line),
            "Surveyed entrance must be on the inside edge",
        )
        i = 0 if start[0] == end[0] else 1
        delta = -r if start[i] == face.bounds[i] else r
        for q in ("a", "b"):
            p[q][i] += delta
        projected.append(p)
    return axes, projected


def check_survey(d):
    survey = d.get("survey_faces")
    if not survey:
        return
    t = survey["wall_mm"]
    axes, entries = project_axes(survey["shell"], survey["entrances"], t)
    require(
        axes == d["shell"] and entries == d["entrances"] and d["brief"]["wall_mm"] == t,
        "Axis model no longer reproduces the surveyed inside faces",
    )
    require(
        not d.get("holes") and len(d["levels"]) == 1 and "shell" not in d["levels"][0],
        "Single rectangular survey only",
    )
    if d["walls"]:
        boundary = polygon(axes, "axis shell").boundary
        exterior = [
            w for w in d["walls"] if boundary.covers(LineString([w["a"], w["b"]]))
        ]
        require(
            len(exterior) == 4
            and all(w.get("locked") and w["thickness"] == t for w in exterior)
            and abs(
                sum(LineString([w["a"], w["b"]]).length for w in exterior)
                - boundary.length
            )
            < 0.001,
            "Surveyed perimeter no longer matches wall construction",
        )
        require(
            all(
                "inside" not in room and room.get("basis", "axis") == "axis"
                for room in d["spaces"]
            ),
            "Inside area must be measured from wall faces",
        )


def prepare(source, options):
    """Source stays untouched. The decision record is supplied separately by the project team."""
    allowed = {
        "shell_basis",
        "source",
        "style",
        "quantity_policy",
        "divider_study",
        "required_outputs",
        "protect",
    }
    require(
        set(options) <= allowed
        and isinstance(options.get("source"), str)
        and options["source"].strip(),
        "Unknown or unsourced intake decisions",
    )
    d = normalize(source)
    require(
        not any(d[k] for k in ("walls", "openings", "spaces"))
        and not d.get("intake")
        and not d.get("survey_faces"),
        "Unpartitioned original survey only",
    )
    require(
        options.get("shell_basis") in ("inside", "axis"),
        "Confirm inside or axis boundary",
    )
    d["intake"] = dict(
        source=options["source"],
        input_sha256=digest(source),
        decisions_sha256=digest(options),
        shell_basis=options["shell_basis"],
        original_style=d.get("style"),
    )
    if options["shell_basis"] == "inside":
        d["survey_faces"] = dict(
            shell=d["shell"], entrances=d["entrances"], wall_mm=d["brief"]["wall_mm"]
        )
        d["shell"], d["entrances"] = project_axes(
            d["shell"], d["entrances"], d["brief"]["wall_mm"]
        )
    for key in ("style", "quantity_policy", "required_outputs"):
        if key in options:
            if key != "style" and key in d:
                require(d[key] == options[key], "Conflicting existing " + key)
            d[key] = deepcopy(options[key])
    if "divider_study" in options:
        require("divider_study" not in d["brief"], "Existing divider constraints")
        d["brief"]["divider_study"] = deepcopy(options["divider_study"])
    if options.get("protect"):
        keys = options["protect"]
        require(
            isinstance(keys, list)
            and set(keys)
            <= {
                "height",
                "style",
                "rates",
                "currency",
                "price_basis",
                "brief",
                "assemblies",
                "column_inventory_complete",
                "rate_sources",
            }
            and all(k in d for k in keys),
            "Unsupported protected field",
        )
        d["protected_fields"] = sorted(set(keys))
    return normalize(d)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("source", "options", "output"):
        p.add_argument(k, type=Path)
    a = p.parse_args()
    result = prepare(load(a.source), load(a.options))
    with a.output.open("x", encoding="utf8") as f:
        import json

        json.dump(result, f, ensure_ascii=False, allow_nan=False, indent=2)
    require(load(a.output) == result, "Intake readback")
    print("Prepared", a.output)


if __name__ == "__main__":
    main()
