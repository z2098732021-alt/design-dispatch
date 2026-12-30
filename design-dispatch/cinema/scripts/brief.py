"""Build a frame-exact rundown and chapter file. No changes to inputs."""
import argparse,csv,json,re,math
from pathlib import Path
from fractions import Fraction as F

def require(ok,msg):
    if not ok: raise ValueError(msg)
def load(p):
    return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def stamp(t):
    ms=round(t*1000)
    return f'{ms//60000:02}:{ms//1000%60:02}.{ms%1000:03}'
def timeline(d):
    fps=F(str(d['fps']))
    require(0<fps<=1000 and d['title'].strip() and d['shots'],'title / fps / shots')
    require(len(d['size'])==2 and all(type(x)==int and x>0 for x in d['size']),'size')
    ids=set(); f=0; wall=F(0); rows=[]; prev=None
    for i,s in enumerate(d['shots'],1):
        name=s['id']; n=s['frames']; hold=F(str(s.get('hold',0)))
        require(re.fullmatch('[A-Za-z0-9_-]+',name) and name.casefold() not in ids,f'id {name}')
        ids.add(name.casefold())
        require(type(n)==int and n>0 and hold>=0,f'{name} frames/hold')
        for key in ['title','in','out','note','evidence','action']:
            require(isinstance(s.get(key),str) and s[key].strip(),f'{name} needs {key}')
        if prev and s['in']!=prev:
            require(s.get('cut_reason','').strip(),f'{name}: expected {prev}, got {s["in"]}')
        prev=s['out']
        end=wall+n/fps+hold
        rows.append(dict(page=i,id=name,title=s['title'],start=f,stop=f+n,frames=n,
          movie=stamp(f/fps),movie_end=stamp((f+n)/fps),live=stamp(wall),live_end=stamp(end),
          hold=float(hold),entry=s['in'],exit=s['out'],action=s['action'],evidence=s['evidence'],
          note=s['note'],cue=s.get('cue',''),cut=s.get('cut_reason','')))
        f+=n;wall=end
    if 'wall_seconds' in d:
        require(abs(wall-F(str(d['wall_seconds'])))<=F(1,2)/fps,f'live {float(wall):.6f}s != target {d["wall_seconds"]}')
    for bad in d.get('forbidden',[]):
        require(bad and bad not in json.dumps([d['title'],rows,d.get('appendix',[])],ensure_ascii=False),f'stale term {bad}')
    return fps,rows
def esc(x):
    return re.sub(r'([\\;#=])',r'\\\1',' '.join(x.splitlines()))
def chapters(d):
    rate,rows=timeline(d)
    s=';FFMETADATA1\ntitle='+esc(d['title'])+'\n'
    for x in rows:
        s+=f"[CHAPTER]\nTIMEBASE={rate.denominator}/{rate.numerator}\nSTART={x['start']}\nEND={x['stop']}\ntitle={x['page']:02}　{esc(x['title'])}\n"
    return s
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('plan');ap.add_argument('newdir',type=Path);a=ap.parse_args()
    d=load(a.plan);rate,rows=timeline(d)
    a.newdir.mkdir(parents=True,exist_ok=False)
    with (a.newdir/'rundown.csv').open('w',newline='',encoding='utf-8-sig') as out:
        c=csv.DictWriter(out,fieldnames=list(rows[0]));c.writeheader()
        for row in rows:
            c.writerow({k:"'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v for k,v in row.items()})
    (a.newdir/'chapters.txt').write_text(chapters(d),encoding='utf8')
    print(len(rows),'shots',rows[-1]['stop'],'frames','movie',rows[-1]['movie_end'],'live',rows[-1]['live_end'])
