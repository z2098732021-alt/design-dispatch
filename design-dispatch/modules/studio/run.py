"""Local material, measured-quantity and interoperability module."""
import argparse,csv,json,sys,os,math,re
from decimal import Decimal as D, ROUND_HALF_UP
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from geo import validate,need
sys.path.insert(0,str(HERE.parents[1]/"scripts"))
from takeoff import basis,ledger,policy
def dump(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf8")
def read(p):return json.loads(p.read_text(encoding="utf-8-sig"))
def money(n):return float(D(str(n)).quantize(D(".01"),rounding=ROUND_HALF_UP))
def table(p,rows):
    with p.open("w",newline="",encoding="utf-8-sig") as f:
        w=csv.writer(f)
        for row in rows:w.writerow([("'"+x if isinstance(x,str) and x.lstrip().startswith(("=","+","-","@")) else x) for x in row])
def exchange(doc,cuts):
    rev=int(doc["revision"][1:]);common=dict(level_id="L1",revision=rev,source="design_dispatch")
    elements=[dict(id=w["id"],type="wall",geometry=dict(start=w["a"],end=w["b"],height_mm=doc["height"],thickness_mm=w["thickness"],kind="partition" if cuts[w["id"]]["faces"]==2 else "exterior"),**common) for w in doc["walls"]]
    elements.extend(dict(id=o["id"],type="door",geometry=dict(host_wall=o["wall"],offset_mm=o["offset"],width_mm=o["width"],height_mm=o["height"]),**common) for o in doc["openings"])
    return dict(project_id=doc.get("project_id","dispatch"),name=doc["project"],revision=rev,units="mm",coordinate_system=dict(origin=[0,0,0],axes="X east, Y north, Z up"),
        levels=[dict(id="L1",elevation_mm=0,height_mm=doc["height"])],spaces=[dict(id=r["id"],name=r["name"],use=r["use"],boundary_mm2d=r["polygon"],properties=dict(floor=r["floor"]),**common) for r in doc["spaces"]],elements=elements,artifacts=[])
def check_omni(folder,file,metrics):
    import types
    path=folder.resolve()/"omniarchitect"
    need((path/"model.py").is_file(),"Missing local OmniArchitect")
    # Avoid booting the upstream provider/demo/UI modules. Caller must trust this optional code.
    pkg=types.ModuleType("omniarchitect");pkg.__path__=[str(path)];sys.modules["omniarchitect"]=pkg
    from omniarchitect.model import Project,validate_semantics
    from omniarchitect.quantities import takeoff
    model=Project.load(file)
    validate_semantics(model)
    quantities=takeoff(model).quantities
    need(abs(quantities["floor_area_m2"]-metrics["total_m2"])<.001 and quantities["door_count"]==metrics["doors"],"OmniArchitect cross-check failed")
    return dict(source="Local OmniArchitect",floor_m2=quantities["floor_area_m2"],doors=quantities["door_count"],one_face_m2=round(quantities["wall_finish_area_m2"],4),internal_faces_m2=metrics["paint_m2"],difference_m2=round(metrics["paint_m2"]-quantities["wall_finish_area_m2"],4),note="按墙段单面与按室内面分别计量，隔墙第二面另计。")
def run(d,out,omni=None):
    areas,cuts=validate(d);out.mkdir(parents=True,exist_ok=False)
    catalog=read(HERE/"catalog.json");style=catalog["styles"][d["style"]];rates=d.get("rates",{});issues=[]
    need(all(isinstance(r,(float,int)) and math.isfinite(r) and r>=0 for r in rates.values()),"单价无效")
    parts=[];boq=[];rooms=[]
    spec=policy(d)
    from spatial import measure
    measures=measure(d)["rooms"]
    is_net=spec["floor"]=="net"
    selected=spec["paint"]=="partitions"
    inside_span=spec["length"]=="inside"
    charged=[]
    exclusions=("净地面" if is_net else "墙轴分区地面，未扣墙厚")+("与隔墙双面涂饰" if selected else "与内侧墙面涂饰")+"，未计损耗、基层、税费、措施及其他专业费用。"
    def item(key,material,label,qty,formula):
        price,ref=basis(d,material)
        if price is None:issues.append("缺单价或取价依据 "+material)
        boq.append(dict(key=key,material=material,label=label,m2=qty,formula=formula,rate=price,rate_evidence=ref,cost=money(D(str(qty))*D(str(price))) if price is not None else None))
    for r in d["spaces"]:
        area=areas[r['id']];key=r['floor'];m=catalog["floor"][key]
        rooms.append(dict(id=r["id"],name=r["name"],material=m[0],color=m[1],joint=m[2],limit=m[3],review=m[4],area=area))
        qty=measures[r["id"]]["net_m2"] if is_net else area
        need(qty is not None,"Net area not confirmed "+r["id"])
        item("F-"+r["id"],key,r["name"]+" · "+m[0],round(qty,6),r["id"]+(" 墙内净地面，扣柱" if is_net else " 闭合分区，墙轴面积"))
        if r.get("wet") and key in ("oak","carpet"):issues.append(r["id"]+" 湿区材料需替换或提供适用证明")
    for k,w in cuts.items():
        length=w["length"]
        if inside_span and w["faces"]==2:
            xs,ys=zip(*d["survey_faces"]["shell"])
            wall=next(a for a in d["walls"] if a["id"]==k)
            j=int(wall["a"][0]==wall["b"][0])
            coords=(xs,ys)[j]
            lo,hi=sorted([wall["a"][j],wall["b"][j]])
            length=min(hi,max(coords))-max(lo,min(coords))
            need(length>0,"No measured wall span")
        net=round((length*d['height']/1e6-w['deduct'])*w['faces'],6)
        if not selected or w["faces"]==2:charged.append(net)
        parts.append([k,w['length'],d['height'],w["faces"],w["deduct"],net])
    paint=round(sum(charged),6)
    item("W-PAINT","paint","隔墙双面涂饰" if selected else "室内墙面涂饰",paint,("仅隔墙" if selected else "各墙段")+"（"+("墙内实长" if inside_span else "轴线长")+" × 墙高 − 洞口）× 室内面数")
    total=money(sum(D(str(i['cost'])) for i in boq)) if all(i['cost'] is not None for i in boq) else None
    metrics=dict(areas=areas,total_m2=round(sum(areas.values()),6),paint_m2=paint,doors=len(d["openings"]),estimate=total,currency=d["currency"])
    table(out/"quantities.csv",[["项目键","名称","工程量㎡","单价","小计","依据"]]+[[r['key'],r["label"],r["m2"],r['rate'],r['cost'],r["formula"]] for r in boq])
    table(out/"wall_faces.csv",[["墙段","轴长mm","层高mm","室内面数","单面扣洞㎡","涂饰面积㎡"]]+parts)
    table(out/"schedule.csv",[["编号","空间","完成面","分区面积㎡","收口","风险","复验"]]+[[r[k] for k in ["id","name","material","area","joint","limit","review"]] for r in rooms])
    dump(out/"materials.json",dict(style=style,rooms=rooms))
    dump(out/"estimate.json",dict(revision=d['revision'],metrics=metrics,lines=boq,basis=("分项取价见工程量明细，来源及税费条件待人工核对" if d.get("rate_sources") else d.get("price_basis") or "未提供取价依据"),exclusions=exclusions))
    dump(out/"takeoff.json",ledger(d))
    dump(out/"omni_project.json",exchange(d,cuts))
    if omni:dump(out/"omni_check.json",check_omni(omni,out/"omni_project.json",metrics))
    codes={"oak":"011104002","carpet":"011104001","paint":"011407001"} if d.get("bill_library")=="国标清单（广东2013）.Qdk" else {}
    dump(out/"ths_plan.json",dict(stage="preview",revision=d['revision'],library=d.get('bill_library'),items=[dict(key=r['key'],candidate=codes.get(r["material"]),search=r["label"],unit="m2",quantity=r["m2"]) for r in boq]))
    dump(out/"report.json",dict(status="review" if issues else "ok",issues=issues,revision=d["revision"],metrics=metrics,artifacts=sorted(p.name for p in out.iterdir())))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("source",type=Path);p.add_argument("output",type=Path);p.add_argument("--omni",type=Path)
    args=p.parse_args()
    if args.output.exists():raise SystemExit("new directory required")
    try:run(read(args.source),args.output,args.omni)
    except Exception as e:
        args.output.mkdir(parents=True,exist_ok=True)
        dump(args.output/"report.json",dict(status="blocked",issues=[str(e)],metrics={},artifacts=[]))
        raise SystemExit(str(e))
