"""Build a synthetic two-zone review package and recheck it. No GUI or AI API."""
from pathlib import Path
import csv,sys,os,json,zipfile,subprocess
scripts=Path(__file__).resolve().parent
sys.path.insert(0,str(scripts))
from audit import inspect
from simple_polygon import Polygon
def require(ok,reason):
    if not ok:raise ValueError(reason)
def write(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
def pdf(path):
    content=b"""0.98 0.98 0.96 rg 0 0 720 510 re f
0.08 0.21 0.22 rg BT /F1 24 Tf 60 451 Td (01   /   SMALL STUDIO) Tj ET
BT /F1 10 Tf 60 427 Td (SCHEMATIC ZONING   /   8.00 x 4.00 m   /   32.00 sqm) Tj ET
0.87 0.92 0.89 rg 60 100 225 300 re f
0.95 0.88 0.76 rg 285 100 375 300 re f
0.08 0.21 0.22 RG 3 w 60 100 600 300 re S
1 w [5 4] 0 d 285 100 m 285 400 l S [] 0 d
0.08 0.21 0.22 rg BT /F1 16 Tf 116 263 Td (A   /   Meet) Tj 0 -24 Td (12.00 sqm) Tj ET
BT /F1 16 Tf 415 263 Td (B   /   Work) Tj 0 -24 Td (20.00 sqm) Tj ET
BT /F1 10 Tf 60 65 Td (FUNCTIONAL AREAS ONLY    /    DIMENSIONS IN DXF ARE MILLIMETRES    /    NOT FOR CONSTRUCTION) Tj ET"""
    objs=[b"<</Type/Catalog/Pages 2 0 R>>",b"<</Type/Pages/Count 1/Kids[3 0 R]>>",
          b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 720 510]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
          b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",b"<</Length "+str(len(content)).encode()+b">>\nstream\n"+content+b"\nendstream"]
    buf=bytearray(b"%PDF-1.4\n");off=[]
    for i,obj in enumerate(objs,1):
        off.append(len(buf));buf.extend(f"{i} 0 obj\n".encode()+obj+b"\nendobj\n")
    start=len(buf)
    buf.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for n in off:buf.extend(f"{n:010d} 00000 n \n".encode())
    buf.extend(f"trailer\n<</Size 6/Root 1 0 R>>\nstartxref\n{start}\n%%EOF\n".encode())
    path.write_bytes(buf)
def main(out):
    out.mkdir(parents=True,exist_ok=False)
    root=out/"case"
    def call(name,*args):
        return subprocess.check_output([sys.executable,"-B","-X","utf8",scripts/name,*args],encoding="utf8")
    call("project.py","new",root,"--only","cad","--note","Synthetic two-zone geometry check")
    control=root/".workflow";stage=root/"04_cad";drawing=stage/"zones.dxf";areas=stage/"areas.csv";page=stage/"zones.pdf"
    def step(action,task,*files):
        args=[control/"design.json",action,task,"--rev","0","--note","Synthetic integration test only"]
        for f in files:args+=["--evidence",f]
        return json.loads(call("workflow.py",*args))
    step("start","brief")
    rooms=[]
    for id_,name,x1,x2,area in [("A","Meet",0,3000,12),("B","Work",3000,8000,20)]:
        rooms.append(dict(id=id_,name=name,zone=name,polygonMm=[[x1,0],[x2,0],[x2,4000],[x1,4000]],areaSqm=area,floorLevelMm=0,ceilingHeightMm=3000,
                          finishes=dict(floorMaterialCode="F",wallMaterialCode="W",ceilingMaterialCode="C")))
    spec=root/"00_brief/design_spec.json"
    write(spec,dict(schemaVersion="1.0.0",project=dict(projectId="SAMPLE",title="Studio",courseName="Example",projectType="office",baseDrawingPath=None),
          units="mm",constraints=dict(leavePersonalFieldsBlank=True,forbidAiFakeModel=True,strictDrawingWhitelist=["zones"]),
          concept=dict(theme="Studio",style="Simple",narrative="Two functional areas",palette=[dict(name=str(i),hex=c,role="example") for i,c in enumerate(["#193839","#DFEAE4","#F1DFC2"])],zoningStrategy="Front to back",circulation="Open"),
          spaces=rooms,walls=[],openings=[],materials=[dict(code=c,name=n,category=n,spec="demo",unit="m2") for c,n in zip("FWC",["floor","wall","ceiling"])],
          constructions=[],deliverableScope=dict(needResearch=False,need3dModel=False,needCad=True,needCost=False,needPptx=False,needBoardPdf=False)))
    step("accept","brief",spec);step("start","cad")
    lines=["0","SECTION","2","HEADER","9","$ACADVER","1","AC1009","0","ENDSEC","0","SECTION","2","ENTITIES"]
    for room in rooms:
        lines+=["0","POLYLINE","8",room["id"],"66","1","70","1","10","0","20","0","30","0"]
        for x,y in room["polygonMm"]:lines+=["0","VERTEX","8",room["id"],"10",str(x),"20",str(y),"30","0"]
        lines+=["0","SEQEND","8",room["id"]]
    drawing.write_text("\n".join(lines+["0","ENDSEC","0","EOF",""]),encoding="ascii")
    parsed=drawing.read_text(encoding="ascii").splitlines()
    zones={}
    for i in range(0,len(parsed),2):
        if parsed[i:i+2]==["0","VERTEX"]:zones.setdefault(parsed[i+3],[]).append([int(parsed[i+5]),int(parsed[i+7])])
    with areas.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f);w.writerow(["编号","闭合面积㎡"])
        for k,points in zones.items():w.writerow([k,Polygon(points).area/1e6])
    pdf(page)
    step("accept","cad",drawing,areas,page)
    step("start","qa")
    rows=[dict(path="../04_cad/"+f.name,name=f.name) for f in [drawing,areas,page]]
    audit=control/"audit.json";manifest=control/"release.json"
    plan=dict(design="../00_brief/design_spec.json",areas="../04_cad/areas.csv",files=[dict(path=r["path"]) for r in rows])
    plan["files"][-1].update(pages=1)
    write(audit,plan);write(manifest,rows)
    report=inspect(plan,control)
    require(report["automated_checks_ok"] and report["checks"][0]["cad_matches"]==2,report["issues"])
    check=control/"review/check.json";write(check,report)
    step("accept","qa",audit,manifest,check,drawing,areas,page)
    step("start","release")
    z=root/"07_最终提交"/"studio.zip"
    call("project.py","pack",root,"--out",z)
    with zipfile.ZipFile(z) as arch:
        require(len(arch.namelist())==3 and arch.read("zones.pdf")==page.read_bytes(),"ZIP readback")
    require(step("accept","release",z)["complete"],"incomplete")
    print(json.dumps(dict(sample="two zones",m2=[12,20],pdf_pages=1,zip_files=3,verified=True)))
if __name__=="__main__":main(Path(sys.argv[1]).resolve())
