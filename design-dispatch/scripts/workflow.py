"""Single controller. Prepares local task cards and never edits design files."""
import sys,subprocess,tempfile
import argparse,json,os,hashlib,atexit
from datetime import datetime,timezone
from pathlib import Path
roles=dict(brief="作业总控",research="场地调研师",base="CAD施工图师",design="空间主创",
 model="三维建模师",cad="CAD施工图师",cost="造价计价师",deck="展板汇报师",qa="作业质检官",release="作业总控")
deps=dict(brief="",research="brief",base="brief",design="brief research base",model="design",
 cad="design",cost="base model cad",deck="research design model cad cost",qa="*",release="qa")
locks=dict(model="SketchUp",cad="AutoCAD",cost="THS",deck="OfficeCLI")
routes={"full-studio":"research base design model cad cost deck","cad-detailing":"base design cad",
 "cost-estimation":"base cost","research-deck":"research design deck","model-only":"base design model",
 "presentation":"deck","review":""}
def stamp():
 return datetime.now(timezone.utc).isoformat(timespec="seconds")
def snapshot(path):
 path=Path(path).resolve(strict=True)
 if not path.is_file() or not path.stat().st_size: raise SystemExit("证据须为非空文件 "+str(path))
 stat=path.stat()
 with path.open("rb") as src: sha=hashlib.file_digest(src,"sha256").hexdigest()
 if stat.st_mtime_ns!=path.stat().st_mtime_ns: raise SystemExit("取证时文件已变更")
 return {"path":str(path),"size":stat.st_size,"sha256":sha}
def guard(path):
 # The operating system releases this advisory lock on crash.
 lock=path.with_suffix(path.suffix+".lock").open("a+b")
 try:
  if os.name=="nt":
   import msvcrt
   lock.seek(0)
   msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
  else:
   import fcntl
   fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except OSError: raise SystemExit("其他总控正在写入，请稍后重读")
 atexit.register(lock.close)
p=argparse.ArgumentParser()
p.add_argument("file",type=Path)
p.add_argument("action",choices="init show batch start accept return ask resolve verify record recheck".split())
p.add_argument("task",nargs="?")
p.add_argument("--route",choices=routes,default="full-studio")
p.add_argument("--only",help="comma separated production tasks")
p.add_argument("--note",default="")
p.add_argument("--recommend")
p.add_argument("--impact")
p.add_argument("--source",choices=["user","evidence","obsolete"])
p.add_argument("--evidence",action="append",default=[])
p.add_argument("--strict",action="store_true")
p.add_argument("--rev",type=int)
p.add_argument("--id",type=int)
p.add_argument("--slots",type=int,default=1)
p.add_argument("--reserve",default="",help="Comma-separated jobs retained by controller")
p.add_argument("--input",action="append",default=[])
a=p.parse_args()
f=a.file
def require(ok,msg):
 if not ok: raise SystemExit(msg)
if a.action=="init": f.parent.mkdir(parents=True,exist_ok=True)
if a.action not in ("show","verify"): guard(f)
if a.action=="init":
 require(not f.exists(),"已有记录，请用 show 续作")
 chosen=set(a.only.split(",") if a.only else routes[a.route].split())
 require(chosen<=set(roles)-{"brief","qa","release"},"未知或保留岗位")
 chosen.update(["brief","qa","release"])
 tasks={}
 for k in roles:
  if k not in chosen: continue
  needs=list(tasks) if deps[k]=="*" else [x for x in deps[k].split() if x in chosen]
  tasks[k]=dict(role=roles[k],needs=needs or ([] if k=="brief" else ["brief"]),lock=locks.get(k),status="pending",revision=0)
 state=dict(scope=a.note,tasks=tasks,history=[],strict=a.strict,created=stamp())
else:
 state=json.loads(f.read_text(encoding="utf-8-sig"))
 tasks=state["tasks"]
# Existing projects need no migration. Keep one open question per project.
decisions=state.setdefault("decisions",[])
question=next((q for q in decisions if q["status"]=="open"),None)
def drift():
 changed=[]
 for key,task in tasks.items():
  for item in task.get("evidence",[]):
   try: ok=item==snapshot(item["path"])
   except (OSError,SystemExit): ok=False
   if not ok: changed.append({"task":key,"path":item["path"]})
 return changed
if a.action=="verify":
 changed=drift()
 print(json.dumps(dict(changed=changed,untracked=[k for k,t in tasks.items() if t["status"]=="accepted" and not t.get("evidence")]),ensure_ascii=False))
 raise SystemExit(1 if changed else 0)
def blocked(k):
 return bool(question and question["task"]==k) or any(d.get("recheck") and d["task"]==k for d in decisions)
def ready(k):
 t=tasks[k]
 return not blocked(k) and t["status"]=="pending" and all(tasks[i]["status"]=="accepted" for i in t["needs"]) and not any(
  t["lock"] and v["lock"]==t["lock"] and v["status"]=="running" for v in tasks.values())
if a.action in ("start","accept","return","ask","resolve","record","recheck"):
 k=a.task
 require(k in tasks and a.note.strip(),"须指定任务和非空 --note")
 t=tasks[k]
 strict=state.get("strict",False)
 if a.rev is not None: require(a.rev==t["revision"],"过期修订号")
 if a.action=="record":
  require(a.source in ("user","evidence") and not blocked(k) and t["status"]!="accepted","记录已定事项须给出处，已验收项变更先退回，有问题先 resolve")
  decisions.append(dict(id=len(decisions)+1,task=k,revision=t["revision"],source=a.source,status="resolved",answer=a.note))
 elif a.action=="recheck":
  d=next((d for d in decisions if d["task"]==k and d["id"]==a.id and d.get("recheck")),None)
  require(d and a.source,"需匹配待复核决定编号和出处")
  d.update(recheck=False,review=a.note,reviewSource=a.source,reviewRevision=t["revision"])
  if a.source=="obsolete": d["status"]="obsolete"
 elif a.action=="ask":
  require(not question,"先解决已提出的问题")
  require(t["status"]!="accepted","已验收，先退回受影响的任务")
  require((a.recommend or "").strip() and (a.impact or "").strip(),"须给出 --recommend 推荐理由和 --impact 影响")
  question=dict(id=len(decisions)+1,task=k,revision=t["revision"],status="open",
                question=a.note,recommendation=a.recommend,impact=a.impact)
  decisions.append(question)
 elif a.action=="resolve":
  require(question and question["task"]==k and a.source,"核对待答任务并提供 --source")
  if strict or a.id is not None: require(a.id==question["id"],"答复需匹配 --id")
  question.update(status="obsolete" if a.source=="obsolete" else "resolved",source=a.source,answer=a.note)
  question=None
 elif a.action=="start":
  require(ready(k),"依赖未完成或重复派单")
  t["status"]="running"
 elif a.action=="accept":
  require(not blocked(k) and t["status"]=="running","尚有待答问题或任务未在执行")
  if strict:
   require(a.rev==t["revision"] and a.evidence,"严格模式需匹配 --rev 并提供 --evidence 文件")
  if k in ("qa","release"):
   changed=drift()
   require(not changed,"已验收文件变更，请先回查 "+str(changed))
  require(all(Path(v).resolve()!=f.resolve() for v in a.evidence),"状态表不可作为证据")
  t["evidence"]=[snapshot(v) for v in a.evidence]
  t["status"]="accepted"
 else:
  require(t["status"]!="pending","尚未开始")
  affected={k}
  for i,v in tasks.items():
   if affected.intersection(v["needs"]): affected.add(i)
  if question and question["task"] in affected:
   question["revision"]=tasks[question["task"]]["revision"]+1
  for d in decisions:
   if d["task"] in affected and d["status"]=="resolved": d["recheck"]=True
  for i in affected:
   v=tasks[i]
   v.pop("evidence",None)
   v["revision"]+=1
   v["status"]="pending"
  state["history"].append({"invalidated":sorted(affected)})
 state["history"].append(dict(at=stamp(),decision_id=a.id,action=a.action,task=k,revision=t["revision"],note=a.note,evidence=t.get("evidence",[])))
cards=[]
if a.action=="batch":
 require(0<=a.slots<=8 and a.note.strip(),"Specify total worker slots 0..8 and --note")
 skip=set(a.reserve.split(",")) if a.reserve else set()
 require(skip<=set(roles),"Unknown reserved job")
 require(not drift(),"Accepted evidence changed. Verify and return affected work first.")
 remaining=max(0,a.slots-sum(t["status"]=="running" and k not in ("brief","design","release") for k,t in tasks.items()))
 for k,t in tasks.items():
  if k in skip|{"brief","design","release"} or not ready(k) or not remaining:continue
  sources=list(a.input)
  if k=="qa":require(sources,"QA requires explicit brief and candidate --input files")
  output=f.resolve().parent.parent/"work"/(k+"-r"+str(t["revision"]))
  require(not output.exists(),"Check prior work before dispatch: "+str(output))
  t["status"]="running"
  with tempfile.TemporaryDirectory(dir=f.resolve().parent) as tmp:
   # Snapshot used solely for rendering a card before committing the batch.
   pre=Path(tmp)/"state.json";pre.write_text(json.dumps(state),encoding="utf8")
   args=[sys.executable,"-B","-X","utf8",Path(__file__).with_name("briefing.py"),pre,k,"--goal",a.note,"--output",output,"--limit","仅本岗位目录，其他文件只读。独占接口 "+str(t["lock"] or "无")]
   for source in sources:args.extend(["--input",source])
   x=subprocess.run(args,capture_output=True,encoding="utf8")
   require(x.returncode==0,x.stderr)
   prompt=x.stdout.replace("项目 "+str(f.resolve().parent)+"\n","项目 "+str(f.resolve().parent.parent)+"\n")
  cards.append(dict(task=k,role=t["role"],revision=t["revision"],lock=t["lock"],output=str(output),prompt=prompt))
  state["history"].append(dict(at=stamp(),action="reserve",task=k,revision=t["revision"],note=a.note,output=str(output)))
  remaining-=1
if a.action!="show":
 data=json.dumps(state,ensure_ascii=False,indent=2)
 if a.action=="init":
  f.parent.mkdir(parents=True,exist_ok=True)
  with f.open("x",encoding="utf8") as out: out.write(data)
 else:
  tmp=f.with_suffix(".tmp-"+os.urandom(6).hex())
  tmp.write_text(data,encoding="utf8")
  os.replace(tmp,f)
print(json.dumps(dict(assignments=cards,waiting=question,recheck=[d["id"] for d in decisions if d.get("recheck")],ready=[k for k in tasks if ready(k)],running=[k for k in tasks if tasks[k]["status"]=="running"],
 complete=tasks["release"]["status"]=="accepted",**state),ensure_ascii=False))
