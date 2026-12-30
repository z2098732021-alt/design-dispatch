"""Local tests use isolated data. No real dispatch, no change to projects."""
import json,os,subprocess,sys,tempfile,unittest,zipfile
from pathlib import Path
S=Path(__file__).resolve().parents[1]/"scripts"
def cmd(script,*args,fail=False):
 r=subprocess.run([sys.executable,"-B","-X","utf8",S/(script+".py"),*args],capture_output=True,encoding="utf8")
 if bool(r.returncode)!=fail:raise AssertionError((args,r.stdout,r.stderr))
 return r.stdout
def dump(p,obj):p.write_text(json.dumps(obj,ensure_ascii=False),encoding="utf8")
class TestStudio(unittest.TestCase):
 def setUp(self):
  t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
  self.dir=Path(t.name).resolve();self.root=self.dir/"新 空间";self.c=self.root/".workflow";self.f=self.c/"design.json"
  self.e=self.dir/"依据.txt";self.e.write_text("sample",encoding="utf8")
 def flow(self,*args,fail=False):
  r=cmd("workflow",self.f,*args,"--note","模拟记录",fail=fail)
  return None if fail else json.loads(r)
 def done(self,k,*extra):
  self.flow("start",k)
  return self.flow("accept",k,"--rev","0","--evidence",self.e,*extra)
 def test_batch(self):
  self.flow("init","--strict")
  self.done("brief")
  self.assertEqual(self.flow("batch","--slots","0")["assignments"],[])
  one=self.flow("batch","--slots","1")["assignments"]
  self.assertEqual([q["task"] for q in one],["research"])
  self.assertIn(str(self.root),one[0]["prompt"])
  self.assertIn(str(self.e),one[0]["prompt"])
  self.assertNotIn("state.json",one[0]["prompt"])
  self.assertFalse(self.flow("batch","--slots","1")["assignments"])
  self.assertEqual(self.flow("batch","--slots","2")["assignments"][0]["task"],"base")
  for k in ("base","research"):self.flow("accept",k,"--rev","0","--evidence",self.e)
  self.assertFalse(self.flow("batch","--slots","2")["assignments"])
  self.done("design")
  self.assertEqual({q["lock"] for q in self.flow("batch","--slots","2")["assignments"]},{"AutoCAD","SketchUp"})
  self.e.write_text("changed",encoding="utf8")
  self.flow("batch",fail=True)
 def test_routes(self):
  for route in ("full-studio","cad-detailing","cost-estimation","research-deck","model-only","presentation","review","custom"):
   self.f=self.dir/(route+".json")
   s=self.flow("init",*(["--only","cad"] if route=="custom" else ["--route",route]))
   while not s["complete"]:
    self.assertTrue(s["ready"])
    for k in s["ready"]:s=self.done(k)
   self.assertTrue(s["complete"])
 def test_resume_and_decisions(self):
  self.flow("init","--strict")
  self.flow("start","brief")
  self.flow("accept","brief",fail=True)
  self.flow("accept","brief","--rev","0","--evidence",self.e)
  opts=["--recommend","建议保留","--impact","影响图纸"]
  self.flow("ask","base",*opts)
  self.flow("ask","research",*opts,fail=True)
  self.flow("start","base",fail=True)
  self.done("research")
  self.assertEqual(self.flow("show")["waiting"]["task"],"base")
  self.flow("resolve","base","--source","user","--id","2",fail=True)
  self.flow("resolve","base","--source","user","--id","1")
  self.done("base")
  self.flow("record","design","--source","evidence")
  self.done("design")
  self.done("model")
  self.flow("start","cad")
  self.flow("ask","cad",*opts)
  self.flow("accept","cad","--rev","0","--evidence",self.e,fail=True)
  self.flow("resolve","cad","--source","evidence","--id","3")
  self.flow("accept","cad","--rev","0","--evidence",self.e)
  s=self.flow("return","cad")
  self.assertEqual(s["recheck"],[3])
  self.assertEqual(s["tasks"]["model"]["status"],"accepted")
  self.assertEqual(set(s["history"][-2]["invalidated"]),set("cad cost deck qa release".split()))
  self.flow("recheck","cad","--id","3","--source","evidence")
  self.flow("start","cad")
  self.flow("accept","cad","--rev","0","--evidence",self.e,fail=True)
  self.flow("accept","cad","--rev","1","--evidence",self.e)
  self.e.write_text("changed")
  self.flow("verify",fail=True)
 def test_package(self):
  cmd("project","new",self.root,"--only","deck","--note","范围")
  cmd("project","new",self.root,"--only","deck","--note","范围",fail=True)
  asset=self.root/"06_presentation"/"演示.txt";asset.write_text("final")
  plan=self.c/"audit.json";manifest=self.c/"release.json"
  name="../06_presentation/演示.txt"
  dump(plan,{"files":[{"path":name}]})
  dump(manifest,[{"path":name,"name":"答辩/原稿.txt"}])
  self.done("brief");self.done("deck")
  self.done("qa","--evidence",plan,"--evidence",manifest,"--evidence",asset)
  self.flow("start","release")
  z=self.dir/"交付.zip"
  args=["pack",self.root,"--out",z]
  dump(manifest,[])
  cmd("project",*args,fail=True)
  self.assertFalse(z.exists())
  dump(manifest,[{"path":name,"name":"答辩/原稿.txt"}])
  cmd("project",*args)
  cmd("project",*args,fail=True)
  with zipfile.ZipFile(z) as archive:self.assertEqual(archive.read("答辩/原稿.txt"),b"final")
  self.assertTrue(self.flow("accept","release","--rev","0","--evidence",z)["complete"])
 def test_audit_errors(self):
  p=self.dir/"a.json"
  for spec in ({},{"files":[{"path":"missing.pdf"}]},{"files":[{"path":str(self.e),"pages":1}]},{"areas":"table.csv"}):
   dump(p,spec);r=json.loads(cmd("audit",p,fail=True))
   self.assertFalse(r["automated_checks_ok"])
 def test_task_card(self):
  self.flow("init","--strict","--route","presentation")
  self.flow("record","brief","--source","user")
  self.done("brief")
  args=[self.f,"deck","--output",self.root,"--limit","不可覆盖","--goal","重排"]
  cmd("briefing",*args,fail=True)
  self.flow("start","deck")
  prompt=cmd("briefing",*args)
  for expected in ["模拟记录","OfficeCLI","不可覆盖","deck R0",str(self.e)]:self.assertIn(expected,prompt)
  self.flow("ask","deck","--recommend","方案甲","--impact","改页序")
  cmd("briefing",*args,fail=True)
  self.flow("return","brief")
  self.assertEqual(self.flow("show")["waiting"]["task"],"deck")
 def test_boq(self):
  import importlib.util
  if not importlib.util.find_spec("jsonschema"):self.skipTest("install jsonschema for cost checks")
  b=self.dir/"清单.json";p=self.dir/"plan.json"
  bill=dict(billCode="B1",billName="地面",unit="m2",quantity=3,formula="1*3",features="样例",quotas=[dict(quotaCode="Q",quotaName="示例",quantity=3)])
  rec=dict(status="verified",plannedBillCount=1,actualBillCount=1,missingQuotaCount=0,totalCostCny=10)
  data=dict(schemaVersion="1.0.0",projectName="试验",regionStandard="样本",sourceFiles={},sections=[dict(sectionName="地面",bills=[bill])],reconciliation=rec)
  dump(p,dict(boq=b.name));dump(b,data)
  self.assertTrue(json.loads(cmd("audit",p))["automated_checks_ok"])
  rec["actualBillCount"]=0;dump(b,data)
  self.assertIn("计价反查",cmd("audit",p,fail=True))
 def test_backward_compatibility(self):
  self.flow("init","--route","review")
  d=json.loads(self.f.read_text(encoding="utf8"))
  for k in ("strict","decisions","created"):d.pop(k)
  dump(self.f,d)
  self.assertEqual(self.flow("show")["ready"],["brief"])
if __name__=="__main__":unittest.main(verbosity=2)
