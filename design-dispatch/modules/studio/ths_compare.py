"""Compare a reviewed bill plan with saved THS list_items rows. No project mutation."""
import argparse,json,hashlib,re
from decimal import Decimal as D
from pathlib import Path
def need(ok,text):
    if not ok:raise ValueError(text)
def load(path):return json.loads(path.read_text(encoding='utf-8-sig'))
def compare(plan,rows,mapping):
    need(isinstance(rows,list) and rows,"empty THS readback")
    need(plan.get('revision') and plan['revision']==mapping['revision'],"stale plan")
    need(plan['items'] and len(set(x['key'] for x in plan['items']))==len(plan['items']),"duplicate bill key")
    bills=[x for x in rows if x.get('类型')=='清单']
    need(bills and len(set(x['ID'] for x in bills))==len(bills),"duplicate or missing THS ID")
    used=set();diff=[];checks=[]
    for item in plan['items']:
        k=item['key'];m=mapping['matches'].get(k,{})
        match=[b for b in bills if b["ID"]==m.get("ID")]
        if len(match)!=1:diff.append([k,"missing ID"]);continue
        b=match[0];need(b["ID"] not in used,"same row mapped twice")
        used.add(b['ID']);code=b["编号"]
        if code!=m.get("code") or not code or (item.get('candidate') and not code.startswith(item['candidate'])):diff.append([k,"bill code mismatch"])
        if b['单位'].replace("㎡","m2").replace("²","2")!=item['unit']:diff.append([k,"unit mismatch"])
        q=D(str(b['工程量']));expected=D(str(item['quantity']))
        need(q.is_finite() and expected.is_finite(),"invalid number")
        if abs(q-expected)>D('0.005'):diff.append([k,"quantity",float(expected),float(q)])
        checks.append(dict(key=k,ID=b["ID"],code=code,actual=float(q),target=float(expected)))
    unmatched=[x["ID"] for x in bills if x['ID'] not in used]
    if mapping.get("whole_project") and unmatched:diff.append(["unmapped",unmatched])
    return dict(status="mismatch" if diff else "matched",checks=checks,discrepancies=diff,unmapped=unmatched,scope="Only mapped bill code, units and quantities. No rates, quotas or tax verification.")
if __name__=="__main__":
    ap=argparse.ArgumentParser()
    for name in ["plan","readback","mapping","out"]:ap.add_argument(name,type=Path)
    a=ap.parse_args()
    try:
        result=compare(*map(load,[a.plan,a.readback,a.mapping]))
        result["source_sha256"]=hashlib.sha256(a.readback.read_bytes()).hexdigest()
        with a.out.open("x",encoding="utf8") as f:json.dump(result,f,ensure_ascii=False,indent=2)
        print(result["status"],len(result["checks"]),"checked",len(result["discrepancies"]),"differences")
        if result["discrepancies"]:raise SystemExit(1)
    except Exception as e:raise SystemExit("blocked: "+str(e))
