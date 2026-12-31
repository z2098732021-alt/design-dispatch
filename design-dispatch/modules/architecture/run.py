"""Design Dispatch architecture evidence and spatial study (millimetre inputs)."""
from __future__ import annotations

import hashlib
import html
import json
import math
import sys
from pathlib import Path

VENDOR = Path(__file__).parent / "vendor"
sys.path.insert(0, str(VENDOR))
import brief as upstream_brief  # noqa: E402
import cases as upstream_cases  # noqa: E402
import measure as upstream_measure  # noqa: E402


def num(value, label):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{label} must be a finite number")
    return float(value)


def point(raw, label):
    if not isinstance(raw, list) or len(raw) != 2:
        raise ValueError(f"{label} must be [x,y]")
    p = (num(raw[0], label), num(raw[1], label))
    return p


def signed_area(poly):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(poly, poly[1:] + poly[:1])) / 2


def rectangle(poly):
    xs, ys = sorted({p[0] for p in poly}), sorted({p[1] for p in poly})
    if len(poly) != 4 or len(xs) != 2 or len(ys) != 2 or len(set(poly)) != 4:
        return None
    if set(poly) != {(x, y) for x in xs for y in ys}:
        return None
    return (xs[0], ys[0], xs[1], ys[1])


def is_orthogonal(poly):
    return all((a[0] == b[0]) != (a[1] == b[1]) for a, b in zip(poly, poly[1:] + poly[:1]))


def shared_edge(a, b):
    if a is None or b is None:
        return 0.0
    x0, y0, x1, y1 = a
    u0, v0, u1, v1 = b
    if x1 == u0 or u1 == x0:
        return max(0.0, min(y1, v1) - max(y0, v0))
    if y1 == v0 or v1 == y0:
        return max(0.0, min(x1, u1) - max(x0, u0))
    return 0.0


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def relative_source(raw, source):
    if not isinstance(raw, str) or not raw:
        raise ValueError("optional source path must be a nonempty string")
    candidate = Path(raw)
    return (candidate if candidate.is_absolute() else source.parent / candidate).resolve(strict=True)


def svg_plan(data, spaces, walls, openings):
    all_points = [p for s in spaces for p in s["polygon"]]
    left, right = min(p[0] for p in all_points), max(p[0] for p in all_points)
    bottom, top = min(p[1] for p in all_points), max(p[1] for p in all_points)
    pad = max(right - left, top - bottom) * .12 or 500
    colors = ["#d9b98e", "#b0c9bd", "#d4c4db", "#c5d4e5", "#d9d5aa"]
    out = [f'<svg viewBox="{left-pad:g} {-top-pad:g} {right-left+2*pad:g} {top-bottom+2*pad:g}" role="img" aria-label="空间平面图">']
    for i, s in enumerate(spaces):
        pts = " ".join(f"{x:g},{-y:g}" for x, y in s["polygon"])
        cx = sum(p[0] for p in s["polygon"]) / len(s["polygon"])
        cy = sum(p[1] for p in s["polygon"]) / len(s["polygon"])
        label = html.escape(s["name"])
        out += [f'<polygon points="{pts}" fill="{colors[i%len(colors)]}" fill-opacity=".83" stroke="#fff" stroke-width="30"/>',
                f'<text x="{cx:g}" y="{-cy:g}" text-anchor="middle" font-size="250" fill="#183735">{label}</text>',
                f'<text x="{cx:g}" y="{-cy+330:g}" text-anchor="middle" font-size="170" fill="#375351">轴线 {s["area_m2"]:.2f} m²</text>']
    for col in data.get("columns",[]):
        pts=" ".join(f"{x:g},{-y:g}" for x,y in col["polygon"])
        out.append(f'<polygon points="{pts}" fill="#7B3E26"><title>{html.escape(col["id"])}</title></polygon>')
    by_wall = {}
    for o in openings:
        by_wall.setdefault(o["wall"], []).append((o["offset"], o["offset"] + o["width"]))
    for w in walls:
        a, b = w["a"], w["b"]
        length = math.dist(a, b)
        cuts = sorted(by_wall.get(w["id"], []))
        at = 0.0
        for start, end in cuts + [(length, length)]:
            if start > at:
                p = (a[0] + (b[0]-a[0])*at/length, a[1] + (b[1]-a[1])*at/length)
                q = (a[0] + (b[0]-a[0])*start/length, a[1] + (b[1]-a[1])*start/length)
                out.append(f'<path d="M {p[0]:g} {-p[1]:g} L {q[0]:g} {-q[1]:g}" stroke="#193e39" stroke-width="{max(w["thickness"],55):g}" stroke-linecap="square"/>')
            at = max(at, end)
    return "".join(out) + "</svg>"


def svg_mass(spaces, height):
    # Projected conceptual space envelopes; they are not walls or a structural model.
    def proj(x, y, z):
        return (x * .83 - y * .48, x * .28 + y * .42 - z * .7)
    polys = []
    colors = ["#b88550", "#5c9483", "#9e7ca7", "#7d9ec1", "#a09e5c"]
    for i, s in enumerate(spaces):
        poly = s["polygon"]
        color = colors[i % len(colors)]
        for a, b in zip(poly, poly[1:] + poly[:1]):
            face = [proj(*a, 0), proj(*b, 0), proj(*b, height), proj(*a, height)]
            depth = (a[0]+b[0]+a[1]+b[1])/4
            polys.append((depth, face, color, .54))
        polys.append((1e9, [proj(x, y, height) for x, y in poly], color, .72))
    coords = [p for _, face, _, _ in polys for p in face]
    x0, x1 = min(x for x, _ in coords), max(x for x, _ in coords)
    y0, y1 = min(y for _, y in coords), max(y for _, y in coords)
    pad = max(x1-x0, y1-y0)*.12 or 500
    out = [f'<svg viewBox="{x0-pad:g} {y0-pad:g} {x1-x0+2*pad:g} {y1-y0+2*pad:g}" role="img" aria-label="概念空间体量图">']
    for _, face, color, opacity in sorted(polys, key=lambda r:r[0]):
        pts = " ".join(f"{x:g},{y:g}" for x, y in face)
        out.append(f'<polygon points="{pts}" fill="{color}" fill-opacity="{opacity}" stroke="#29443f" stroke-width="15"/>')
    return "".join(out) + "</svg>"


def run(source, out):
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"studio"))
    from geo import validate
    validate(json.loads(source.read_text(encoding='utf-8-sig')))
    raw = source.read_bytes()
    data = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("input must be a JSON object")
    revision = data.get("revision")
    if not isinstance(revision, str) or not revision.strip():
        raise ValueError("revision is required")
    if data.get("units") != "mm":
        raise ValueError("only mm input is supported")
    height = num(data.get("height"), "height")
    if height <= 0:
        raise ValueError("height must be positive")
    rows = data.get("spaces")
    if not isinstance(rows, list) or not rows:
        raise ValueError("spaces array is required")
    issues, checks, spaces, seen = [], [], [], set()
    for i, row in enumerate(rows):
        sid = row.get("id")
        if not isinstance(sid, str) or not sid or sid in seen:
            raise ValueError("space IDs must be unique nonempty strings")
        seen.add(sid)
        poly = [point(p, f"space {sid} polygon") for p in row["polygon"]]
        if len(poly) < 4 or not is_orthogonal(poly) or signed_area(poly) == 0:
            raise ValueError(f"space {sid}: expected a nondegenerate orthogonal polygon")
        area = abs(signed_area(poly)) / 1e6
        seats = row.get("seats")
        if seats is not None and (type(seats) is not int or seats < 0):
            raise ValueError(f"space {sid}: seats must be a nonnegative integer")
        spaces.append({"id":sid,"name":str(row.get("name") or sid),"polygon":poly,"rect":rectangle(poly),
                       "area_m2":area,"volume_m3":area*height/1000,"use":row.get("use"),"seats":seats,
                       "area_per_seat_m2":area/seats if seats else None})
        checks.append({"id":f"space:{sid}:area","status":"measured","actual":round(area,4),"unit":"m2","basis":"input polygon shoelace"})
    for i, a in enumerate(spaces):
        for b in spaces[i+1:]:
            if a["rect"] and b["rect"]:
                x0,y0,x1,y1=a["rect"]; u0,v0,u1,v1=b["rect"]
                overlap=max(0,min(x1,u1)-max(x0,u0))*max(0,min(y1,v1)-max(y0,v0))
                if overlap > .001:
                    issues.append({"severity":"error","code":"space_overlap","text":f"{a['id']} and {b['id']} overlap by {overlap/1e6:.3f} m²"})
            else:
                issues.append({"severity":"review","code":"overlap_unchecked","text":f"{a['id']} / {b['id']}: nonrectangular overlap requires drawing review"})
    walls, wall_ids = [], set()
    for row in data.get("walls", []):
        wid = row.get("id")
        if not isinstance(wid,str) or not wid or wid in wall_ids:
            raise ValueError("wall IDs must be unique nonempty strings")
        wall_ids.add(wid)
        a,b=point(row["a"],f"wall {wid} a"),point(row["b"],f"wall {wid} b")
        if a == b or (a[0] != b[0] and a[1] != b[1]):
            raise ValueError(f"wall {wid}: expected a horizontal or vertical segment")
        thick=num(row.get("thickness"),f"wall {wid} thickness")
        if thick <= 0: raise ValueError(f"wall {wid}: thickness must be positive")
        walls.append({"id":wid,"a":a,"b":b,"thickness":thick,"length":math.dist(a,b)})
    opening_rows, openings = data.get("openings", []), []
    for row in opening_rows:
        wall = next((w for w in walls if w["id"]==row.get("wall")),None)
        if not wall: raise ValueError(f"opening {row.get('id')}: unknown wall")
        off,width,oh=(num(row.get(k),f"opening {row.get('id')} {k}") for k in ("offset","width","height"))
        if off < 0 or width <= 0 or off+width > wall["length"]+1e-7 or oh <= 0 or oh > height:
            issues.append({"severity":"error","code":"opening_invalid","text":f"{row.get('id')}: outside wall or height"})
        openings.append({"id":row.get("id"),"wall":wall["id"],"offset":off,"width":width,"height":oh})
    for w in walls:
        spans=sorted((o["offset"],o["offset"]+o["width"]) for o in openings if o["wall"]==w["id"])
        if any(right > left2 for (_,right),(left2,_) in zip(spans,spans[1:])):
            issues.append({"severity":"error","code":"opening_overlap","text":f"wall {w['id']}: overlapping openings"})
        a,b=w["a"],w["b"]
        vertical=a[0]==b[0]
        start,end=sorted((a[1],b[1]) if vertical else (a[0],b[0]))
        covered=[]
        for s in spaces:
            for p,q in zip(s["polygon"],s["polygon"][1:]+s["polygon"][:1]):
                if vertical and a[0]==p[0]==q[0]:
                    lo,hi=sorted((p[1],q[1]))
                elif not vertical and a[1]==p[1]==q[1]:
                    lo,hi=sorted((p[0],q[0]))
                else:
                    continue
                if min(end,hi)>max(start,lo): covered.append((max(start,lo),min(end,hi)))
        reach=start
        for lo,hi in sorted(covered):
            if lo>reach+1e-7: break
            reach=max(reach,hi)
        if reach<end-1e-7:
            issues.append({"severity":"review","code":"wall_not_on_space_edge","text":f"wall {w['id']} is not fully covered by input space edges"})
    adj=[]
    for i,a in enumerate(spaces):
        for b in spaces[i+1:]:
            length=shared_edge(a["rect"],b["rect"])
            if length: adj.append({"a":a["id"],"b":b["id"],"shared_boundary_m":length/1000})
    total=sum(s["area_m2"] for s in spaces)
    total_seats=sum(s["seats"] or 0 for s in spaces)
    checks.append({"id":"total:volume","status":"measured","actual":round(total*height/1000,4),"unit":"m3","basis":"sum of input space floor areas x input height; gross concept envelope"})
    checks.append({"id":"total:seats","status":"input","actual":total_seats,"unit":"seats","basis":"input seats; no ergonomic validation"})
    requirement_results=[]
    metric_values={"total_area_m2":total,"height_mm":height,"total_seats":total_seats}
    for s in spaces:
        metric_values[f"space_area_m2:{s['id']}"]=s["area_m2"]
        if s["area_per_seat_m2"] is not None:
            metric_values[f"area_per_seat_m2:{s['id']}"]=s["area_per_seat_m2"]
    for o in openings:
        metric_values[f"opening_width_mm:{o['id']}"]=o["width"]
    area_checks={}
    if any("_area_m2:" in str(r.get("metric","")) for r in data.get("requirements",[]) if isinstance(r,dict)):
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))
        from spatial import measure
        area_checks={(r["id"],r["metric"]):r for r in measure(data)["checks"]}
    for i, req in enumerate(data.get("requirements", []),1):
        if not isinstance(req,dict) or not isinstance(req.get("text"),str) or not req["text"].strip():
            raise ValueError(f"requirement {i}: text is required")
        rid=str(req.get("id") or f"R{i}")
        metric=req.get("metric")
        op=req.get("op")
        value=req.get("value")
        measured=area_checks.get((req.get("id"),metric))
        if measured:
            status=measured["status"]
            actual=measured["actual"]
        elif metric is None:
            status="unquantified"
            actual=None
        elif metric not in metric_values or op not in ("<=",">=","="):
            status="uncheckable"
            actual=metric_values.get(metric)
        else:
            target=num(value,f"requirement {rid} value")
            actual=metric_values[metric]
            status="met" if {"<=":actual<=target+1e-8,">=":actual>=target-1e-8,"=":math.isclose(actual,target,abs_tol=1e-8)}[op] else "not_met"
        source_ref=req.get("source")
        locator=req.get("locator")
        basis="documented" if source_ref and locator else "unverified_input"
        requirement_results.append({"id":rid,"text":req["text"],"metric":metric,"op":op,"target":value,"actual":actual,"status":status,"basis":basis,"source":source_ref,"locator":locator})
        if status in ("not_met","uncheckable"):
            issues.append({"severity":"review","code":"requirement_"+status,"text":f"{rid}: {req['text']} ({status})"})
        if basis=="unverified_input":
            issues.append({"severity":"info","code":"requirement_no_locator","text":f"{rid}: no document source and locator supplied"})
    options=[]
    if len(spaces)==2 and all(s["rect"] for s in spaces):
        a,b=spaces
        ar,br=a["rect"],b["rect"]
        if ar[1]==br[1] and ar[3]==br[3] and ar[2]==br[0]:
            for shift in (-400,0,400):
                boundary=ar[2]+shift
                if boundary-ar[0] >=1500 and br[2]-boundary >=1500:
                    depth=(ar[3]-ar[1])/1000
                    options.append({"boundary_x_mm":boundary,"shift_mm":shift,"areas_m2":{a["id"]:round((boundary-ar[0])/1000*depth,3),b["id"]:round((br[2]-boundary)/1000*depth,3)},"kind":"conceptual partition shift"})
    evidence=[]
    if "brief_source" in data:
        path=relative_source(data["brief_source"],source)
        if path.suffix.lower() not in (".md",".txt",".docx",".xlsx",".pdf"):
            raise ValueError("brief_source supports MD, TXT, DOCX, XLSX, PDF")
        if path.suffix.lower()==".pdf":
            import pypdfium2 as pdf
            extracted=dict(file=path.name,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),blocks=[],images=[],warnings=["PDFium text only. Manually review page graphics and scanned pages."])
            with pdf.PdfDocument(str(path)) as document:
                for i in range(len(document)):
                    page=document[i]
                    text_page=page.get_textpage()
                    text=text_page.get_text_bounded().strip()
                    text_page.close()
                    page.close()
                    extracted["blocks"].append(dict(locator=f"PDF p.{i+1}",text=text,review=len(text)<20))
            if not any(x["text"] for x in extracted["blocks"]):
                issues.append(dict(severity="review",code="scan_required",text="PDF has no extractable text. Review scanned pages manually."))
        else:
            extracted=upstream_brief.extract(path,out/"brief-extract.json",False)
        write_json(out/"brief-extract.json",extracted)
        evidence.append({"kind":"brief_extract","file":"brief-extract.json","asset_files":[r["file"] for r in extracted.get("images",[])],"source_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"review":"Extracted text is not an interpreted or verified requirement"})
    if "cases_file" in data:
        path=relative_source(data["cases_file"],source)
        case_rows=upstream_cases.load(path)
        (out/"case-cards.html").write_text(upstream_cases.render(path,None),encoding="utf-8")
        evidence.append({"kind":"case_cards","file":"case-cards.html","count":len(case_rows),"source_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"review":"Record statuses rely on supplied source reading; the module does not independently browse or verify sources"})
    if "reference_measurement" in data:
        measured=upstream_measure.measure(data["reference_measurement"])
        write_json(out/"reference-measurement.json",measured)
        evidence.append({"kind":"reference_measurement","file":"reference-measurement.json","review":"Inference assumes orthographic or rectified view and stated pixel uncertainty"})
    if not evidence:
        issues.append({"severity":"info","code":"no_external_evidence","text":"No task brief, verified case record or calibrated reference image was supplied."})
    payload={"project":data.get("project","Untitled"),"revision":revision,"source_sha256":hashlib.sha256(raw).hexdigest(),
             "units":{"input":"mm","area":"m2","volume":"m3"},"height_mm":height,"spaces":spaces,"adjacency":adj,
             "walls":walls,"openings":openings,"options":options,"requirements":requirement_results,"evidence":evidence,"checks":checks,"issues":issues}
    write_json(out/"design-data.json",payload)
    write_json(out/"checks.json",{"revision":revision,"checks":checks,"requirements":requirement_results,"issues":issues,"evidence":evidence})
    esc=html.escape
    rows_html=""
    for s in spaces:
        per_seat="—" if s["area_per_seat_m2"] is None else format(s["area_per_seat_m2"],".2f")
        rows_html+=f"<tr><td>{esc(s['name'])}</td><td>{s['area_m2']:.2f}</td><td>{s['volume_m3']:.2f}</td><td>{s['seats'] if s['seats'] is not None else '—'}</td><td>{per_seat}</td></tr>"
    option_html=""
    for o in options:
        label="当前" if not o["shift_mm"] else f"{o['shift_mm']:+g} mm"
        option_html+=f"<tr><td>{label}</td><td>{o['boundary_x_mm']:g}</td>"+"".join(f"<td>{v:.2f}</td>" for v in o["areas_m2"].values())+"</tr>"
    issue_html="".join(f"<li><b>{esc(x['severity'])}</b> · {esc(x['text'])}</li>" for x in issues) or "<li>输入几何检查未发现问题。</li>"
    req_html="".join(f"<tr><td>{esc(r['id'])}</td><td>{esc(r['text'])}</td><td>{esc(r['status'])}</td><td>{esc(str(r['actual'])) if r['actual'] is not None else '—'}</td><td>{esc(str(r['source'])) if r['source'] else '未提供'} · {esc(str(r['locator'])) if r['locator'] else '未定位'}</td></tr>" for r in requirement_results)
    if options:
        option_headers="".join(f"<th>{esc(s['name'])} m²</th>" for s in spaces)
        options_section='<p>保持外边界与层高，试探内部直线隔墙左右移动 400 mm。此处为概念面积比较，门、墙和家具需按新方案更新。</p><div class="scroll"><table><tr><th>相对输入</th><th>边界 X mm</th>'+option_headers+'</tr>'+option_html+'</table></div>'
    else:
        options_section='<p>当前空间不满足两矩形共边条件，未自动生成隔墙移动方案。</p>'
    requirements_section=('<div class="scroll"><table><tr><th>ID</th><th>要求</th><th>结果</th><th>实测</th><th>来源定位</th></tr>'+req_html+'</table></div>') if requirement_results else '<p>未提供可定位的任务要求。</p>'
    page=f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{esc(str(data.get('project','Untitled')))} · 空间研究</title>
<style>body{{margin:0;background:#f6f4ee;color:#173631;font:16px/1.65 system-ui}}header{{background:#153b38;color:#fff;padding:3rem max(5vw,20px)}}main{{max-width:1200px;margin:auto;padding:2rem max(5vw,20px)}}h1{{font-size:clamp(2rem,5vw,4rem);margin:.1em 0}}h2{{margin-top:2.5rem}}.eyebrow{{letter-spacing:.2em;text-transform:uppercase;color:#b8d2c8}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,460px),1fr));gap:20px}}figure{{margin:0;background:#fff;padding:18px;border:1px solid #d8dfd9}}svg{{display:block;width:100%;height:auto;max-height:550px}}figcaption{{font-size:.85rem;color:#516860}}table{{border-collapse:collapse;width:100%;background:#fff}}td,th{{padding:.8em;border-bottom:1px solid #d9e1dc;text-align:left}}th{{background:#e8eee8}}.scroll{{overflow:auto}}small{{color:#54716b}}</style>
<header><div class="eyebrow">Design Dispatch / Architecture / {esc(revision)}</div><h1>{esc(str(data.get('project','Untitled')))}</h1><p>单层空间与体量推敲 · 输入高 {height/1000:g} m · 总面积 {total:.2f} m² · 概念体积 {total*height/1000:.2f} m³</p></header>
<main><section class="grid"><figure>{svg_plan(data,spaces,walls,openings)}<figcaption>输入平面：色块为空间边界，深色线为墙，断口为开口。坐标以 mm 计。</figcaption></figure><figure>{svg_mass(spaces,height)}<figcaption>同一空间边界按输入高度挤出的概念体量。仅用于比例研究，不代表结构或实体墙。</figcaption></figure></section>
<h2>空间指标</h2><div class="scroll"><table><tr><th>空间</th><th>面积 m²</th><th>体积 m³</th><th>座位</th><th>每座 m²</th></tr>{rows_html}</table></div>
<h2>隔墙位置试探</h2>{options_section}
<h2>任务要求核对</h2>{requirements_section}
<h2>核对与证据</h2><ul>{issue_html}</ul><p>面积、邻接与开口从输入几何计算；座位数来自输入。未提供规范、任务书及现场条件时，不给出合规或可施工结论。</p>
</main></html>'''
    (out/"design.html").write_text(page,encoding="utf-8")
    md=[f"# {data.get('project','Untitled')}｜空间研究 {revision}","",f"输入：{source.name}；SHA-256：{payload['source_sha256']}","",f"单层面积合计 **{total:.2f} m²**，按 {height/1000:g} m 输入高度推算概念体积 **{total*height/1000:.2f} m³**。","","## 空间与推敲","", "| 空间 | 面积 m² | 体积 m³ | 座位 | 每座 m² |","|---|---:|---:|---:|---:|"]
    for s in spaces:
        per_seat="—" if s["area_per_seat_m2"] is None else format(s["area_per_seat_m2"],".2f")
        md.append(f"| {s['name']} | {s['area_m2']:.2f} | {s['volume_m3']:.2f} | {s['seats'] if s['seats'] is not None else '未知'} | {per_seat} |")
    md += ["", "相邻空间：" + ("；".join(f"{r['a']}—{r['b']} 共边 {r['shared_boundary_m']:.2f} m" for r in adj) or "未从矩形边界确认"),"", "## 任务要求核对","",*([f"- {r['id']} {r['text']}：{r['status']}；实测 {r['actual']}；来源 {r['source'] or '未提供'} / {r['locator'] or '未定位'}" for r in requirement_results] or ["- 未提供要求清单；无法判定方案是否满足任务书。"]),"", "## 任务书与案例证据","", *([f"- {e['kind']}：{e['file']}，{e['review']}" for e in evidence] or ["- 未提供任务书、核验案例或有标尺参考图；项目需求与案例适配尚无外部证据。"]),"","## 机器检查与待核","",*[f"- [{i['severity']}] {i['text']}" for i in issues],"", "本成果为单层概念研究。座位可行性、消防疏散、无障碍、构造与法规要求需结合真实任务书和专业图纸复核。"]
    (out/"design.md").write_text("\n".join(md)+"\n",encoding="utf-8")
    artifacts=["design.html","design.md","design-data.json","checks.json"]+[path for e in evidence for path in [e["file"],*e.get("asset_files",[])]]
    status="review" if any(x["severity"] in ("error","review") for x in issues) else "ok"
    report={"status":status,"revision":revision,"artifacts":artifacts,"issues":issues,"metrics":{"space_count":len(spaces),"area_m2":round(total,4),"volume_m3":round(total*height/1000,4),"seats":total_seats,"option_count":len(options),"evidence_count":len(evidence),"requirement_count":len(requirement_results)}}
    write_json(out/"report.json",report)
    return report


def main():
    if len(sys.argv)!=3:
        print("usage: python run.py ABS_INPUT_JSON NEW_ABS_OUTPUT_DIR",file=sys.stderr)
        return 2
    source,out=Path(sys.argv[1]),Path(sys.argv[2])
    if not source.is_absolute() or not out.is_absolute() or out.exists():
        print("input and output must be absolute; output must be new",file=sys.stderr)
        return 2
    try:
        out.mkdir(parents=True)
        report=run(source,out)
        print(json.dumps(report,ensure_ascii=False))
        return 0
    except Exception as exc:
        revision=None
        try: revision=json.loads(source.read_text(encoding="utf-8-sig")).get("revision")
        except Exception: pass
        issue={"severity":"error","code":"module_failed","text":str(exc)}
        write_json(out/"report.json",{"status":"blocked","revision":revision,"artifacts":[],"issues":[issue],"metrics":{}})
        print(str(exc),file=sys.stderr)
        return 2


if __name__=="__main__":
    raise SystemExit(main())
