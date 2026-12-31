"""One writer per native session. All operations target a fresh staging directory."""

from __future__ import annotations
from pathlib import Path
from types import SimpleNamespace
from functools import partial
import copy
import subprocess
import tempfile
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extensions import session
from spatial import save, load, require, digest
from sync_compare import identify, changes, near, index, same_polygon
from managed_update import update_managed
from dxf_io import export_dxf, read_dxf
from ifc_io import export_ifc, read_ifc

FORMATS = ("dxf", "ifc", "dwg", "skp", "blend")


def blender(cmd, *, source=None, target=None, doc=None, cache=None):
    with session("blend", cache) as (exe, script), tempfile.TemporaryDirectory() as tmp:
        result = Path(tmp) / "read.json"
        argv = [
            exe,
            "--background",
            "--factory-startup",
            "--disable-autoexec",
            "--python",
            script,
            "--",
            cmd,
            "--output-json",
            result,
        ]
        if source:
            argv += ["--blend", source]
        if target:
            argv += ["--output-blend", target]
        if doc:
            path = Path(tmp) / "input.json"
            save(path, doc)
            argv += ["--json", path]
        p = subprocess.run(
            list(map(str, argv)),
            cwd=tmp,
            capture_output=True,
            timeout=240,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        require(
            result.is_file(),
            "Blender did not return a report. Check the installation and script permissions.",
        )
        report = load(result)
        require(
            p.returncode == 0 or (cmd == "read" and p.returncode == 2),
            "Blender " + cmd + " failed " + str(report.get("diagnostics"))[:400],
        )
        return report


def acad_tools(exe, module):
    return SimpleNamespace(
        dwg_to_dxf=partial(module.dwg_to_dxf, executable=exe),
        dxf_to_dwg=partial(module.dxf_to_dwg, executable=exe),
    )


def read_model(path, cache=None):
    path = Path(path).resolve(strict=True)
    fmt = path.suffix.lower()[1:]
    if fmt == "dxf":
        return read_dxf(path)
    if fmt == "ifc":
        return read_ifc(path)
    if fmt == "blend":
        return blender("read", source=path, cache=cache)
    if fmt == "skp":
        with session(fmt, cache) as (exe, mod):
            return mod.read_skp(path, dll=exe)
    require(fmt == "dwg", "Unknown file type")
    with session(fmt, cache) as (exe, mod), tempfile.TemporaryDirectory() as tmp:
        cad = acad_tools(exe, mod)
        staged = Path(tmp) / "input.dwg"
        shutil.copyfile(path, staged)
        target = Path(tmp) / "review.dxf"
        cad.dwg_to_dxf(staged, target)
        return read_dxf(target)


def export_model(doc, path, cache=None):
    fmt = path.suffix.lower()[1:]
    require(not path.exists(), "Existing native file")
    stamped = dict(doc, _sync_base=digest(doc))
    if fmt == "dxf":
        export_dxf(stamped, path)
    elif fmt == "ifc":
        export_ifc(stamped, path)
    elif fmt == "blend":
        blender("export", doc=stamped, target=path, cache=cache)
    elif fmt == "skp":
        with session(fmt, cache) as (exe, mod):
            mod.write_synthetic(stamped, path, dll=exe, extra_group=False)
    elif fmt == "dwg":
        with session(fmt, cache) as (exe, mod), tempfile.TemporaryDirectory() as tmp:
            cad = acad_tools(exe, mod)
            source = Path(tmp) / "drawing.dxf"
            dwg = Path(tmp) / "drawing.dwg"
            export_dxf(stamped, source)
            cad.dxf_to_dwg(source, dwg)
            with path.open("xb") as out, dwg.open("rb") as f:
                shutil.copyfileobj(f, out)
    else:
        raise ValueError("Invalid format")
    return reopen(doc, path, cache)


def reopen(doc, path, cache=None):
    fmt = path.suffix.lower()[1:]
    observed = read_model(path, cache)
    events, notes = changes(doc, observed, fmt)
    require(not events, fmt + " output differs: " + str(events))
    for key, s in observed.get("spaces", {}).items():
        require(
            same_polygon(s["polygon"], index(doc, "spaces")[key]["polygon"]),
            "Space readback differs: " + key,
        )
    if fmt == "blend":
        require(not notes, "Blender mesh needs reconciliation")
    return dict(
        discovered=True,
        connected=True,
        verified=True,
        notes=notes,
        objects={
            section: {
                k: {
                    field: v[field]
                    for field in (
                        "guid",
                        "door_guid",
                        "handle",
                        "step",
                        "parts",
                        "objects",
                        "object",
                        "marker_source",
                    )
                    if field in v
                }
                for k, v in observed.get(section, {}).items()
            }
            for section in ("walls", "openings", "columns", "spaces")
        },
    )


def native_baseline(d, observed):
    doc = copy.deepcopy(d)
    for section, keys in [
        ("walls", ("a", "b", "material")),
        ("openings", ("width", "offset")),
        ("spaces", ("polygon",)),
    ]:
        for name, item in observed.get(section, {}).items():
            entry = index(doc, section)[name]
            for key in keys:
                if not near(entry.get(key), item[key]):
                    entry[key] = item[key]
    return doc


def update_model(base, target, source, out, observed, report, cache=None):
    fmt = out.suffix.lower()[1:]
    current = native_baseline(base, observed)
    result = {}
    edits = report["changes"]
    hosts = {
        p.split("/")[0]
        if not p.endswith("/width")
        else index(target, "openings")[p.split("/")[0]]["wall"]
        for p in edits
    }
    require(len(hosts) == 1, "Only a single edited wall and its doors per revision")
    host = next(iter(hosts))
    final = index(target, "walls")[host]
    doors = {k: o for k, o in index(target, "openings").items() if o["wall"] == host}
    stamp = digest(target)
    if fmt in ("dxf", "dwg"):
        delta = {
            "walls": {host: {k: final.get(k) for k in ("a", "b", "material")}},
            "openings": {
                k: {"width": o["width"], "offset": o["offset"]}
                for k, o in doors.items()
                if k + "/width" in edits
            },
        }
        if fmt == "dwg":
            with session("dwg", cache) as (exe, mod):
                update_managed(
                    source, out, delta, target_doc=target, acad=acad_tools(exe, mod)
                )
        else:
            update_managed(source, out, delta, target_doc=target)
    elif fmt == "ifc":
        from merge_ifc import merge_ifc

        result = merge_ifc(source, out, current, target)["schema"]
    elif fmt == "skp":
        with session("skp", cache) as (exe, mod):
            wall = dict(
                final, height=final.get("height", target["height"]), _sync_base=stamp
            )
            api = mod.merge_wall(source, out, host, wall, doors, dll=exe)
            result = api["diagnostics"]["merge_check"]
            require(all(result.values()), "SketchUp preservation check failed")
    elif fmt == "blend":
        spaces = [
            k
            for k, r in index(target, "spaces").items()
            if not same_polygon(r["polygon"], index(base, "spaces")[k]["polygon"])
        ]
        rebuild = dict(walls=[host], openings=list(doors), spaces=spaces, columns=[])
        blender(
            "merge",
            source=source,
            target=out,
            doc=dict(target, _sync_base=stamp, _rebuild=rebuild),
            cache=cache,
        )
    else:
        raise ValueError("Invalid format")
    return dict(reopen(target, out, cache), merge=result)
