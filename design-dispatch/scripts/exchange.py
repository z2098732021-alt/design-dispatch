"""Prepare, measure and reopen project data without changing the original drawings."""

import argparse
import json
import sys
import tempfile
from pathlib import Path
from contextlib import nullcontext

sys.path.insert(0, str(Path(__file__).resolve().parent))
from review_policy import binding, guard, locate, snapshot
from spatial import check_fixed, fixed_index, load, measure, normalize, require, save


def survey(source, config):
    """Transfer measured, identifiable DXF records into a new document, retaining all diagnostics."""
    from dxf_io import read_dxf

    native = read_dxf(
        source,
        layer_map=config.get("layer_map"),
        unit_scale_to_mm=config.get("unit_scale_to_mm"),
    )
    doc = dict(
        project=config["project"],
        project_id=config["project_id"],
        revision=config.get("revision", "R1"),
        units="mm",
        height=config["height"],
        origin=dict(
            kind="dxf",
            sha256=snapshot(source)["sha256"],
            scale=native["unit_scale_to_mm"],
            layer_map=config.get("layer_map"),
        ),
        unresolved=list(native["diagnostics"]),
    )
    if native["levels"]:
        doc["levels"] = [
            {k: e[k] for k in ("id", "name", "elevation", "height")}
            for e in native["levels"].values()
        ]
    first = doc.get("levels", [{"id": "L1"}])[0]["id"]
    if native["shell"]:
        doc["shell"] = native["shell"]["polygon"]
    if native["holes"]:
        doc["holes"] = [p["polygon"] for p in native["holes"]]
    for kind, keys in {
        "columns": ["polygon", "material"],
        "entrances": ["a", "b"],
        "spaces": ["polygon", "name"],
        "walls": ["a", "b", "thickness", "material"],
        "openings": ["wall", "width", "height", "offset"],
    }.items():
        doc[kind] = []
        for key, e in native[kind].items():
            item = {k: e[k] for k in keys if e.get(k) is not None}
            item.update(
                id=key,
                source={
                    "handle": e["handle"],
                    "layer": e["layer"],
                    "guid": e.get("guid"),
                },
            )
            if kind != "openings":
                item["level"] = e.get("level") or first
            if kind in ("columns", "entrances", "walls"):
                item["locked"] = True
            if kind == "spaces":
                item["basis"] = config.get("area_basis", "zone")
            if (
                kind == "walls"
                and "thickness" not in item
                or kind == "openings"
                and not set(keys) <= item.keys()
            ):
                doc["unresolved"].append(
                    f"{kind}/{key} handle={e['handle']}: incomplete dimensions"
                )
                continue
            doc[kind].append(item)
    return normalize(doc)


def bridge(doc, directory):
    from ifc_io import export_ifc, verify_ifc
    from dxf_io import export_dxf, verify_dxf

    require(
        all(
            w.get("height", doc["height"])
            == next(l["height"] for l in doc["levels"] if l["id"] == w["level"])
            for w in doc["walls"]
            if "height" in w
        ),
        "Non-storey-height wall requires separate detailing",
    )
    for p in doc["spaces"]:
        if doc.get("holes"):
            from spatial import polygon

            gross = polygon(p["polygon"], p["id"], p.get("holes", []))
            for i, h in enumerate(doc["holes"]):
                require(
                    gross.intersection(polygon(h, f"/holes/{i}")).area < 0.001,
                    f"/spaces/{p['id']} needs explicit hole boundaries before IFC export",
                )
    dxf, ifc = directory / "project.dxf", directory / "project.ifc"
    di = export_dxf(doc, dxf)
    ii = export_ifc(doc, ifc)
    d = verify_dxf(doc, dxf)
    f = verify_ifc(doc, ifc)
    links = {}
    for kind in ("walls", "columns", "spaces", "openings", "entrances"):
        for key, entity in d[kind].items():
            physical = f.get(kind, {}).get(key, {})
            links[key] = dict(
                kind=kind,
                dxf=[dict(handle=entity["handle"], guid=entity["guid"])],
                ifc=[physical[k] for k in ("guid", "door_guid") if k in physical],
            )
    report = dict(
        revision=doc["revision"],
        links=links,
        unmapped=dict(dxf=di["unmapped"], ifc=ii["unmapped"]),
        files={p.name: snapshot(p)["sha256"] for p in (dxf, ifc)},
    )
    save(directory / "mapping.json", report)
    return report


def verify_directory(directory):
    from ifc_io import verify_ifc
    from dxf_io import verify_dxf

    doc = load(directory / "project.json")
    report = load(directory / "mapping.json")
    require(report["revision"] == doc["revision"], "Stale mapping")
    require(measure(doc) == load(directory / "areas.json"), "Measurement mismatch")
    require(
        fixed_index(doc) == load(directory / "fixed.json"), "Fixed component mismatch"
    )
    d = verify_dxf(doc, directory / "project.dxf")
    f = verify_ifc(doc, directory / "project.ifc")
    for name in ("project.ifc", "project.dxf"):
        require(
            snapshot(directory / name)["sha256"] == report["files"][name],
            "File changed " + name,
        )
    expected = set()
    for kind in ("walls", "columns", "spaces", "openings", "entrances"):
        for key, item in d[kind].items():
            expected.add(key)
            link = report["links"][key]
            obj = f.get(kind, {}).get(key, {})
            require(
                link["kind"] == kind
                and link["dxf"] == [dict(handle=item["handle"], guid=item["guid"])]
                and link["ifc"] == [obj[k] for k in ("guid", "door_guid") if k in obj],
                "Map mismatch " + key,
            )
    require(expected == set(report["links"]), "Extra mapping")
    return dict(
        revision=doc["revision"],
        readback=True,
        objects=len(expected),
        measurement=measure(doc)["status"],
    )


def run(a):
    if a.action == "verify":
        return verify_directory(a.source)
    if a.action == "inspect":
        if a.source.suffix.lower() == ".ifc":
            from ifc_io import read_ifc

            return read_ifc(a.source)
        from dxf_io import read_dxf

        return read_dxf(a.source, **(load(a.config) if a.config else {}))
    start = snapshot(a.source)
    config = load(a.config) if a.config else None
    if a.source.suffix.lower() == ".dxf":
        require(config, "DXF survey needs --config with project metadata and layer map")
        doc = survey(a.source, config)
    else:
        doc = normalize(load(a.source), config)
    if a.baseline:
        check_fixed(load(a.baseline), doc)
    result = measure(doc)
    if a.action == "measure":
        return result
    require(
        a.output is not None and not a.output.exists(), "Choose an unused output folder"
    )
    out = a.output.resolve()
    state = locate(a.state, a.source, out)
    if state and a.action == "exchange":
        from dispatch import state_check

        initial = state_check(state, doc)
    else:
        initial = None
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        candidate = Path(tmp) / "candidate"
        candidate.mkdir()
        save(candidate / "project.json", doc)
        save(candidate / "fixed.json", fixed_index(doc))
        save(candidate / "areas.json", result)
        if a.action == "exchange":
            bridge(doc, candidate)
            result["exchange"] = verify_directory(candidate)
        with guard(state) if state and a.action == "exchange" else nullcontext():
            if state and a.action == "exchange":
                require(initial == binding(state), "Review changed during exchange")
            require(
                snapshot(a.source) == start and not out.exists(),
                "Source or destination changed",
            )
            candidate.rename(out)
    return {"output": str(out), **result}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "action", choices=["prepare", "measure", "exchange", "verify", "inspect"]
    )
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path, nargs="?")
    for flag in ("config", "baseline", "state"):
        p.add_argument("--" + flag, type=Path)
    try:
        print(
            json.dumps(
                run(p.parse_args()), ensure_ascii=False, allow_nan=False, indent=2
            )
        )
    except Exception as exc:
        sys.exit("BLOCKED " + str(exc))
