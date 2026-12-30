"""No professional applications or user files used. Call from an isolated interpreter."""
from pathlib import Path
import tempfile,sys,subprocess,json,zipfile
S=Path(__file__).resolve().parents[1];D=S/"scripts/dispatch.py"
def load(f):return json.loads(f.read_text(encoding='utf-8-sig'))
def save(f,d):f.write_text(json.dumps(d,ensure_ascii=False),encoding='utf8')
def cmd(*args,fail=False):
    c=subprocess.run([sys.executable,'-B','-X','utf8',D,*args],capture_output=True,encoding='utf8',timeout=180)
    if bool(c.returncode)!=fail:raise AssertionError(str(args)+'\n'+c.stdout+c.stderr)
    if fail:
        if 'BLOCKED' not in c.stderr:raise AssertionError(c.stderr)
        return
    return json.loads(c.stdout)
def run(t):
    r1=t/'R1';r2=t/'R2';inp=S/'assets/studio32.json'
    a=cmd('build',inp,r1)
    assert a['status']=='review' and 'limited_aisle' in str(a['issues']) and a['metrics']['areas']=={'A':12,'B':20}
    cmd("pack",r1,t/"blocked.zip",fail=True)
    b=cmd('build',r1/'input.json',r2,'--previous',r1,'--move','P','400')
    assert b['metrics']['areas']=={'A':13.6,'B':18.4}
    assert round(b['metrics']['estimate']-a['metrics']['estimate'],2)==200.0
    assert b['metrics']['paint_m2']==90.02
    assert load(r2/'authoring/geometry.json')['fixtures']==next(v['fixtures'] for v in load(r2/'interiors/layouts.json')['variants'] if v['id']==b['layout'])
    cmd("pack",r2,t/'result.zip')
    with zipfile.ZipFile(t/'result.zip') as z:
        assert z.testzip() is None and {"release/index.html","authoring/plan.dxf","authoring/model.obj","studio/quantities.csv"}<=set(z.namelist())
        assert {"qa.json","input.json","interiors/layouts.json","architecture/checks.json","studio/estimate.json"}<=set(z.namelist())
        import hashlib
        index=json.loads(z.read("receipt.json"))["files"]
        assert set(index)==set(z.namelist())-{"receipt.json"} and all(hashlib.sha256(z.read(n)).hexdigest()==h for n,h in index.items())
        assert not any(n.endswith(('.py','.log','.scr','.rb')) for n in z.namelist())
    cmd('build',inp,t/'stale','--previous',r2,fail=True)
    cmd('build',r1/'input.json',t/'bad','--previous',r1,'--move','S','500',fail=True)
    state=t/'state.json';save(state,dict(decisions=[dict(status="open")]))
    cmd('build',inp,t/'hold','--state',state,fail=True)
    assert not (t/'hold').exists()
    (r2/'studio/quantities.csv').write_text('invalid',encoding='utf8')
    cmd('verify',r2,fail=True);cmd('pack',r2,t/'bad.zip',fail=True)
    assert not (t/'bad.zip').exists()
    c=cmd('build',r2/'input.json',t/'fix','--previous',r2,'--repair')
    assert c['tasks']=={'studio':'generated','interiors':'reused','architecture':'reused','authoring':'reused'}
    assert cmd('verify',t/'fix')['metrics']==b['metrics']
    (r2/'input.json').write_text("{}",encoding="utf8")
    cmd("build",r2/"input.json",t/"wrong","--previous",r2,"--repair",fail=True)
    doc=load(t/'fix/input.json');doc['requirements'][1]['value']=14;save(t/'req.json',doc)
    assert cmd('build',t/'req.json',t/'review')['status']=='review'
    cmd('pack',t/'review',t/'should_not_issue.zip',fail=True)
    for i,case in enumerate(['duplicate','missing','door','island','overlap','unknown','sill','self-cross']):
        doc=load(inp)
        if i==0:doc["walls"][0]["id"]="A"
        elif i==1:doc["walls"].pop()
        elif i==2:doc["openings"][-1]["offset"]=3990
        elif i==3:doc["openings"].pop()
        elif i==4:doc["spaces"][1]["polygon"][0][0]=doc["spaces"][1]["polygon"][3][0]=2900
        elif i==5:doc["spaces"][1]["use"]="medical"
        elif i==6:doc["openings"][0]["sill"]=700
        else:doc["spaces"][0]["polygon"]=[[0,0],[0,4000],[1500,4000],[1500,900],[3000,900],[3000,2500],[0,2500]]
        save(t/'test.json',doc)
        cmd('build',t/'test.json',t/case,fail=True)
        assert not (t/case).exists()
    print("PASS R1 / R2 / revision / scope / QA / isolated repair / 8 invalid inputs")
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:run(Path(tmp))
