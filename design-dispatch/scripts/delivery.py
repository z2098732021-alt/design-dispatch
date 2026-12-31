"""Verify the deliverables specified in the brief, and their revision-level content."""

import hashlib, math, posixpath, struct, zipfile
from xml.etree import ElementTree as ET

from spatial import load, require

OUTPUTS = {
    "authoring/plan.dwg": "dwg",
    "technical/details.dwg": "native_details",
    "authoring/model.skp": "sdk",
    "release/presentation.pptx": "office",
    "release/axon.png": "blender",
    "release/studio.blend": "blender",
    "release/interior.png": "perspective",
    "release/interior.blend": "perspective",
    **dict.fromkeys(
        (
            "exchange/project.ifc",
            "exchange/project.dxf",
            "technical/details.dxf",
            "technical/walls.html",
            "technical/revision.html",
            "technical/revision.json",
            "authoring/plan.dxf",
            "authoring/model.obj",
            "release/index.html",
            "studio/quantities.csv",
            "studio/takeoff.json",
            "studio/estimate.json",
            "exchange/areas.json",
        )
    ),
}
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def required_files(doc):
    names = doc.get("required_outputs", [])
    require(
        isinstance(names, list)
        and all(isinstance(n, str) and n in OUTPUTS for n in names),
        "required_outputs must list supported deliverable paths",
    )
    require(len(set(names)) == len(names), "Duplicate required output")
    return {n: OUTPUTS[n] for n in names}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def net(row):
    if row["net_m2"] is not None:
        return f"{row['net_m2']:.4f}"
    upper = row["net_upper_m2"]
    return "待核" if upper is None else f"≤ {upper:.4f}"


def current(root):
    doc = load(root / "input.json")
    metrics = load(root / "studio/estimate.json")["metrics"]
    area = load(root / "exchange/areas.json")
    return dict(
        project_id=doc["project_id"],
        revision=doc["revision"],
        rooms=area["rooms"],
        estimate=metrics["estimate"],
        currency=metrics["currency"],
        clearance_mm=doc.get("layout_solution", {}).get("clearance_mm"),
        walls={w["id"]: [w["a"], w["b"]] for w in doc["walls"]},
    )


def png(path, w, h):
    with path.open("rb") as f:
        data = f.read(24)
    require(
        data[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        and struct.unpack(">II", data[16:]) == (w, h),
        path.name + " dimensions",
    )
    return digest(path)


def verify_views(root, doc, g):
    out = root / "release"
    images = {}
    for view, model, report, w, h in (
        ("axon", "studio", "blender", 1520, 960),
        ("interior", "interior", "interior", 1440, 900),
    ):
        image = out / (view + ".png")
        scene = out / (model + ".blend")
        proof = out / (report + "-readback.json")
        if not any(x.exists() for x in (image, scene, proof)):
            continue
        b = load(proof)
        require(
            b["revision"] == doc["revision"]
            and b["fixtures"] == sorted(f["id"] for f in g["fixtures"]),
            view + " revision or fixtures",
        )
        images[view] = png(image, w, h)
        require(
            images[view] == b["image_sha256"] and digest(scene) == b["model_sha256"],
            view + " scene or render changed",
        )
        if view == "interior":
            require(
                "axon" in images
                and b["view"] == "meeting"
                and len(b["camera"]) == 3
                and all(math.isfinite(v) for v in b["camera"])
                and b["camera"][2] == 1480
                and 20 <= b["lens"] <= 30,
                "Interior camera",
            )
            require(
                set(b["geometry"]) == {x["id"] for x in g["boxes"]},
                "Interior object count",
            )
            for box in g["boxes"]:
                actual = sorted(b["geometry"][box["id"]])
                expected = sorted(
                    [x, y, z] for x, y in box["polygon"] for z in (box["z0"], box["z1"])
                )
                require(
                    len(actual) == len(expected)
                    and all(math.dist(a, b) < 0.05 for a, b in zip(actual, expected)),
                    "Interior geometry " + box["id"],
                )
    return images


def slides(path):
    """Follow the actual slide order and picture references, excluding orphaned media."""
    with zipfile.ZipFile(path) as arc:
        require(
            len(set(arc.namelist())) == len(arc.namelist())
            and sum(i.file_size for i in arc.infolist()) <= 256 * 1024 * 1024,
            "Invalid presentation archive",
        )
        require(arc.testzip() is None, "PPTX CRC")

        def xml(name):
            return ET.fromstring(arc.read(name))

        def links(name):
            folder, file = posixpath.split(name)
            rels = xml(posixpath.join(folder, "_rels", file + ".rels"))
            return {
                e.get("Id"): posixpath.normpath(
                    posixpath.join(folder, e.get("Target"))
                ).lstrip("/")
                for e in rels
                if e.get("TargetMode") != "External"
            }

        pres = "ppt/presentation.xml"
        index = links(pres)
        files = [
            index[e.attrib[R + "id"]]
            for e in xml(pres).findall("./{*}sldIdLst/{*}sldId")
        ]
        require(len(files) == len(set(files)) and files, "Missing or duplicate slides")
        for name in files:
            part = xml(name)
            require(
                part.get("show", "1") not in ("false", "0"), "Hidden required slide"
            )
            texts = [v.text or "" for v in part.iter() if v.tag.endswith("}t")]
            rels = links(name)
            images = [
                hashlib.sha256(arc.read(rels[e.attrib[R + "embed"]])).hexdigest()
                for e in part.iter()
                if e.tag.endswith("}blip")
            ]
            yield part.find("./{*}cSld").get("name"), texts, images


def cover(doc,m):
    if doc.get("survey_faces"):
        from shapely import Polygon
        value=Polygon(doc["survey_faces"]["shell"]).area/1e6
        return f"{value:.2f} ㎡","室内外框面积"
    return f"{m['total_m2']:g} ㎡","轴线分区面积"


def verify_deck(path, doc, summary, images, ledger, est):
    pages = list(slides(path))
    rooms = doc["spaces"]
    walls = [(k, x) for k, x in ledger["walls"].items() if x["faces"] == 2]
    names = (
        ["空间概览", "家具与通行"]
        + ["面积复核"] * math.ceil(len(rooms) / 4)
        + (["室内视角"] if "interior" in images else [])
        + ["隔墙展开"] * len(walls)
        + ["材料选择"] * math.ceil(len(rooms) / 4)
        + ["饰面估算"] * math.ceil(len(est["lines"]) / 5)
    )
    require([a for a, _, _ in pages] == names, "Slide order or scope")
    group = {}
    for title, txt, pics in pages:
        require("STUDIO     /     " + doc["revision"] in txt, "Stale slide " + title)
        image = {"空间概览": "axon", "室内视角": "interior"}.get(title)
        require(
            pics == ([images[image]] if image in images else []),
            "Incorrect slide image " + title,
        )
        group.setdefault(title, []).append(txt)
    m = est["metrics"]
    require(
        doc["project"] in pages[0][1] and cover(doc,m)[0] in pages[0][1],
        "Cover metrics",
    )
    width = summary["current"]["clearance_mm"]
    if width:
        require(f"通行校核 {width:g} mm" in pages[1][1], "Route width on slide")
    for i, r in enumerate(rooms):
        a = summary["current"]["rooms"][r["id"]]
        txt = group["面积复核"][i // 4]
        require(
            all(v in txt for v in (r["name"], f"{a['axis_m2']:.2f}", net(a))),
            "Slide area " + r["id"],
        )
        require(
            any(
                r["name"] in t and f"{a['axis_m2']:,.2f}" in t
                for t in group["材料选择"][i // 4]
            ),
            "Finish area",
        )
    for (k, x), txt in zip(walls, group.get("隔墙展开", [])):
        require(
            k + "   /   隔墙立面" in txt
            and x["formula"] in txt
            and f"{x['net_finish_m2']:.2f} ㎡" in txt,
            "Wall takeoff on slide " + k,
        )

    def fmt(n):
        return f"{n:,.2f}" if n is not None else "待询价"

    for i, line in enumerate(est["lines"]):
        txt = group["饰面估算"][i // 5]
        require(
            all(
                v in txt
                for v in (
                    line["label"],
                    fmt(line["m2"]),
                    fmt(line["rate"]),
                    fmt(line["cost"]),
                    m["currency"] + "  " + fmt(m["estimate"]),
                )
            ),
            "Slide bill " + line["key"],
        )
    return len(pages)


def verify_delivery(root, doc, g):
    for name in required_files(doc):
        p = root / name
        require(p.is_file() and p.stat().st_size > 0, "Missing required output " + name)
    out = root / "release"
    data = load(out / "summary.json")
    require(data["current"] == current(root), "Summary revision or measures")
    if data.get("report") or (root/"technical/revision.json").is_file():
        from revision_report import verify as verify_table
        record=verify_table(root,doc)
        require(data["report"]==digest(root/"technical/revision.json"),"Revision report digest mismatch")
        before=record["previous"]
        if before:
            old=data["previous"]
            require(old and all(old[k]==before[k] for k in ("revision","project_id","walls","rooms","currency","clearance_mm")) and old["estimate"]==before["total"],"Mismatched comparison records")
    old = data["previous"]
    if old:
        require(
            old["project_id"] == doc["project_id"]
            and int(old["revision"][1:]) < int(doc["revision"][1:]),
            "Invalid comparison revision",
        )
    images = verify_views(root, doc, g)
    require(images == data["images"], "Presentation views missing or changed")
    deck = out / "presentation.pptx"
    require(deck.exists() == data["office"], "Presentation availability")
    if deck.exists():
        return verify_deck(
            deck,
            doc,
            data,
            images,
            load(root / "studio/takeoff.json"),
            load(root / "studio/estimate.json"),
        )
    return 0
