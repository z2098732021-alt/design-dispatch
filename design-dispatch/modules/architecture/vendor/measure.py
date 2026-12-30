import math,json,sys
from pathlib import Path
def length(points):
    a,b=points
    if any(len(p)!=2 or any(type(x) not in (int,float) or not math.isfinite(x) for x in p) for p in (a,b)):raise ValueError('坐标')
    return math.dist(a,b)
def measure(r):
    if r['projection'] not in ('orthographic','rectified'):raise ValueError('需校正透视')
    ref=length(r['scale']);m=r['scale_m'];err=2*r['error_px']
    if not (0<=err<ref and m>0 and math.isfinite(m)):raise ValueError('标尺或误差无效')
    out={}
    for k,pts in r['segments'].items():
        n=length(pts)
        if n<=err:raise ValueError('目标短于误差范围')
        out[k]={'m':m*n/ref,'min_m':m*(n-err)/(ref+err),'max_m':m*(n+err)/(ref-err)}
    return {'view':r['view'],'dimensions':out,'kind':'inference'}
if __name__=='__main__':
    v=measure(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8-sig')))
    with Path(sys.argv[2]).open('x',encoding='utf8') as f:json.dump(v,f,ensure_ascii=False,indent=2,allow_nan=False)
