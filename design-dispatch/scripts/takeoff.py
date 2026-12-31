"""Independent measurement ledger for the standard axis-area concept estimate."""

from __future__ import annotations
import csv, math, sys
from decimal import Decimal as D, ROUND_HALF_UP
from pathlib import Path
from shapely import LineString, Polygon

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spatial import load, save, measure, positive, require, digest


def basis(d, code):
    """Prefer individually locatable evidence over a single explicit scenario rate card."""
    rates = d.get("rates", {})
    r = rates.get(code)
    refs = d.get("rate_sources")
    if not positive(r):
        return None, None
    if refs is not None:
        ref = refs.get(code)
        if not isinstance(ref, dict) or any(
            not isinstance(ref.get(k), str) or not ref[k].strip()
            for k in ("source", "locator", "date", "tax")
        ):
            return None, None
        if (
            ref.get("amount") != r
            or ref.get("currency") != d["currency"]
            or ref.get("unit") != "m2"
        ):
            return None, None
        return r, dict(ref, kind="referenced_input")
    note = d.get("price_basis")
    if (
        not isinstance(note, str)
        or not note.strip()
        or note.strip().lower()
        in ("未知", "待询价", "待核实", "无", "-", "n/a", "none", "unknown")
    ):
        return None, None
    return r, dict(
        kind="scenario",
        source=note,
        locator="rates." + code,
        unit="m2",
        currency=d["currency"],
        amount=r,
    )


def money(value):
    return float(value.quantize(D("0.01"), rounding=ROUND_HALF_UP))


def policy(d):
    spec=d.get("quantity_policy",dict(floor="axis",paint="all",length="axis"))
    require(isinstance(spec,dict) and set(spec)=={"floor","paint","length"}
            and spec["floor"] in ("net","axis") and spec["paint"] in ("all","partitions")
            and spec["length"] in ("inside","axis"),"Confirm floor, paint and length measurement rules")
    if spec["length"]=="inside":
        require(d.get("survey_faces") and spec["paint"]=="partitions","Inside length requires a verified inside survey and partitions only")
    return spec


def ledger(d):
    rooms = {r["id"]: Polygon(r["polygon"]) for r in d["spaces"]}
    m = measure(d)
    spec=policy(d)
    walls = {}
    h = d["height"]
    for w in d["walls"]:
        k = w["id"]
        axis = LineString([w["a"], w["b"]])
        adjacent = {
            key: r.boundary.intersection(axis).length
            for key, r in rooms.items()
            if r.boundary.intersection(axis).length > 0
        }
        length = axis.length
        faces = sum(adjacent.values()) / length
        require(
            abs(faces - round(faces)) < 1e-7 and round(faces) in (1, 2),
            "Check adjacency " + k,
        )
        faces = round(faces)
        voids = [
            dict(
                id=o["id"],
                offset_mm=o["offset"],
                width_mm=o["width"],
                height_mm=o["height"],
                each_m2=round(o["width"] * o["height"] / 1e6, 9),
            )
            for o in d["openings"]
            if o["wall"] == k
        ]
        billed=spec["paint"]=="all" or faces==2
        paint_length=length
        if billed and spec["length"]=="inside":
            face=Polygon(d["survey_faces"]["shell"])
            extent=axis.intersection(face)
            require(extent.geom_type=="LineString" and extent.length>0,"Partition outside measured face")
            paint_length=extent.length
            from shapely.ops import substring
            for v in voids:
                require(face.covers(substring(axis,v["offset_mm"],v["offset_mm"]+v["width_mm"])),"Opening outside measured span")
        gross = paint_length * h / 1e6
        cut = sum(v["each_m2"] for v in voids)
        net = (gross - cut) * faces
        require(net >= 0, "Excess void area " + k)
        walls[k] = dict(
            a=w["a"],
            b=w["b"],
            thickness_mm=w["thickness"],
            length_mm=length,
            height_mm=h,
            adjacent_mm=adjacent,
            faces=faces,
            openings=voids,
            gross_each_m2=round(gross, 9),
            deduction_each_m2=round(cut, 9),
            net_finish_m2=round(net, 6),
            material_code=w.get("material"),
            formula=f"({paint_length:g} × {h:g} / 1000000 − {cut:g}) × {faces}",
        )
        if "quantity_policy" in d:
            walls[k].update(billed=billed,finish_length_mm=paint_length)
    lines = []

    def add(k, material, qty, ids, rule):
        rate, ref = basis(d, material)
        lines.append(
            dict(
                key=k,
                material=material,
                quantity_m2=qty,
                component_ids=ids,
                basis=rule,
                rate=rate,
                rate_evidence=ref,
                cost=None if rate is None else money(D(str(qty)) * D(str(rate))),
            )
        )

    for r in d["spaces"]:
        key = r["id"]
        qty = rooms[key].area / 1e6
        require(
            m["rooms"][key]["axis_m2"] is not None
            and math.isclose(m["rooms"][key]["axis_m2"], qty, abs_tol=0.000001),
            "Axis face not measured",
        )
        if spec["floor"]=="net":
            qty=m["rooms"][key]["net_m2"]
            require(qty is not None,"Net area not confirmed "+key)
        add("F-" + key, r["floor"], round(qty, 6), [key], spec["floor"]+"_area_m2")
    charged={k:v for k,v in walls.items() if v.get("billed",True)}
    require(charged,"No eligible painted walls")
    add(
        "W-PAINT",
        "paint",
        round(sum(v["net_finish_m2"] for v in charged.values()), 6),
        list(charged),
        "partitions_"+spec["length"]+"_less_full_door_rectangles" if spec["paint"]=="partitions" else "internal_faces_less_full_door_rectangles",
    )
    missing = [r["material"] for r in lines if r["cost"] is None]
    return dict(
        project_id=d["project_id"],
        revision=d["revision"],
        input_sha256=digest(d),
        currency=d["currency"],
        scope="concept_surfaces_only",
        walls=walls,
        rooms=m["rooms"],
        bill=lines,
        missing_rates=missing,
        total=None if missing else money(sum(D(str(r["cost"])) for r in lines)),
    )


def verify_ledger(root, d):
    path = root / "studio"
    q = ledger(d)
    require(q == load(path / "takeoff.json"), "Stale quantity ledger")
    estimate = load(path / "estimate.json")
    rows = estimate["lines"]
    with (path / "quantities.csv").open(encoding="utf-8-sig", newline="") as f:
        csvrows = list(csv.reader(f))[1:]
    with (path / "wall_faces.csv").open(encoding="utf-8-sig", newline="") as f:
        wallrows = list(csv.reader(f))[1:]
    require(len(wallrows) == len(q["walls"]), "Wrong wall count")
    for row, (key, w) in zip(wallrows, q["walls"].items()):
        require(
            len(row) == 6
            and row[0] == key
            and all(
                abs(float(x) - y) < 1e-6
                for x, y in zip(
                    row[1:],
                    [
                        w[k]
                        for k in (
                            "length_mm",
                            "height_mm",
                            "faces",
                            "deduction_each_m2",
                            "net_finish_m2",
                        )
                    ],
                )
            ),
            "Wall ledger mismatch " + key,
        )
    require(len(rows) == len(q["bill"]) == len(csvrows), "Wrong bill length")

    def num(cell):
        return None if cell == "" else float(cell)

    for expected, a, b in zip(q["bill"], rows, csvrows):
        k = expected["key"]
        require(
            k == a["key"] == b[0]
            and a["material"] == expected["material"]
            and len(b) == 6
            and b[1] == a["label"]
            and b[5] == a["formula"],
            "BOQ line " + k,
        )
        require(a.get("rate_evidence") == expected["rate_evidence"], "Price basis " + k)
        for field, column, comparison in [
            ("m2", 2, "quantity_m2"),
            ("rate", 3, "rate"),
            ("cost", 4, "cost"),
        ]:
            require(
                a[field] == num(b[column]) == expected[comparison],
                "BOQ mismatch " + k + "/" + field,
            )
    require(
        estimate["metrics"]["estimate"] == q["total"]
        and estimate["metrics"]["paint_m2"]==q["bill"][-1]["quantity_m2"]
        and estimate["metrics"]["currency"] == d["currency"],
        "Estimate total",
    )
    return q
