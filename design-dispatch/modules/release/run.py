"""Produce the offline board and optional OfficeCLI deck, derived from one revision."""
from pathlib import Path
import json,sys,subprocess,html,zipfile,os
from xml.etree import ElementTree as ET
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def fnum(v):return f'{v:,.2f}' if v is not None else '待询价'
def make(base,previous,office):
    out=base/'release';out.mkdir(exist_ok=True)
    d=read(base/'input.json');r=d['revision'];est=read(base/'studio/estimate.json');m=est['metrics']
    mat=read(base/'studio/materials.json');style=mat["style"];rooms=mat["rooms"]
    lay=read(base/'interiors/layouts.json');idx=next(i for i,o in enumerate(lay['variants']) if o['id']==lay['selected_variant_id'])
    v=lay['variants'][idx];selected=f'../interiors/variant-{idx+1}.svg'
    pic=out/'axon.png'
    if previous:
        old=read(previous/'studio/estimate.json')['metrics']
        change='  ·  '.join(f"{room['name']} {room['area']-old['areas'][room['id']]:+.2f} ㎡" for room in rooms if room['id'] in old['areas'] and room["area"]!=old["areas"][room['id']])
        if old["estimate"] is not None and m["estimate"] is not None and m['currency']==old['currency']:
            change+=(('  ·  ' if change else '')+f"估算 {m['estimate']-old['estimate']:+,.2f} {m['currency']}")
    else:change=''
    aisles=[q['central_aisle_mm'] for q in v['space_reviews'] if q.get('central_aisle_mm') is not None]
    aisle=f"中心通道 {min(aisles):g} mm" if aisles else '详见各区通行复核'
    metric=f"{m['total_m2']:g} ㎡    /    {v['metrics']['placed_seats']} 席    /    {aisle}"
    title=d['project'];revision=f"{title}   /   {r}"
    total=f"{m['currency']}  {fnum(m['estimate'])}"
    rows=est['lines'];esc=html.escape
    architecture=read(base/'architecture/report.json')
    has_evidence=architecture['metrics']['evidence_count']>0
    evidence="依据与定位见建筑检查表" if has_evidence else "仅据输入推演，未核验外部任务书或案例"
    review=any(read(base/k/'report.json')['status']!='ok' for k in ('architecture','studio','interiors','authoring'))
    gate="待复核" if review else "概念方案"
    route_label="入口至座位可达比例" if v.get("paths") else "从门区可达的空闲网格比例"
    path_text='　'.join(q['name']+" "+(f"{q['path']['reachable_fraction']:.1%}" if q['path'].get('checked') else '未检') for q in v['space_reviews'])
    image="axon.png" if pic.exists() else selected
    def tr(cells):return '<tr>'+''.join('<td>'+esc(str(c))+'</td>' for c in cells)+'</tr>'
    legend=''.join('<div><span style="background:'+room['color']+'"></span>'+esc(room['name'])+'　'+fnum(room['area'])+' ㎡　'+esc(room['material'])+'<small>'+esc(room['joint'])+'</small></div>' for room in rooms)
    body=f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>{esc(revision)}</title><meta name="viewport" content="width=device-width,initial-scale=1"><style>
body{{margin:auto;max-width:1120px;background:#f7f6f1;color:#153d37;font:16px/1.75 system-ui,'Microsoft YaHei';padding:4vw}}header{{font-size:13px;letter-spacing:2px;border-bottom:1px solid #879e94;padding-bottom:14px}}h1{{font:600 clamp(42px,7vw,84px)/1.1 Georgia,serif;margin:36px 0 15px}}h2{{margin:42px 0 12px}}img{{display:block;width:100%;max-height:76vh;object-fit:contain;margin:24px auto}}p{{max-width:780px}}.rooms{{display:grid;gap:1.5rem;grid-template-columns:repeat(auto-fit,minmax(min(280px,100%),1fr))}}span{{display:block;height:30px;margin:10px 0}}small{{display:block;color:#536e66}}table{{width:100%;border-collapse:collapse}}td{{text-align:right;padding:10px 3px;border-bottom:1px solid #b4c5bd}}td:first-child{{text-align:left}}a{{color:#185950}}section{{overflow:auto}}@media print{{h2{{break-after:avoid}}img,tr{{break-inside:avoid}}}}
</style><header>DESIGN STUDY　 /　{esc(r)}　 /　{gate}</header><h1>{esc(title)}</h1><b>{esc(metric)}</b><p>{esc(change)}</p><p>{evidence}。<a href="../architecture/checks.json">核对依据</a></p>
<img src="{image}" alt="方案示意"><h2>01　{esc(v['id'])}</h2>
<p>{route_label}　{esc(path_text)}。仅为粗筛，未核验无障碍通行。<br>按墙体轴线计算分区面积。门洞及家具使用范围见平面，通道以当前座椅位置测算。<a href="../interiors/review.html">比较布置方案</a>　<a href="../architecture/design.html">查看空间推敲</a></p>
{('<img src="'+selected+'" alt="平面">') if pic.exists() else ''}
<h2>02　{esc(style["name"])}</h2><p>{esc(style['focus'])} {esc(style['light'])}</p><div class="rooms">{legend}</div>
<p><a href="../technical/walls.html">逐墙展开、洞口尺寸与分层</a>　<a href="../studio/takeoff.json">逐构件计量与取价记录</a></p>
<h2>03　饰面估算　{esc(total)}</h2><section><table>{tr(['项目','数量 ㎡','单价','小计'])}{''.join(tr([x['label'],fnum(x['m2']),fnum(x['rate']),fnum(x['cost'])]) for x in rows)}</table></section>
<p>{esc(est['basis'])}。{esc(est['exclusions'])}</p></html>"""
    (out/'index.html').write_text(body,encoding="utf8")
    if not office:return
    ops=[];n=0;ink='163D37';paper='F7F6F1';faint='56726B'
    def add(kind,**props):ops.append(dict(op='add',path='/' if kind=='slide' else f'/slide[{n}]',type=kind,props=props))
    def box(x,y,w,h):return dict(x=f'{x:.3f}pt',y=f'{y:.3f}pt',width=f'{w:.3f}pt',height=f'{h:.3f}pt')
    def text(t,x,y,w,h,sz=17,c=ink,b=False,align='left'):
        add('shape',**box(x,y,w,h),text=t,font='Microsoft YaHei',size=str(sz),color=c,bold=str(b).lower(),align=align,valign='middle',margin='0',fill='none',line='none')
    def rect(x,y,w,h,c):add('shape',**box(x,y,w,h),geometry='rect',fill=c,line='none')
    def slide(name):
        nonlocal n
        n+=1;add("slide",name=name,background=paper)
        text('STUDIO     /     '+r,40,19,420,20,11,faint,True)
        text(f'{n:02}    /    '+name,526,19,394,20,11,faint,False,'right')
        rect(40,50,880,.9,'AEC0B7')
    def mapplan(x,y,w,h):
        pts=[pt for a in d['spaces'] for pt in a['polygon']];X,Y=zip(*pts);dx=max(X)-min(X);dy=max(Y)-min(Y)
        scale=min(w/dx,h/dy)
        def Xp(t):return x+(w-scale*dx)/2+(t-min(X))*scale
        def Yp(t):return y+(h-scale*dy)/2+(max(Y)-t)*scale
        for a,color in zip(d['spaces'],rooms):
            p=a["polygon"];ys=sorted(set(q[1] for q in p))
            for l,u in zip(ys,ys[1:]):
                xx=sorted(q[0] for q,t in zip(p,p[1:]+p[:1]) if min(q[1],t[1])<(l+u)/2<max(q[1],t[1]))
                for left,right in zip(xx[::2],xx[1::2]):rect(Xp(left),Yp(u),(right-left)*scale,(u-l)*scale,color["color"][1:])
        for f in v["fixtures"]:
            a,b,c,e=[f[u] for u in ("x_mm","y_mm","width_mm","depth_mm")]
            rect(Xp(a),Yp(b+e),c*scale,e*scale,"426B5D" if "chair" in f["kind"] else "FFF9ED")
        for wall in d['walls']:
            (x1,y1),(x2,y2)=wall['a'],wall['b'];t=wall['thickness']*scale*.65
            begin=0
            for o in sorted([i for i in d['openings'] if i['wall']==wall['id']],key=lambda i:i['offset'])+[dict(offset=abs(x2-x1)+abs(y2-y1),width=0)]:
                end=o['offset']
                if end>begin:
                    if x1==x2:rect(Xp(x1)-t/2,Yp(y1+(end if y2>y1 else -begin)),t,(end-begin)*scale,ink)
                    else:rect(Xp(x1+(begin if x2>x1 else -end)),Yp(y1)-t/2,(end-begin)*scale,t,ink)
                begin=end+o['width']
    slide('空间概览')
    if pic.exists():add("picture",**box(310,86,610,385.26),src=str(pic.resolve()))
    else:mapplan(338,98,553,340)
    text(title,40,107,254,110,min(38,max(16,376/max(1,len(title)))),ink,True)
    text(f"{m['total_m2']:g} ㎡",40,250,238,69,44,ink,True)
    text(f"{v['metrics']['placed_seats']} 席  ·  {m['doors']} 处门洞",40,333,245,34,17)
    text("轴线分区面积  /  "+gate+"  /  "+evidence,40,470,800,29,13,faint)
    slide('家具与通行')
    text(v['id'],40,74,850,60,30,ink,True);mapplan(46,155,590,307)
    text(aisle,671,171,250,70,20,ink,True)
    text(((route_label+' ')+format(min(q["path"].get("reachable_fraction",0) for q in v["space_reviews"]),".0%")+'。' if all(q["path"].get("checked") for q in v["space_reviews"]) else '网格通行待查。')+'座椅按使用位置示意，门扇开启方向须现场确认。' ,671,252,233,155,16,faint)
    text("深绿为座椅，浅色为桌面。墙线断口表示门洞。",40,472,870,33,13,faint)
    for first in range(0,len(rooms),4):
        slide("材料选择");text(style["name"],40,74,820,53,32,ink,True)
        text(style["focus"],40,131,880,40,17,faint)
        for i,room in enumerate(rooms[first:first+4]):
            y=195+i*70;rect(40,y,67,48,room['color'][1:])
            text(room["name"]+"   "+fnum(room['area'])+" ㎡",125,y,275,48,16,ink,True)
            text(room['material'],412,y,150,48,16)
            text(room['joint'],570,y,348,48,14,faint)
        text(style["detail"],40,478,878,34,14,faint)
    for first in range(0,len(rows),5):
        slide("饰面估算");text(total,40,65,874,60,32,ink,True)
        for i,line in enumerate([["分项","工程量 ㎡","单价","小计"]]+[[z["label"],fnum(z["m2"]),fnum(z["rate"]),fnum(z["cost"])] for z in rows[first:first+5]]):
            y=136+i*43
            for j,(a,w) in enumerate([(40,370),(420,155),(588,146),(746,174)]):text(line[j],a,y,w,38,16 if i else 13,ink if i else faint,j==3,'right' if j else 'left')
            rect(40,y+39,880,.7,'B6C5C1')
        text(change or est['basis'],40,405,880,40,16,ink,True)
        text(est['exclusions'],40,455,870,52,13,faint)
    with __import__('tempfile').TemporaryDirectory(dir=out) as tmp:
        spec=Path(tmp)/'slides.json';spec.write_text(json.dumps(ops,ensure_ascii=False),encoding='utf8')
        dst=out/'presentation.pptx'
        def cli(cmd,*args):
            z=subprocess.run([str(office),cmd,str(dst),*map(str,args)],capture_output=True,timeout=240)
            msg=(z.stdout+z.stderr).decode("utf8","replace")
            if z.returncode or 'UNSUPPORTED props' in msg:raise ValueError(msg[-1500:])
            return msg
        cli("create")
        try:
            cli("batch","--input",spec);cli("save")
            if "Validation passed" not in cli('validate'):raise ValueError("OfficeCLI validation")
        finally:cli("close")
        with zipfile.ZipFile(dst) as z:
            actual=[e.text or '' for i in range(1,n+1) for e in ET.fromstring(z.read(f'ppt/slides/slide{i}.xml')).iter() if e.tag.endswith('}t')]
            if total not in actual or not all(any(x['name'] in t and fnum(x['area']) in t for t in actual) for x in rooms):raise ValueError('PPT readback mismatch')
if __name__=="__main__":make(Path(sys.argv[1]),None,sys.argv[2] if len(sys.argv)>2 else None)
