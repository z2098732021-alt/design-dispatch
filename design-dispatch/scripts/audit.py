"""Read-only, scope-driven design checks. Print JSON, never approve a project."""
import argparse,csv,hashlib,importlib.util,json,math,re,shutil,subprocess,sys,zipfile
from pathlib import Path
import posixpath
from urllib.parse import unquote
from fractions import Fraction
from xml.etree import ElementTree as ET
BASE=Path(__file__).resolve().parents[1]
def load(p):
 return Path(p).read_text(encoding="utf-8-sig")
def unique(rows,key):
 by={}
 for r in rows:
  name=r[key]
  if not name or name in by:raise ValueError("空编号或重复 "+str(name))
  by[name]=r
 return by
def inspect(spec,root):
 issues=[]; manual=[]; seen={}; checks=[]
 def check(ok,msg):
  if not ok:issues.append(msg)
 def path(value):
  p=(root/value).resolve(strict=True)
  if not p.is_file() or p.stat().st_size==0:raise ValueError(str(p)+" 文件缺失或为空")
  if str(p) not in seen:
   with p.open("rb") as f:seen[str(p)]=hashlib.file_digest(f,"sha256").hexdigest()
  return p
 def contract(file,name):
  import jsonschema
  data=json.loads(load(path(file)))
  schema=json.loads(load(BASE/"references"/(name+".schema.json")))
  for err in jsonschema.Draft202012Validator(schema).iter_errors(data):
   check(False,name+" "+err.json_path+" "+err.message[:140])
  return data
 def geometry():
  try:
   from shapely.geometry import Polygon
  except ImportError:
   import os
   sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
   from simple_polygon import Polygon
   manual.append("采用内置二维单环检查，孔洞、曲线与跨区碰撞需要额外复核。")
  d=contract(spec["design"],"design_spec")
  if d["units"]!="mm":raise ValueError("坐标需换算为毫米")
  rooms=unique(d["spaces"],"id");walls=unique(d["walls"],"id")
  mats=unique(d["materials"],"code");construct=unique(d["constructions"],"code")
  doors=unique(d["openings"],"id")
  check(bool(rooms),"无空间")
  tol=float(spec.get("tolerance_m2",0.01))
  if not math.isfinite(tol) or tol<0:raise ValueError("容差无效")
  if spec.get("areas"):
   with path(spec["areas"]).open(encoding="utf-8-sig",newline="") as f:
    areas=unique(csv.DictReader(f),spec.get("id_column","编号"))
   check(rooms.keys()==areas.keys(),"图量编号差异 "+str(sorted(set(rooms)^set(areas))))
  else:areas={}
  matched=0
  for key,row in rooms.items():
   poly=Polygon(row["polygonMm"])
   check(poly.is_valid and poly.area>0,key+" 边界无效")
   m=poly.area/1e6
   check(abs(m-row["areaSqm"])<=tol+1e-9,f"{key} 设计记录 {row['areaSqm']} 与多边形 {m:.5f} 不符")
   if key in areas:
    v=float(areas[key][spec.get("area_column","闭合面积㎡")])
    ok=abs(v-m)<=tol+1e-9
    check(ok,f"{key} CAD 表 {v} 与多边形 {m:.5f} 不符")
    matched+=int(ok)
   for k,code in row["finishes"].items():
    if k.endswith("MaterialCode") and code:check(code in mats,key+" 未知材料 "+code)
  for key,w in walls.items():
   check(w["startMm"]!=w["endMm"],key+" 零长度墙")
   if w.get("constructionCode"):check(w["constructionCode"] in construct,key+" 做法未定义")
  for key,o in doors.items():
   w=walls.get(o["wallId"])
   check(w is not None,key+" 未找到宿主墙")
   if w:check(o["sillHeightMm"]+o["heightMm"]<=w["heightMm"],key+" 洞口高于墙体，复核标高基点")
  for f in d.get("furniture",[]):check(f["spaceId"] in rooms,f["id"]+" 空间不存在")
  checks.append(dict(spaces=len(rooms),walls=len(walls),openings=len(doors),cad_matches=matched,tolerance_m2=tol))
  manual.append("分区多边形不自动扣柱或孔洞。须复核实际净空、结构关系、跨层边界和面积口径。")
 def boq():
  b=contract(spec["boq"],"boq_plan")
  items=[i for s in b["sections"] for i in s["bills"]]
  rec=b["reconciliation"]
  check(bool(items) and len(items)==rec["plannedBillCount"],"清单计划条数不符或为空")
  for i in items:check(bool(i["formula"].strip() and i["features"].strip()),i["billCode"]+" 缺算式或项目特征")
  if spec.get("require_readback",True):
   check(rec["status"]=="verified" and rec["actualBillCount"]==len(items) and not rec["missingQuotaCount"] and not rec.get("discrepancies"),"计价反查未通过")
  checks.append(dict(bills=len(items),reported_total=rec["totalCostCny"]))
  manual.append("计价状态来自输入文件，另须重开斯维尔工程比对实际费率、项目及金额。")
 def file(entry):
  p=path(entry["path"]);ext=p.suffix.lower()
  r=dict(name=p.name,bytes=p.stat().st_size);checks.append(r)
  for option,extensions in {"mm":[".pdf"],"decode":[".mp4",".mov"],"offline":[".pptx"]}.items():
   if option in entry:check(ext in extensions,p.name+" 不适用 "+option)
  if "sha256" in entry:check(seen[str(p)]==entry["sha256"],p.name+" 内容变更")
  if ext in (".pptx",".zip",".docx",".xlsx"):
   with zipfile.ZipFile(p) as z:
    check(z.testzip() is None,p.name+" CRC 错误")
    if ext==".pptx":
     ids=ET.fromstring(z.read("ppt/presentation.xml")).findall("./{*}sldIdLst/{*}sldId")
     slides=[n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml",n)]
     check(len(ids)==len(slides)>0,p.name+" 页序与部件不一致")
     r["pages"]=len(ids)
     members=set(z.namelist())
     def links(part):
      folder,file=posixpath.split(part)
      relpath=posixpath.join(folder,"_rels",file+".rels")
      mapping={}
      if relpath in members:
       for e in ET.fromstring(z.read(relpath)):
        kind=e.get("Type","").split("/")[-1]
        if e.get("TargetMode")=="External":continue
        target=posixpath.normpath(posixpath.join(folder,unquote(e.get("Target")))).lstrip("/")
        check(target in members,p.name+" 缺少关联文件 "+target)
        mapping[e.get("Id")]=(kind,target)
      return mapping
     refs=links("ppt/presentation.xml")
     ordered=[refs[next(v for k,v in i.attrib.items() if k.endswith("}id"))][1] for i in ids]
     check(set(ordered)==set(slides),p.name+" 页面引用异常")
     videos=set();video_pages=0
     for slide in ordered:
      slide_refs=links(slide)
      used={v for e in ET.fromstring(z.read(slide)).iter() for k,v in e.attrib.items() if k.endswith(("}link","}embed","}id"))}
      media={target for rid,(kind,target) in slide_refs.items() if rid in used and (kind=="video" or (kind=="media" and target.lower().endswith((".mp4",".wmv",".mov",".m4v"))))}
      videos.update(media)
      video_pages+=bool(media)
     r.update(videos=len(videos),video_pages=video_pages)
     if entry.get("offline"):
      for n in z.namelist():
       if n.endswith(".rels"):
        for e in ET.fromstring(z.read(n)):
         if e.get("TargetMode")=="External" and e.get("Type","").split("/")[-1] in ("image","audio","video","media","oleObject"):
          check(False,p.name+" 外链依赖 "+n)
     manual.append(p.name+" 需实际放映、检查原稿覆盖、可编辑性和停讲点。")
  elif ext==".pdf":
   try:
    import pypdfium2 as pdfium
   except ImportError:
    import pymupdf
    with pymupdf.open(p) as d:
     r["pages"]=len(d)
     check(not d.needs_pass and len(d)>0,p.name+" 加密或无页")
     for i,page in enumerate(d,1):
      pix=page.get_pixmap(matrix=pymupdf.Matrix(0.25,0.25),colorspace=pymupdf.csGRAY)
      check(min(pix.samples)!=max(pix.samples),f"{p.name} 第{i}页缩略图纯色，需复查")
      if "mm" in entry:
       check(all(abs(a*25.4/72-b)<=1 for a,b in zip((page.rect.width,page.rect.height),entry["mm"],strict=True)),f"{p.name} 第{i}页图幅不符")
   else:
    with pdfium.PdfDocument(str(p)) as d:
     r["pages"]=len(d)
     check(len(d)>0,p.name+" 无页")
     for i in range(len(d)):
      page=d[i]
      try:
       w,h=page.get_size()
       if max(w,h)>20000:raise ValueError("图幅异常，请手动检查")
       bitmap=page.render(scale=min(.25,1500/max(w,h)),grayscale=True)
       try:
        buf=bytes(bitmap.buffer)
        check(min(buf)!=max(buf),f"{p.name} 第{i+1}页缩略图纯色，需复查")
       finally:bitmap.close()
       if "mm" in entry:
        check(all(abs(a*25.4/72-b)<=1 for a,b in zip((w,h),entry["mm"],strict=True)),f"{p.name} 第{i+1}页图幅不符")
      finally:page.close()
   manual.append(p.name+" 需按实寸看文字重叠、线宽、可读性与裁边。")
  elif ext in (".skp",".dwg"):
   with p.open("rb") as f:header=f.read(64)
   if ext==".dwg":check(bool(re.match(rb"AC\d{4}",header)),p.name+" DWG 文件头异常")
   else:check("SketchUp Model".encode("utf-16le") in header,p.name+" SKP 文件头异常")
   manual.append(p.name+" 仅验证文件头，须在原软件重开并核对几何及场景。")
  elif ext in (".mp4",".mov"):
   args=["ffprobe","-v","error","-select_streams","v:0","-show_entries","stream=width,height,avg_frame_rate:format=duration","-of","json",str(p)]
   data=json.loads(subprocess.check_output(args,timeout=120))
   v=data["streams"][0]
   r.update(width=v["width"],height=v["height"],fps=float(Fraction(v["avg_frame_rate"])),seconds=float(data["format"]["duration"]))
   if entry.get("decode"):
    subprocess.run(["ffmpeg","-v","error","-xerror","-nostdin","-i",str(p),"-f","null","-"],check=True,timeout=3600)
    r["decoded"]=True
   manual.append(p.name+" 帧率为平均值，原生运动、接缝与放映流畅度需另查。")
  else:manual.append(p.name+" 仅检查非空及摘要。")
  for key in ("pages","videos","video_pages","width","height","fps"):
   if key in entry:check(r.get(key)==entry[key],f"{p.name} {key} 实际 {r.get(key)} 预期 {entry[key]}")
 def attempt(label,func):
  try:func()
  except Exception as e:issues.append(f"{label}: {type(e).__name__} {str(e)[:280]}")
 allowed={"files","design","areas","id_column","area_column","tolerance_m2","boq","require_readback"}
 check(not set(spec)-allowed,"未知配置项 "+str(sorted(set(spec)-allowed)))
 check(bool(spec.get("files") or spec.get("design") or spec.get("boq")),"未列验收对象")
 if "areas" in spec:check(bool(spec.get("design")),"面积比对缺设计依据")
 if "design" in spec:attempt("geometry",geometry)
 if "boq" in spec:attempt("boq",boq)
 for ent in spec.get("files",[]):
  check(not set(ent)-{"path","sha256","offline","mm","pages","videos","video_pages","width","height","fps","decode"},"文件检查项未知 "+str(ent))
  attempt(str(ent.get("path")),lambda:file(ent))
 return dict(automated_checks_ok=not issues,issues=issues,checks=checks,manual=manual,sha256=seen)
if __name__=="__main__":
 parser=argparse.ArgumentParser()
 parser.add_argument("plan",nargs="?",type=Path)
 parser.add_argument("--doctor",action="store_true")
 a=parser.parse_args()
 if a.doctor:
  print(json.dumps(dict(python=sys.version.split()[0],modules={n:bool(importlib.util.find_spec(n)) for n in ["jsonschema","shapely","pymupdf","pypdfium2","numpy"]},tools={n:shutil.which(n) for n in ["officecli","ffmpeg","ffprobe","blender"]}),ensure_ascii=False))
 elif a.plan:
  result=inspect(json.loads(load(a.plan)),a.plan.resolve().parent)
  print(json.dumps(result,ensure_ascii=False,indent=2))
  raise SystemExit(0 if result["automated_checks_ok"] else 1)
 else:parser.error("提供验收 JSON 或 --doctor")
