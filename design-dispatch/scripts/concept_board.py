"""Offline, same-scale architectural comparison sheet. Escaped external text, no network resources."""

from html import escape
from shapely import Polygon, LineString, box
from layout import _rect, _door_data


def e(value):
    return escape(str(value), quote=True)


def points(seq):
    return " ".join(f"{x:.2f},{y:.2f}" for x, y in seq)


def plan_svg(doc, row, key):
    from concepts import walls_with_cuts

    x0, y0, x1, y1 = Polygon(doc["shell"]).bounds
    w, h = x1 - x0, y1 - y0
    s = max(w / 400, h / 288)

    def xy(x, y):
        return (224 + (x - (x0 + x1) / 2) / s, 166 - (y - (y0 + y1) / 2) / s)

    def pts(seq):
        return points([xy(*p) for p in seq])

    a = [
        f'<svg viewBox="0 0 448 350" role="img" aria-label="{e(row["organization"])} 平面与路径">'
    ]
    for u, r in row["rooms"].items():
        color = "#ecd5b6" if u == "meeting" else "#d6e7e2"
        a.append(f'<polygon points="{pts(r["polygon"])}" fill="{color}"/>')
    for r in row["rooms"].values():
        doors, errors = _door_data(
            doc, Polygon(r["polygon"]), row["metrics"]["clearance_mm"]
        )
        if errors:
            raise ValueError(str(errors))
        for door in doors:
            a.append(
                f'<polygon points="{pts(door["apron"].exterior.coords)}" stroke="#655c51" stroke-dasharray="3 3" stroke-width="1.1" fill="white" fill-opacity=".18"/>'
            )
    for wll, line in walls_with_cuts(doc):
        a.append(
            f'<polyline points="{pts(line.coords)}" stroke="#293d40" stroke-width="{wll["thickness"] / s:.2f}" fill="none" />'
        )
    for col in doc["columns"]:
        a.append(f'<polygon points="{pts(col["polygon"])}" fill="#293d40"/>')
    for f in doc["layout_solution"]["fixtures"]:
        x, y, u, v = _rect(f).bounds
        px, py = xy(x, v)
        chair = f["kind"].endswith("chair")
        fill = "#789689" if chair else "#fffdf7"
        if chair and f["kind"] == "meeting_chair":
            fill = "#b76d42"
        a.append(
            f'<rect x="{px}" y="{py}" width="{(u - x) / s}" height="{(v - y) / s}" rx="{6 if chair else 2}" stroke="#455554" stroke-width="1" fill="{fill}"/>'
        )
    for segment in row["frontage"]:
        a.append(
            f'<polyline stroke="#08726c" stroke-width="5" points="{pts([(x, y + 140) for x, y in segment])}"/>'
        )
    for role, color, dash in [
        ("staff", "#00685f", "6 4"),
        ("visitor", "#ac481f", "none"),
    ]:
        route = LineString(row["key_routes"][role]).simplify(0)
        seq = pts(route.coords)
        other = Polygon(
            row["rooms"]["meeting" if role == "staff" else "office"]["polygon"]
        )
        conflict = route.intersection(other)
        for portion in getattr(conflict, "geoms", [conflict]):
            if portion.length:
                a.append(
                    f'<polyline class="{role}" stroke="#ffb537" opacity=".7" fill="none" stroke-width="9" points="{pts(portion.coords)}"/>'
                )
        x, y = xy(*route.coords[-1])
        a.append(
            f'<g class="{role}" fill="none" stroke="{color}" stroke-linejoin="round"><polyline points="{seq}" stroke-width="{row["metrics"]["clearance_mm"] / s}" opacity=".12" stroke-linecap="round"/><polyline points="{seq}" stroke-width="2.7" stroke-dasharray="{dash}"/><circle cx="{x}" cy="{y}" r="4" stroke-width="2" fill="#fff"/></g>'
        )
    for lamp in row["lights"]:
        x, y = xy(*lamp["xyz_mm"][:2])
        color = {"ambient": "#24599e", "task": "#942669", "accent": "#9a5607"}[
            lamp["layer"]
        ]
        a.append(
            f'<g class="lamp"><circle cx="{x}" cy="{y}" r="6" stroke="{color}" stroke-width="2" fill="white"/><path d="M{x - 3} {y}h6M{x} {y - 3}v6" stroke="{color}" stroke-width="2"/></g>'
        )
    entry = doc["entrances"][0]
    x, y = xy(*LineString([entry["a"], entry["b"]]).centroid.coords[0])
    a.append(
        f'<circle cx="{x}" cy="{y}" r="5" fill="#223034" stroke="white" stroke-width="1.5"/>'
    )
    a.append(
        f'<path d="M24 329h{2000 / s} M24 325v8 M{24 + 1000 / s} 325v8 M{24 + 2000 / s} 325v8" stroke="#223034" fill="none"/><text x="{31 + 2000 / s}" y="333">2 m</text><path d="M408 337l4 -16 4 16 -4 -4z" fill="#223034"/><text x="422" y="334">N</text></svg>'
    )
    return "".join(a)


def axon(doc, row):
    from concepts import walls_with_cuts

    x0, y0, x1, y1 = Polygon(doc["shell"]).bounds
    size = (x1 - x0) + (y1 - y0)
    scale = min(394 / size, 185 / (size * 0.42 + 1800))

    def pt(x, y, z=0):
        u, v = x - x0, y - y0
        return (
            224 + ((u - v) - ((x1 - x0) - (y1 - y0)) / 2) * scale,
            200 - ((u + v) * 0.42 + z) * scale,
        )

    a = [
        '<svg class="axon" viewBox="0 0 448 218" role="img" aria-label="从西南上方向内看的空间剖轴测">'
    ]

    def face(seq, color, stroke="#4c5b59"):
        a.append(
            f'<polygon points="{points(seq)}" fill="{color}" stroke="{stroke}" stroke-width=".65" stroke-linejoin="round"/>'
        )

    for u, r in row["rooms"].items():
        face([pt(*p) for p in r["polygon"]], "#edcfaa" if u == "meeting" else "#bbd3c9")
    boxes = []
    for wall, axis in walls_with_cuts(doc):
        p = axis.buffer(wall["thickness"] / 2, cap_style=2)
        height = (
            1350
            if not wall.get("locked")
            else (1050 if axis.centroid.x == x1 or axis.centroid.y == y1 else 160)
        )
        boxes.append((p, height, ("#f9f3e9", "#d8cabb", "#b7b7aa")))
    for c in doc["columns"]:
        boxes.append((Polygon(c["polygon"]), 1600, ("#657271", "#485a59", "#344442")))
    for f in doc["layout_solution"]["fixtures"]:
        p = _rect(f)
        if f["kind"].endswith("chair"):
            boxes.append((p, 450, ("#7d9c90", "#577a70", "#3c655b")))
            x, y, u, v = p.bounds
            back = {
                "south": box(x, v - 62, u, v),
                "north": box(x, y, u, y + 62),
                "west": box(u - 62, y, u, v),
                "east": box(x, y, x + 62, v),
            }
            if f["facing"] in back:
                boxes.append(
                    (back[f["facing"]], 820, ("#739187", "#507466", "#345b50"))
                )
        else:
            boxes.append((p, 740, ("#fff7e8", "#dcb98c", "#b99068")))
    for shape, z, color in sorted(boxes, key=lambda t: sum(t[0].bounds), reverse=True):
        coords = list(shape.exterior.coords)
        for p, q in zip(coords, coords[1:]):
            mid = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
            if sum(mid) < sum(shape.centroid.coords[0]):
                face(
                    [pt(*p), pt(*q), pt(*q, z), pt(*p, z)],
                    color[1] if p[0] == q[0] else color[2],
                )
        face([pt(*p, z) for p in coords], color[0])
    return "".join(a) + "</svg>"


STYLE = """
*{box-sizing:border-box}body{margin:0;color:#1c3535;background:#faf9f5;font:15px/1.6 "Segoe UI","Microsoft Yahei",sans-serif}
main{max-width:1580px;margin:auto;padding:36px 4vw 50px}header,.bar,.title,.lead{display:flex;gap:1rem;justify-content:space-between;align-items:center;flex-wrap:wrap}
header{border-bottom:2px solid #203d3b;padding-bottom:14px}h1,h2,h3,p{margin:0}h1{font:600 clamp(27px,3vw,50px)/1.3 "Songti SC",SimSun,serif;letter-spacing:.04em}
small,.meta,svg text{font-size:12px;letter-spacing:.08em;fill:#254342;color:#46605c}small{display:block}
h2{font-size:20px;font-weight:600}h3{font-size:16px;margin-top:12px}b,em{font-style:normal;font-weight:600}
.lead{padding:20px 0;align-items:start}.lead p{flex:1 1 420px}nav{display:flex;gap:1rem;flex-wrap:wrap;align-items:center}
.bar{padding:12px 0;border-block:1px solid #b2c2bb;font-size:13px}label{cursor:pointer}input{accent-color:#145d52;vertical-align:middle}
.guest{color:#a43f14}.worker{color:#00685f}.grid{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));gap:24px}
article{min-width:0;margin-top:20px;border-top:4px solid #335d57}.title{padding:10px 0;gap:4px}.letter{font:italic 32px Georgia,serif;color:#92512c}
svg{width:100%;display:block;background:#f2f1ea}svg.axon{margin:8px 0;background:#f5f4ef}
dl{display:grid;grid-template-columns:1fr 1fr;margin:10px 0 12px;gap:4px 14px;font-size:13px;font-variant-numeric:tabular-nums}
dl div{display:flex;justify-content:space-between;gap:3px;border-bottom:1px solid #d6dcd6;flex-wrap:wrap;padding:5px 0}dd{margin:0;font-weight:600}
article p{font-size:14px;margin-top:6px}.risk{color:#87411c}section{border-top:1px solid #859c92;padding-top:18px;margin-top:22px}
.notes{display:grid;grid-template-columns:repeat(2,1fr);gap:16px 40px;font-size:14px}footer{margin-top:20px;color:#45605c;font-size:13px}
.lamp,body:has(#v:not(:checked)) .visitor,body:has(#s:not(:checked)) .staff{display:none}body:has(#l:checked) .lamp{display:inline}
@media(max-width:1020px){.grid,.notes{grid-template-columns:1fr 1fr}.grid article{max-width:670px}}
@media(max-width:720px){main{padding:22px 16px}.grid,.notes{grid-template-columns:1fr}.grid{gap:8px}.meta{letter-spacing:0}}
@page{size:A3 landscape;margin:11mm}@media print{body{background:white}main{padding:0;zoom:.94}article{break-inside:avoid}.grid{grid-template-columns:repeat(var(--n),minmax(0,1fr))}nav input{display:none}svg{max-height:265px}.axon{max-height:150px}section{break-inside:avoid;margin-top:12px;padding-top:8px}body{font-size:14px;line-height:1.38}h1{font-size:32px}.lead{padding:10px 0}.bar{padding:6px 0}article{margin-top:12px}dl{margin:6px 0;gap:2px 12px}h3{margin-top:4px}.notes,article p,footer{font-size:13px}footer{margin-top:10px}.title{padding:5px 0}nav{gap:8px}}
"""


def board(source, rows, docs, blind):
    b = source["brief"]
    name = "办公空间 · 匿名评阅" if blind else source["project"]
    html = [
        f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(name)}</title><style>{STYLE}</style><body><main style="--n:{len(rows)}"><header><h1>{e(name)}</h1><div class="meta">空间方案比较　/　{e(source["revision"])}　·　待审阅</div></header>',
        f'<div class="lead"><p><small>场地条件</small>{e(b["site"])}</p><p><small>设计要求</small>{e(b["intent"])}</p></div>',
        '<div class="bar"><nav><label class="guest"><input id="v" type="checkbox" checked> 访客实线</label><label class="worker"><input id="s" type="checkbox" checked> 员工虚线</label><label><input id="l" type="checkbox"> 灯位</label></nav>',
        f'<span>● 入口　○ 最远席位接近点　黄带为跨区穿行　虚框为门前预留　深绿为北界　线带宽 {e(b["clearance_mm"])} mm</span></div><div class="grid">',
    ]
    for (key, r), doc in zip(rows.items(), docs):
        m = r["metrics"]
        html.append(
            f'<article><div class="title"><h2><span class="letter">{key}</span>　{e(r["organization"])}</h2><span class="meta">{e(r["concept"])}</span></div>'
        )
        html.append(plan_svg(doc, r, key))
        html.append("<dl>")
        for label, value in [
            ("访谈净面积", f"{r['areas']['meeting']:.2f} ㎡"),
            ("办公净面积", f"{r['areas']['office']:.2f} ㎡"),
            ("访客最远", f"{m['visitor_m']:.2f} m"),
            ("员工最远", f"{m['staff_m']:.2f} m"),
            ("北界长度", f"{m['office_north_continuous_m']:.2f} m"),
            ("通路复核", f"{m['seats']} 席"),
        ]:
            html.append(f"<div><dt>{label}</dt><dd>{value}</dd></div>")
        html.append(
            f'</dl><p>{e(r["strategy"])}</p><p class="risk">{e(r["tradeoff"])}</p>'
        )
        html.append(axon(doc, r))
        html.append(
            f"<small>西南剖轴测　/　家具与墙体示意</small><p>{e(r['form'])}</p></article>"
        )
    html.append('</div><section class="notes"><div><h2>比较依据</h2>')
    for ref in b["references"]:
        html.append(f"<h3>{e(ref['title'])}</h3><p>{e(ref['observation'])}</p>")
    html.append(
        "<p>北界取扣除入口后的最长连续线段。未提供窗墙比、遮挡或实测照度，暂以边长比较。</p></div><div><h2>材料与灯光</h2>"
    )
    first = next(iter(rows.values()))
    for u, r in first["rooms"].items():
        html.append(
            f"<h3>{e(r['name'])} · {e(r['seats'])} 席 · 最低净面积 {e(r['min_net_m2'])} ㎡</h3><p>{e(first['finishes'][u]['surface'])}。</p>"
        )
    html.append(
        "<p>门槛齐平，复核防火、耐磨与吸声样板。打开灯位可见蓝色基础光 3500 K、紫色桌面光（办公 4000 K、访谈 3000 K）及赭色门侧光 3000 K。点位仅供布置讨论，待核灯具配光、碰撞与眩光。</p></div></section>"
    )
    html.append(
        f"<footer>各平面同向同尺度。按 {e(b['clearance_mm'])} mm 复核入口到每席的通路，图示各组已验证路线中最长的一条。色带表示校核宽度，未测最大净宽。门扇型号与开向待定。暂未判断疏散、无障碍或其他规范符合性。轴测为截短墙体的示意图。请先确认动线和隐私取舍，再进入深化。</footer></main></body></html>"
    )
    return "".join(html)
