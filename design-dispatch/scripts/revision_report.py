"""An auditable selection of measurements for a revision and its confirmed parent."""

import html
from shapely import Polygon, LineString, union_all
from spatial import digest, fixed_index, load, require, save


def survey_breakdown(doc, measured):
    if not doc.get("survey_faces"):
        return None
    face = Polygon(doc["survey_faces"]["shell"])
    parts = union_all(
        [
            LineString((w["a"], w["b"])).buffer(w["thickness"] / 2, cap_style=2)
            for w in doc["walls"]
        ]
    )
    floor = face.difference(parts)
    columns = union_all([Polygon(c["polygon"]) for c in doc["columns"]])
    result = dict(
        available_m2=face.area / 1e6,
        partition_m2=face.intersection(parts).area / 1e6,
        columns_m2=floor.intersection(columns).area / 1e6,
        net_m2=floor.difference(columns).area / 1e6,
    )
    require(
        all(r["net_m2"] is not None and not r["finish_mm"] for r in measured.values()),
        "Inside survey requires complete columns and measured finish faces",
    )
    require(
        abs(sum(r["net_m2"] for r in measured.values()) - result["net_m2"]) < 1e-6,
        "Inside area does not reconcile with partitions and columns",
    )
    return {k: round(v, 8) for k, v in result.items()}


def snapshot(root):
    doc = load(root / "input.json")
    area = load(root / "exchange/areas.json")
    ledger = load(root / "studio/takeoff.json")
    layouts = load(root / "interiors/layouts.json")
    best = next(
        v for v in layouts["variants"] if v["id"] == layouts["selected_variant_id"]
    )
    rooms = area["rooms"]
    return dict(
        revision=doc["revision"],
        project_id=doc["project_id"],
        input_sha256=digest(doc),
        fixed_sha256=digest(fixed_index(doc)),
        survey=survey_breakdown(doc, rooms),
        rooms=rooms,
        walls={w["id"]: [w["a"], w["b"]] for w in doc["walls"]},
        openings={
            o["id"]: [o["wall"], o["offset"], o["width"], o["height"]]
            for o in doc["openings"]
        },
        seats=best["metrics"]["placed_seats"],
        door_swing=best.get("door_swing", {}),
        clearance_mm=doc.get("layout_solution", {}).get("clearance_mm"),
        routes_m={
            k: round(LineString(p).length / 1000, 3)
            for k, p in best.get("paths", {}).items()
        },
        furniture={f["id"]: digest(f) for f in best["fixtures"]},
        bill={
            k["key"]: {
                s: k[s] for s in ("quantity_m2", "cost", "rate", "basis", "material")
            }
            for k in ledger["bill"]
        },
        total=ledger["total"],
        currency=ledger["currency"],
    )


def changes(now, old):
    if not old:
        return None
    require(
        now["project_id"] == old["project_id"]
        and int(now["revision"][1:]) > int(old["revision"][1:]),
        "Unrelated or stale comparison",
    )

    def diff(x, y, n=6):
        return round(x - y, n) if x is not None and y is not None else None

    same = now["currency"] == old["currency"]
    result = dict(
        net_m2={
            k: diff(a["net_m2"], old["rooms"][k]["net_m2"])
            for k, a in now["rooms"].items()
            if k in old["rooms"]
        },
        costs={
            k: diff(a["cost"], old["bill"][k]["cost"], 2) if same else None
            for k, a in now["bill"].items()
            if k in old["bill"]
        },
        total=diff(now["total"], old["total"], 2) if same else None,
        same_fixed_index=now["fixed_sha256"] == old["fixed_sha256"],
    )
    for key in ("walls", "openings", "furniture", "bill"):
        result[key] = sorted(
            k
            for k in set(now[key]) | set(old[key])
            if now[key].get(k) != old[key].get(k)
        )
    return result


def panel(data, doc):
    def esc(s):
        return html.escape(str(s))

    now, prior, delta = data["current"], data["previous"], data["changes"]

    def fmt(v):
        return f"{v:,.2f}" if v is not None else "待核"

    def signed(v):
        return f"{v:+,.2f}" if v is not None else "—"

    def table(headers, rows):
        def row(cells, t):
            return "<tr>" + "".join(f"<{t}>{esc(c)}</{t}>" for c in cells) + "</tr>"

        return (
            "<section><table>"
            + row(headers, "th")
            + "".join(row(r, "td") for r in rows)
            + "</table></section>"
        )

    h = [
        f"<h1>{esc(doc['project'])}</h1><p>面积与修订记录　/　{esc(now['revision'])}　/　{now['seats']} 席</p>"
    ]
    if prior:
        h.append(f"<h2>{esc(prior['revision'])} → {esc(now['revision'])}</h2>")
        h.append(
            "<p>墙线调整　"
            + esc("、".join(delta["walls"]) or "无")
            + "　　洞口参数调整　"
            + esc("、".join(delta["openings"]) or "无")
            + "　　家具变化　"
            + str(len(delta["furniture"]))
            + " 件</p>"
        )
        h.append(
            "<p>洞口以所在墙的起点和偏距定位，墙线移动时随墙移动。固定项清单"
            + ("一致" if delta["same_fixed_index"] else "有增加或变化，请核对清单")
            + "。</p>"
        )
        h.append(
            table(
                ["墙号", "原轴线端点 (mm)", "现轴线端点 (mm)"],
                [
                    (k, prior["walls"].get(k, "—"), now["walls"].get(k, "—"))
                    for k in delta["walls"]
                ],
            )
        )
    survey = now["survey"]
    h.append("<h2>面积闭合　㎡</h2>")
    if survey:
        h.append(
            f"<p>室内外框 {survey['available_m2']:g} − 隔墙投影 {survey['partition_m2']:g} − 柱占地 {survey['columns_m2']:g} = 净地面 {survey['net_m2']:g} ㎡。门槛带归入隔墙投影，未重复计入两区地面。</p>"
        )
    rooms = {s["id"]: s["name"] for s in doc["spaces"]}
    h.append(
        table(
            ["空间", "轴线分区", "墙内", "扣柱", "净地面", "净变化"],
            [
                (
                    rooms[k],
                    fmt(a["axis_m2"]),
                    fmt(a["inside_m2"]),
                    fmt(a["column_m2"]),
                    fmt(a["net_m2"]),
                    signed(delta["net_m2"].get(k)) if prior else "—",
                )
                for k, a in now["rooms"].items()
            ],
        )
    )
    h.append("<h2>分项对照　" + esc(now["currency"]) + "</h2>")
    estimates = []
    for k, a in now["bill"].items():
        before = prior["bill"].get(k, {}) if prior else {}
        estimates.append(
            [
                k,
                fmt(before.get("quantity_m2")) if before else "—",
                fmt(a["quantity_m2"]),
                fmt(a["rate"]),
                fmt(before.get("cost")) if before else "—",
                fmt(a["cost"]),
                signed(delta["costs"].get(k)) if delta else "—",
            ]
        )
    estimates.append(
        [
            "合计",
            "",
            "",
            "",
            fmt(prior["total"]) if prior else "—",
            fmt(now["total"]),
            signed(delta["total"]) if delta else "—",
        ]
    )
    h.append(
        table(
            ["编号", "原量 ㎡", "现量 ㎡", "现单价", "原合价", "现合价", "差额"],
            estimates,
        )
    )
    h.append(
        "<p>"
        + esc(doc.get("price_basis") or "单价与缺项见计量台账")
        + "。各分项金额四舍五入到分后合计。面积表展示两位小数，计价采用台账工程量。</p>"
    )
    if now["routes_m"]:
        h.append(
            f"<h2>逐席通路　{now['clearance_mm']:g} mm</h2><p>以实线墙段、柱、门区和家具复验。门扇采用两侧全宽方形扫掠预留，路径按门开启后通行。五金和无障碍回转另核。</p>"
        )
        if now["door_swing"]:
            h.append(
                table(
                    ["洞口", "可预留的室内方向", "受阻方向", "已指定"],
                    [
                        (
                            k,
                            "、".join(rooms[r] for r in v["available"]),
                            "、".join(rooms[r] for r in v["blocked"]) or "无",
                            rooms.get(v["specified"], "待定"),
                        )
                        for k, v in now["door_swing"].items()
                    ],
                )
            )
        h.append(
            table(
                ["座位", "原路线 m", "现路线 m"],
                [
                    (k, prior["routes_m"].get(k, "—") if prior else "—", v)
                    for k, v in now["routes_m"].items()
                ],
            )
        )
    h.append(
        '<p><a href="../release/index.html">返回汇报</a>　<a href="../studio/takeoff.json">构件与取价</a>　<a href="revision.json">可核对的修订记录</a></p>'
    )
    return (
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>面积与修订记录</title><style>body{margin:4vw auto;max-width:960px;padding:0 5vw;background:#faf9f4;color:#193e39;font:16px/1.7 system-ui}h1{font-size:clamp(26px,5vw,48px);line-height:1.18}h2{margin:2em 0 .6em}section{overflow:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{white-space:nowrap;text-align:right;padding:.65rem;border-bottom:1px solid #b5c9bf}th{background:#e2eae3}th:first-child,td:first-child{text-align:left}a{color:#186252}@media print{section,tr{break-inside:avoid}h2{break-after:avoid}}</style>'
        + "".join(h)
        + "</html>"
    )


def create(root, previous=None, repair=None):
    now = snapshot(root)
    old = (
        snapshot(previous)
        if previous and (previous / "studio/takeoff.json").exists()
        else None
    )
    if repair and (repair / "technical/revision.json").is_file():
        old = load(repair / "technical/revision.json")["previous"]
    data = dict(current=now, previous=old, changes=changes(now, old))
    save(root / "technical/revision.json", data)
    (root / "technical/revision.html").write_text(
        panel(data, load(root / "input.json")), encoding="utf8"
    )


def verify(root, doc):
    data = load(root / "technical/revision.json")
    now = snapshot(root)
    require(
        data["current"] == now and data["changes"] == changes(now, data["previous"]),
        "Stale revision comparison",
    )
    require(
        (root / "technical/revision.html").read_text(encoding="utf8")
        == panel(data, doc),
        "Revision table mismatch",
    )
    return data
