"""Read a Design Dispatch project and write an offline, read-only comparison.

Usage: python tools/compare_project.py example/Studio32 --output D:/tmp/studio32-compare
The source directory is never written to. Both outputs share one in-memory summary.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
from pathlib import Path

from compare_data import project_path, summarize


def esc(value: object) -> str:
    return html.escape("未知" if value is None else str(value), quote=True)


def diagram(summary: dict, variant: dict) -> str:
    x0, y0, x1, y1 = summary["bbox_mm"]
    width, height = x1 - x0, y1 - y0
    if width <= 0 or height <= 0:
        raise ValueError("Invalid plan bounding box")
    margin = max(width, height) * .07
    out = [f'<svg viewBox="{x0-margin:g} {-y1-margin:g} {width+2*margin:g} {height+2*margin:g}" role="img" aria-label="{esc(variant["id"])} 等比例平面">']
    def xy(point):
        return f"{point[0]:g},{-point[1]:g}"
    for index, space in enumerate(summary["spaces"]):
        points = " ".join(xy(p) for p in space["polygon"])
        out.append(f'<polygon points="{points}" class="room room{index % 2}"/>')
    for column in summary.get("columns", []):
        outline = " ".join(xy(p) for p in column["polygon"])
        out.append(f'<polygon points="{outline}" class="column"><title>柱 {esc(column["id"])}</title></polygon>')
    for seat, route in variant.get("paths", {}).items():
        line = " ".join(xy(p) for p in route)
        out.append(f'<polyline points="{line}" class="route"><title>{esc(seat)}</title></polyline>')
    for fixture in variant["fixtures"]:
        x, y = fixture["x_mm"], fixture["y_mm"]
        width, depth = fixture["width_mm"], fixture["depth_mm"]
        kind = fixture.get("kind", "")
        css = "chair" if "chair" in kind else "desk"
        radius = 110 if css == "chair" else 24
        out.append(f'<rect x="{x:g}" y="{-y-depth:g}" width="{width:g}" height="{depth:g}" rx="{radius}" class="{css}"><title>{esc(fixture.get("id"))} · {esc(kind)} · {width:g}×{depth:g} mm</title></rect>')
    openings_by_wall = {}
    for opening in summary["openings"]:
        openings_by_wall.setdefault(opening["wall"], []).append(opening)
    for wall in summary["walls"]:
        ax, ay = wall["a"]
        bx, by = wall["b"]
        dx, dy = bx - ax, by - ay
        length = (dx*dx + dy*dy)**.5
        if not length:
            continue
        intervals = sorted((max(0, o["offset"]), min(length, o["offset"] + o["width"])) for o in openings_by_wall.get(wall["id"], []))
        segments = []
        cursor = 0
        for start, end in intervals:
            if start > cursor:
                segments.append((cursor, start))
            cursor = max(cursor, end)
        if cursor < length:
            segments.append((cursor, length))
        for start, end in segments:
            a = (ax + dx*start/length, ay + dy*start/length)
            b = (ax + dx*end/length, ay + dy*end/length)
            out.append(f'<line x1="{a[0]:g}" y1="{-a[1]:g}" x2="{b[0]:g}" y2="{-b[1]:g}" class="wall" style="stroke-width:{wall.get("thickness", 100):g}"/>')
    base = -y0 + margin * .55
    out.append(f'<path d="M{x0:g} {base:g} H{x1:g} M{x0:g} {base-54:g} v108 M{x1:g} {base-54:g} v108" class="dim"/>')
    out.append(f'<text x="{(x0+x1)/2:g}" y="{base:g}" class="measure">{x1-x0:g} mm</text>')
    out.append('</svg>')
    return "".join(out)


def metric(value, unit, name):
    content = f"{value:g} {unit}" if value is not None else "未记录"
    return f'<div><dt>{name}</dt><dd>{content}</dd></div>'


def plan_card(summary, variant):
    flag = '<span class="tag">程序选中</span>' if variant["selected_by_output"] else ""
    metrics = metric(variant["placed_seats"], f'/ {esc(variant["requested_seats"])}', "已布置 / 需求席位")
    if variant["paths"]:
        widths = {r.get("path", {}).get("width_mm") for r in variant["space_reviews"]}
        metrics += metric(len(variant["paths"]), "条", "逐席路线")
        metrics += metric(next(iter(widths)) if len(widths) == 1 else None, "mm", "复验净宽")
    else:
        metrics += metric(variant["office_chair_edge_min_mm"], "mm", "工作区最小椅边距")
        metrics += metric(variant["office_central_aisle_mm"], "mm", "工作区中央通道")
    return f"""<article>
        <div class="caption"><h2>{esc(variant["id"])}</h2>{flag}
        <b>{esc(variant["score"])}<small> 分</small></b></div>
        <div class="plan">{diagram(summary, variant)}</div>
        <dl>{metrics}</dl></article>"""


def render(summary: dict) -> str:
    variants = summary["variants"]
    selected = summary["selected_variant_id"]
    tied = len(variants) > 1 and len({v["score"] for v in variants}) == 1 and variants[0]["score"] is not None
    heading = "平面比选" if len(variants) > 1 else "平面复核"
    lead = "候选同分。" if tied else ""
    if tied and selected == max(v["id"] for v in variants) and all(v["status"] == "ok" for v in variants):
        lead += "程序按编号排序，优先选择编号靠后的方案。"
    if len(variants) == 1:
        lead = "本次仅有一个布局方案。"
    lead += "尚无人工选案记录。" if summary["human_selection"] == "未知" else str(summary["human_selection"])
    if len(variants) == 2:
        a, b = variants
        first, second = (v["office_chair_edge_min_mm"] for v in variants)
        if first is not None and second is not None and first != second:
            more, less = (b, a) if second > first else (a, b)
            lead += (f' {more["id"].split(" · ")[0]} 的工作区最小椅边距比'
                     f' {less["id"].split(" · ")[0]} 多 {abs(second-first):g} mm。')
    evidence = []
    for item in summary["requirements"]:
        source = " · ".join(str(item.get(k)) for k in ("source", "locator") if item.get(k))
        status = {"met": "已满足", "unmet": "未满足"}.get(item.get("status"), item.get("status"))
        evidence.append(f'<li>{esc(item.get("id"))}　{esc(item.get("text"))} · {esc(status)}'
                        f'<small>{esc(source or "原文位置未知")}</small></li>')
    files = "".join(
        f'<tr><td><code>{esc(item["path"])}</code></td><td>{esc(item["state"])}</td>'
        f'<td><code>{esc((item["sha256"] or "—")[:12])}</code></td></tr>'
        for item in summary["files"]
    )
    blockers = summary["blockers"]
    alerts = "".join(f"<li>{esc(issue)}</li>" for issue in blockers)
    review = f'<aside><b>交付前需核对</b><ul>{alerts}</ul></aside>' if alerts else ""
    route_control = ('<label><input checked type="checkbox" data-layer="route">路线</label>'
                     if any(v["paths"] for v in variants) else "")
    links = []
    for name, title in [("authoring/plan.dxf", "平面 DXF"), ("technical/details.dxf", "详图 DXF")]:
        record = next((item for item in summary["files"] if item["path"] == name), None)
        if record and record["present"] and record["receipt_matches"] is not False:
            path = project_path(Path(summary["source_directory"]), name)
            drawing = path.read_bytes()
            if hashlib.sha256(drawing).hexdigest() != record["sha256"]:
                raise ValueError(f"生成期间图纸发生变化，需重新读取 {name}")
            encoded = base64.b64encode(drawing).decode("ascii")
            links.append(f'<a href="data:application/dxf;base64,{encoded}" download="{Path(name).name}">{title} ↓</a>')
    css = Path(__file__).with_name("compare.css").read_text(encoding="utf8")
    script = Path(__file__).with_name("compare.js").read_text(encoding="utf8")
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(summary["project"])} · {heading}</title><style>{css}</style></head>
<body><header><div class="wrap"><b>◩　Design Dispatch</b><span>项目审阅　/　只读</span>
<a href="#records">查看文件清单 ↓</a></div></header>
<main class="wrap"><div class="title"><h1>{esc(summary["project"])}</h1>
<strong>{esc(summary["revision"])}</strong><span>{heading}</span></div>
<p>{esc(lead)}</p>{review}
<div class="toolbar"><div><label><input type="checkbox" data-layer="wall" checked>墙线</label>
<label><input type="checkbox" data-layer="furniture" checked>家具</label>{route_control}</div>
<div><span>同步缩放</span><button id="minus" aria-label="缩小">−</button>
<button id="reset" title="恢复全图" aria-label="恢复全图">100%</button><button id="plus" aria-label="放大">+</button></div></div>
<section class="plans {'single' if len(variants)==1 else ''}">{''.join(plan_card(summary, v) for v in variants)}</section>
<p class="note">图面按项目坐标重绘，单位 mm。放大后可拖动平面，悬停查看家具尺寸。原始预览的复验结果见文件清单。</p>
<section class="evidence"><div><h2>修订与选案</h2>
<p>{esc(summary["revision_change"])}</p>
<p>程序选中　{esc(selected)}<br>人工确认　{esc(summary["human_selection"])}<br>布局版次　{esc(summary["layout_revision"])}</p></div>
<div><h2>任务书核对</h2><ul>{''.join(evidence) or '<li>没有需求核对记录</li>'}</ul></div>
<div><h2>图纸与交付</h2><p>项目检查记录　{esc(summary["qa_revision"])} · {esc(summary["qa_status"])}<br>
原生图纸回读　{esc(summary["drawing_readback"])}<br>交付许可　未独立核验</p>
<div class="links">{' '.join(links)} <a href="summary.json">数据摘要 ↗</a></div></div></section>
<details id="records" open><summary>项目文件　{len(summary["files"])} 项</summary>
<table><thead><tr><th>文件</th><th>本次核对结果</th><th>SHA-256 前 12 位</th></tr></thead>
<tbody>{files}</tbody></table></details>
<footer>Design Dispatch　/　只读快照　·　页面包含生成时的图纸副本，项目修改后需重新生成。</footer>
</main><script>{script}</script></body></html>"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    source = args.project.resolve(strict=True)
    output = args.output.resolve()
    if output == source or source in output.parents or output in source.parents:
        parser.error("Output must be outside the project and its parent directories")
    summary = summarize(source)
    page = render(summary)
    if output.exists() and any(output.iterdir()):
        parser.error("Choose a new or empty output directory")
    output.mkdir(parents=True, exist_ok=True)
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "index.html").write_text(page, encoding="utf-8")
    print(json.dumps({"html": str(output / "index.html"), "json": str(output / "summary.json"),
                      "project": summary["project"], "revision": summary["revision"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
