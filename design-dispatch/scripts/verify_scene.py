"""Cross-file consistency checks for the standard single-floor route."""
import csv,hashlib,zipfile,json,math,sys,re
from pathlib import Path
from xml.etree import ElementTree as ET
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'modules/studio'))
from geo import validate,need,Polygon
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def linked_file(base, ref, boundary, message):
    target=(base/ref).resolve()
    scope=boundary.resolve()
    need(target.is_relative_to(scope) and target.is_file(),message)
    return target
def checked_subdir(root, name):
    folder=root/name
    need(folder.resolve().is_relative_to(root.resolve()),"outside project "+name)
    return folder
def sha(p):
    with p.open('rb') as stream:return hashlib.file_digest(stream,"sha256").hexdigest()
def dxf(path):
    rows=path.read_text(encoding='ascii').splitlines()
    need(len(rows)%2==0,"DXF truncated")
    entities=[]
    for code,val in zip(rows[::2],rows[1::2]):
        if code.strip()=="0":entities.append({'0':val})
        elif entities:entities[-1][code.strip()]=val
    result=[];pts=None
    for e in entities:
        if e['0']=='POLYLINE' and e.get("8")=="SPACES":
            need(int(e["70"])&1,'DXF unclosed area');pts=[]
        if e['0']=='VERTEX' and pts is not None:pts.append([float(e["10"]),float(e["20"])])
        if e['0']=='SEQEND' and pts is not None:
            need(Polygon(pts).is_valid,'DXF invalid area')
            result.append(pts);pts=None
    return result
def obj(path):
    points=[];floors={};verts={};name=None
    for line in path.read_text(encoding='utf8').splitlines():
        if line.startswith("o "):name=line[2:]
        if line.startswith("v "):points.append(tuple(map(float,line.split()[1:])))
        if line.startswith("f "):
            pts=[points[int(i.split('/')[0])-1] for i in line.split()[1:]]
            verts.setdefault(name,set()).update(pts)
            if name.startswith("floor_"):
                k=name[6:];floors[k]=floors.get(k,0)+Polygon([p[:2] for p in pts]).area/1e6
    return floors,verts
def verify(root,candidate=False):
    root=Path(root).resolve(strict=True)
    doc=read(root/"input.json");areas,cuts=validate(doc);issues=[];notes=[]
    for name in (() if candidate else ("architecture","interiors","authoring","studio")):
        f=checked_subdir(root,name);report=read(f/"report.json")
        need(report['revision']==doc['revision'],name+' revision mismatch')
        need(report['status'] in ("ok","review","blocked"),name+" status")
        need(report['status']!="blocked",name+" blocked "+str(report['issues'])[:420])
        notes.extend({name:q} for q in report["issues"] if isinstance(q,dict) and q.get("severity")=="info")
        if report['status']=="review":issues.append({name:report["issues"]})
        for item in report["artifacts"]:
            x=linked_file(f,item,f,"missing "+item)
            need(x.stat().st_size>0,"missing "+item)
    if (root/"exchange").is_dir():
        from exchange import verify_directory
        from spatial import normalize
        exchange=root/"exchange"
        need(read(exchange/"project.json")==normalize(doc),"Exchanged source differs")
        verify_directory(exchange)
        measured=read(exchange/"areas.json")
        for key,value in measured["rooms"].items():
            need(value["axis_m2"] is not None and abs(areas[key]-value["axis_m2"])<.0001,key+" independent area mismatch")
        for check in measured["checks"]:
            if check["status"]!="met":issues.append({"area_requirement":check})
        notes.extend({"measurement":n} for n in measured["unresolved"])
    if not candidate:
        ar=read(root/'architecture/report.json')['metrics']
        need(abs(ar["area_m2"]-sum(areas.values()))<0.01,"architecture area")
    else:
        inspection=read(root/"architecture/checks.json")
        need(inspection["revision"]==doc["revision"],"Architecture revision")
        metrics={c["id"]:c["actual"] for c in inspection["checks"]}
        need(all(abs(metrics["space:"+k+":area"]-a)<.001 for k,a in areas.items()),"Architectural schedule")
        need(metrics["total:seats"]==sum(r["seats"] for r in doc["spaces"]),"Architecture seats")
        need(all(r["status"]=="met" for r in inspection["requirements"]),"Unresolved architectural requirement")
    cad=root/"authoring";g=read(cad/'geometry.json')
    poly=dxf(cad/'plan.dxf');floor,verts=obj(cad/'model.obj')
    need(len(poly)==len(areas)==len(floor)==len(g['spaces']),"space count")
    for room,ring in zip(doc["spaces"],poly):
        k=room["id"]
        need(len(ring)==len(room["polygon"]) and all(math.dist(a,b)<.001 for a,b in zip(ring,room["polygon"])),k+" DXF coordinates")
        need(abs(floor[k]-areas[k])<.0001,k+" OBJ floor area")
        need({tuple(round(v,3) for v in point[:2]) for point in verts['floor_'+k]}=={tuple(round(v,3) for v in point) for point in room["polygon"]},k+" OBJ boundary")
    for box in g['boxes']+g.get('parts',[]):
        for suffix,z in [("_top",box["z1"]),("_bottom",box["z0"])]:
            need({tuple(round(x,3) for x in (u,v,z)) for u,v in box["polygon"]}=={tuple(round(x,3) for x in pt) for pt in verts[box['id']+suffix]},box['id']+" solid")
    columns={b['column']:b for b in g["boxes"] if b.get("kind")=="column"}
    need(set(columns)=={c["id"] for c in doc.get("columns",[])},"Column count")
    for c in doc.get("columns",[]):
        need({tuple(p) for p in columns[c["id"]]["polygon"]}=={tuple(p) for p in c["polygon"]},"Column moved "+c["id"])
    for w in doc['walls']:
        boxes=[x for x in g['boxes'] if x['wall']==w['id']]
        cut=cuts[w["id"]]
        v=sum(Polygon(x['polygon']).area*(x['z1']-x['z0']) for x in boxes)
        need(abs(v-(cut["length"]*doc["height"]-cut["deduct"]*1e6)*w['thickness'])<1,"door volume "+w["id"])
    if (root/"technical").exists() or (root/"studio/takeoff.json").exists():
        from takeoff import verify_ledger
        from detail_sheets import verify as verify_details
        q=verify_ledger(root,doc)
        verify_details(root,doc,q)
        if q["missing_rates"]:issues.append({"missing_price_evidence":q["missing_rates"]})
    est=read(root/'studio/estimate.json');m=est['metrics']
    need(m['areas']==areas,"quantity area")
    with (root/'studio/quantities.csv').open(encoding='utf-8-sig',newline='') as stream:
        rows=list(csv.reader(stream))[1:]
    bill_areas=areas
    if doc.get("quantity_policy",{}).get("floor")=="net":
        bill_areas={k:v["net_m2"] for k,v in measured["rooms"].items()}
    need(len(rows)==len(areas)+1 and all(abs(float(row[2])-bill_areas[row[0][2:]])<.0001 for row in rows[:-1]),'bill rows')
    if m['estimate'] is not None:need(abs(sum(float(row[4]) for row in rows)-m['estimate'])<.005,"sum")
    if "quantity_policy" in doc:
        need(abs(q["bill"][-1]["quantity_m2"]-float(rows[-1][2]))<.0001,"scoped wall allowance")
    else:
        need(abs(sum((w['length']*doc['height']/1e6-w['deduct'])*w['faces'] for w in cuts.values())-float(rows[-1][2]))<.0001,"wall allowance")
    lay=read(root/"interiors/layouts.json");best=next(v for v in lay['variants'] if v['id']==lay['selected_variant_id'])
    need(g.get('fixtures')==best['fixtures'],'furniture revision differs')
    need(best['status']!='blocked','selected layout blocked')
    if doc.get("layout_solution"):
        from planning import verify_plan
        solution=doc["layout_solution"]
        need(solution["fixtures"]==g["fixtures"],"Proposed layout replaced")
        fresh=verify_plan(doc,g["fixtures"],solution["clearance_mm"])
        need(fresh["paths"]==best["paths"],"Entrance path differs from reopened model")
        if "door_swing" in best:
            need(fresh["door_swing"]==best["door_swing"],"Door opening direction differs")
    if best["status"]=="ok":
        need(all(q["path"].get("checked") and q["path"].get("door_sources") and q["path"]["reachable_fraction"]==1 for q in best["space_reviews"]),"incomplete connectivity")
        need(best["metrics"]["placed_seats"]==sum(x["seats"] for x in doc["spaces"]),"seat count")
    rel=root/"release";board=(rel/"index.html").read_text(encoding="utf8")
    for ref in re.findall(r'(?:src|href)="([^"]+)"',board):
        linked_file(rel,ref,root,'missing linked file '+ref)
    if (rel/"studio.blend").exists():
        b=read(rel/"blender-readback.json")
        need(b['revision']==doc['revision'] and b['fixtures']==sorted(f['id'] for f in best['fixtures']),"Blender fixtures")
    if (rel/'summary.json').exists() or (rel/'interior.png').exists() or 'required_outputs' in doc:
        from delivery import verify_delivery
        verify_delivery(root,doc,g)
    elif (rel/'presentation.pptx').exists():
        with zipfile.ZipFile(rel/'presentation.pptx') as z:
            need(z.testzip() is None,"PPTX CRC")
            texts=[e.text or '' for item in z.namelist() if re.fullmatch(r'ppt/slides/slide\d+\.xml',item) for e in ET.fromstring(z.read(item)).iter() if e.tag.endswith('}t')]
            need(any(doc['revision'] in t for t in texts) and all(any(room['name'] in t and f"{areas[room['id']]:,.2f}" in t for t in texts) for room in doc['spaces']),"slide mapping")
            if m["estimate"] is not None:need(any(f"{m['estimate']:,.2f}" in t for t in texts),"slide cost")
    if (cad/"plan.dwg").exists():
        with (cad/"plan.dwg").open('rb') as f:need(f.read(2)==b'AC',"DWG header")
        dwg=read(cad/"dwg-readback.json")
        need(dwg["revision"]==doc["revision"] and len(dwg["areas_m2"])==len(areas) and all(abs(x-y)<.001 for x,y in zip(dwg["areas_m2"],sorted(areas.values()))),"DWG area evidence")
    if (cad/"model.skp").exists():
        report=read(cad/"skp-readback.json")
        need(report["matched_groups"]==report["groups"]>0 and report["max_group_bbox_error_mm"]<.1 and report["bytes"]==(cad/"model.skp").stat().st_size,"SKP evidence")
    return dict(notes=notes,revision=doc['revision'],status='review' if issues else 'ok',issues=issues,metrics=m,layout=best['id'],checks=(['Wall elevations, dimensions and assemblies','Component and price ledger'] if (root/"technical").exists() else [])+['DXF floor polygons','OBJ floors and wall volumes','area schedule','bill quantities','linked presentation','revision agreement'],scope="Concept sample only. Check native files and design manually before use.")
