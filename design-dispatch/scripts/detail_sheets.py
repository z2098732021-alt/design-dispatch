"""Dimensioned wall elevations and assembly sections for the single-storey study route."""

from pathlib import Path
import html, sys
import ezdxf
from ezdxf import units, zoom
from ezdxf.enums import TextEntityAlignment
from shapely import Polygon

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spatial import load, save, positive, require
from review_policy import snapshot

COLORS = {"ELEVATION": 7, "DOOR": 5, "LAYER": 3, "NOTE": 7, "DIMENSION": 8}


def profiles(d, q):
    specs = d.get("assemblies", {})
    require(set(specs) <= set(q["walls"]), "Unknown wall in assembly specification")
    out = {}
    for k, w in q["walls"].items():
        spec = specs.get(k)
        if not spec:
            continue
        require(
            isinstance(spec.get("source"), str)
            and spec["source"].strip()
            and spec.get("layers"),
            "Assembly source and layers required",
        )
        require(
            spec.get("material_code") == w["material_code"],
            "Review assembly for changed wall material " + k,
        )
        a = 0
        layers = []
        for layer in spec["layers"]:
            t = layer["thickness_mm"]
            require(
                positive(t) and layer.get("name") and layer["name"].isprintable(),
                "Invalid assembly " + k,
            )
            layers.append(dict(name=layer["name"], start_mm=a, end_mm=a + t))
            a += t
        require(abs(a - w["thickness_mm"]) < 0.001, "Assembly thickness mismatch " + k)
        out[k] = dict(source=spec["source"], layers=layers)
    return out


def geometry(d, q):
    profiles_by_id = profiles(d, q)
    polys = []
    notes = []
    guides = []
    cursor = 0

    def rect(layer, k, x, y, W, H):
        polys.append((layer, k, [(x, y), (x + W, y), (x + W, y + H), (x, y + H)]))

    def dim(x, y, u, v, label):
        vertical = x == u
        tick = 70
        guides.extend(
            [
                [(x, y), (u, v)],
                [(x - tick, y - tick), (x + tick, y + tick)],
                [(u - tick, v - tick), (u + tick, v + tick)],
            ]
        )
        notes.append(
            (
                label,
                (x + u) / 2 - (145 if vertical else 0),
                (y + v) / 2 + (0 if vertical else 132),
                110,
            )
        )

    for k, w in q["walls"].items():
        length, h = w["length_mm"], w["height_mm"]
        rect("ELEVATION", k, 0, cursor, length, h)
        dim(0, cursor - 330, length, cursor - 330, f"{length:g}")
        dim(-400, cursor, -400, cursor + h, f"{h:g}")
        notes.append(
            (
                f"{k}  /  {d['revision']}  /  A({w['a'][0]:g}, {w['a'][1]:g}) - B({w['b'][0]:g}, {w['b'][1]:g})   t={w['thickness_mm']:g} mm",
                length / 2,
                cursor + h + 880,
                145,
            )
        )
        for door in w["openings"]:
            x, b, z = door["offset_mm"], door["width_mm"], door["height_mm"]
            rect("DOOR", door["id"], x, cursor, b, z)
            notes.append(
                (
                    f"{door['id']}  {b:g} x {z:g}",
                    x + b / 2,
                    cursor + z / 2,
                    min(115, b / 18),
                )
            )
            dim(x, cursor + h + 280, x + b, cursor + h + 280, f"{b:g}")
            if x >= 500:
                notes.append(
                    (f"x={x:g}", x + b / 2, cursor + z * 0.32, min(96, b / 14))
                )
        if k in profiles_by_id:
            xx = length + 1200
            notes.append(
                (
                    f"SECTION {k}   {w['thickness_mm']:g} mm",
                    xx + 950,
                    cursor + h * 0.80,
                    132,
                )
            )
            for i, layer in enumerate(profiles_by_id[k]["layers"]):
                start = layer["start_mm"]
                t = layer["end_mm"] - start
                rect(
                    "LAYER",
                    k + "-" + str(i + 1),
                    xx + start,
                    cursor + h * 0.15,
                    t,
                    h * 0.5,
                )
                notes.append(
                    (
                        f"{i + 1:02d}   {t:g} mm",
                        xx + 1100,
                        cursor + h * 0.63 - i * 195,
                        110,
                    )
                )
        cursor -= h + 2050
    return polys, notes, guides


def write_dxf(path, d, q):
    doc = ezdxf.new("R2018", setup=True)
    doc.units = units.MM
    doc.appids.new("DD_DETAIL")
    for layer, color in COLORS.items():
        doc.layers.new(layer, dxfattribs={"color": color})
    model = doc.modelspace()
    polys, notes, guides = geometry(d, q)
    for layer, key, ring in polys:
        obj = model.add_lwpolyline(ring, close=True, dxfattribs={"layer": layer})
        obj.set_xdata("DD_DETAIL", [(1000, key), (1000, d["revision"])])
    for text, x, y, size in notes:
        model.add_text(text, height=size, dxfattribs={"layer": "NOTE"}).set_placement(
            (x, y), align=TextEntityAlignment.MIDDLE_CENTER
        )
    for a, b in guides:
        model.add_line(a, b, dxfattribs={"layer": "DIMENSION"})
    zoom.extents(model, factor=1.1)
    require(not path.exists(), "Choose a new drawing")
    doc.saveas(path)


def check_dxf(path, d, q):
    doc = ezdxf.readfile(path)
    require(doc.units == units.MM, "Elevation units")
    expected, notes, guides = geometry(d, q)
    lookup = {(layer, k): Polygon(ring) for layer, k, ring in expected}
    seen = set()
    model = doc.modelspace()
    objects = list(model.query("LWPOLYLINE"))
    require(len(objects) == len(expected), "Elevation schedule count")
    for obj in objects:
        tags = [t.value for t in obj.get_xdata("DD_DETAIL")]
        require(
            obj.closed and len(tags) == 2 and tags[1] == d["revision"],
            "Unbound elevation entity",
        )
        key = (obj.dxf.layer, tags[0])
        actual = Polygon(list(obj.get_points("xy")))
        require(
            key not in seen
            and key in lookup
            and actual.is_valid
            and lookup[key].symmetric_difference(actual).area < 0.001,
            "Elevation changed " + str(key),
        )
        seen.add(key)
    actual_notes = sorted(
        (e.dxf.text, round(e.dxf.align_point.x, 4), round(e.dxf.align_point.y, 4))
        for e in model.query("TEXT")
    )
    require(
        actual_notes == sorted((t, round(x, 4), round(y, 4)) for t, x, y, _ in notes),
        "Elevation dimensions changed",
    )
    require(len(model.query("LINE")) == len(guides), "Dimension guides changed")
    return dict(
        revision=d["revision"], polygons=len(seen), dimensions=len(notes), units="mm"
    )


def drawing(d, q):
    esc = lambda v: html.escape(str(v))
    specs = profiles(d, q)
    body = [
        f'<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>墙体与计量 · {esc(d["revision"])}</title><style>body{{font:16px/1.65 system-ui;color:#193d38;background:#faf9f5;max-width:1020px;margin:3% auto;padding:0 18px}}article{{break-inside:avoid;padding:12px 0 25px;border-top:1px solid #91a59e}}svg{{width:100%;max-height:425px;background:#f1f2ea}}small{{color:#55645e}}h2{{font-size:22px}}p{{margin:.6em 0}}a{{color:inherit}}text{{fill:#193d38}}@page{{size:A3 landscape}}</style><h1>{esc(d["project"])}　/　{esc(d["revision"])}</h1><p>墙面展开与构造讨论稿　·　单位 mm　·　按墙轴起点至终点绘制</p><p><a href="details.dxf">下载 1∶1 几何图</a>　<a href="../studio/takeoff.json">查看取价与算量依据</a></p>'
    ]
    for k, w in q["walls"].items():
        width, height = w["length_mm"], w["height_mm"]
        scale = min(830 / width, 265 / height)
        border = 85
        floor = 68 + height * scale
        body.append(
            f'<article><h2>{esc(k)}　{esc(w["a"])} → {esc(w["b"])}　/　厚 {w["thickness_mm"]:g}</h2><svg viewBox="0 0 1000 {floor + 70}"><rect x="85" y="68" width="{width * scale}" height="{height * scale}" fill="#e6d6bc" stroke="#193d38" stroke-width="2"/><text x="85" y="39">轴长 {width:g} mm</text><text x="64" y="{68 + height * scale / 2}" text-anchor="end">{height:g}</text>'
        )
        for door in w["openings"]:
            left = border + door["offset_mm"] * scale
            b, z = door["width_mm"] * scale, door["height_mm"] * scale
            body.append(
                f'<rect x="{left}" y="{floor - z}" width="{b}" height="{z}" fill="#fffef9" stroke="#193d38" stroke-width="2"/><path d="M{left} {floor}l{b} -{z}M{left} {floor - z}l{b} {z}" stroke="#b7c3bb"/><text x="{left + b / 2}" y="{floor + 28}" text-anchor="middle">{esc(door["id"])}</text>'
            )
        body.append("</svg>")
        for o in w["openings"]:
            body.append(
                f"<p>{esc(o['id'])}　距起点 {o['offset_mm']:g} mm，洞宽 {o['width_mm']:g} × 高 {o['height_mm']:g}，每面扣 {o['each_m2']:g} ㎡。</p>"
            )
        body.append(
            f"<p>{'涂饰计量' if 'billed' not in w else '计入涂饰' if w['billed'] else '不计价，供复核'}　{w['formula']} = <b>{w['net_finish_m2']:g} ㎡</b></p>"
        )
        if k in specs:
            spec = specs[k]
            body.append(
                f'<p>分层依据　{esc(spec["source"])}</p><svg viewBox="0 0 1000 94">'
            )
            for i, layer in enumerate(spec["layers"]):
                ratio = 830 / w["thickness_mm"]
                x = border + layer["start_mm"] * ratio
                dx = (layer["end_mm"] - layer["start_mm"]) * ratio
                fill = ["#c99a68", "#becdc2", "#e4c4a2"][i % 3]
                body.append(
                    f'<rect x="{x}" y="12" width="{dx}" height="68" fill="{fill}" stroke="#193d38"/><text x="{x + dx / 2}" y="51" text-anchor="middle">{i + 1:02d}</text>'
                )
            body.append("</svg><ol>")
            for l in spec["layers"]:
                body.append(
                    f"<li>{esc(l['name'])}　{l['end_mm'] - l['start_mm']:g} mm</li>"
                )
            body.append("</ol>")
        else:
            body.append("<small>本墙未提供构造分层，保留实测或输入总厚度。</small>")
        body.append("</article>")
    body.append(
        "<p>仅核对几何尺寸和概念饰面量。未计门套、侧壁、损耗或其他工种。连接、洞口加固、防火、隔声和实际材料系统均须专项核定。</p></html>"
    )
    return "".join(body)


def native_check(root, d, binary, cache):
    import tempfile, shutil
    from extensions import session

    path = root / "technical"
    with (
        session("dwg", cache, binary) as (exe, mod),
        tempfile.TemporaryDirectory() as tmp,
    ):
        source = Path(tmp) / "details.dxf"
        dwg = Path(tmp) / "details.dwg"
        check = Path(tmp) / "reopened.dxf"
        shutil.copyfile(path / "details.dxf", source)
        mod.dxf_to_dwg(source, dwg, executable=exe)
        mod.dwg_to_dxf(dwg, check, executable=exe)
        proof = check_dxf(check, d, load(root / "studio/takeoff.json"))
        with dwg.open("rb") as f, (path / "details.dwg").open("xb") as out:
            shutil.copyfileobj(f, out)
        save(
            path / "dwg.json",
            dict(
                proof,
                sha256=snapshot(dwg)["sha256"],
                method="Core Console save, reopen and DXFOUT",
            ),
        )


def create(root, d):
    q = load(root / "studio/takeoff.json")
    out = root / "technical"
    out.mkdir()
    write_dxf(out / "details.dxf", d, q)
    (out / "walls.html").write_text(drawing(d, q), encoding="utf8")
    save(out / "readback.json", check_dxf(out / "details.dxf", d, q))


def verify(root, d, q):
    folder = root / "technical"
    if (folder / "details.dwg").exists() or (folder / "dwg.json").exists():
        proof = load(folder / "dwg.json")
        require(
            proof["sha256"] == snapshot(folder / "details.dwg")["sha256"]
            and all(proof[k] == v for k, v in load(folder / "readback.json").items()),
            "DWG detail evidence changed",
        )
    require(
        load(folder / "readback.json") == check_dxf(folder / "details.dxf", d, q),
        "Technical readback mismatch",
    )
    require(
        (folder / "walls.html").read_text(encoding="utf8") == drawing(d, q),
        "Technical view differs",
    )
