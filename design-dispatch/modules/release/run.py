"""Produce the offline board and optional OfficeCLI deck, derived from one revision."""
from pathlib import Path
import json,sys,subprocess,html,zipfile,math
from xml.etree import ElementTree as ET
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts'))
from delivery import current,net,digest,cover
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def fnum(v):return f'{v:,.2f}' if v is not None else '待询价'
def make(base,previous,office):
    out=base/'release';out.mkdir(exist_ok=True)
    d=read(base/'input.json');r=d['revision'];est=read(base/'studio/estimate.json');m=est['metrics']
    mat=read(base/'studio/materials.json');style=mat["style"];rooms=mat["rooms"]
    lay=read(base/'interiors/layouts.json');idx=next(i for i,o in enumerate(lay['variants']) if o['id']==lay['selected_variant_id'])
    v=lay['variants'][idx];selected=f'../interiors/variant-{idx+1}.svg'
    pic=out/'axon.png'
    interior=out/'interior.png'
    summary=dict(current=current(base),previous=current(previous) if previous and (previous/'exchange/areas.json').exists() else None,
                 office=bool(office), images={p.stem:digest(p) for p in (pic,interior) if p.exists()})
    record=read(base/'technical/revision.json')
    summary["report"]=digest(base/"technical/revision.json")
    if record["previous"] and not previous:
        s=record["previous"]
        summary["previous"]={k:s[k] for k in ("revision","project_id","walls","rooms","currency","clearance_mm")}
        summary["previous"]["estimate"]=s["total"]
    cover_amount,cover_label=cover(d,m)
    measured=record['current']['survey']
    explanation=(f"室内外框 {measured['available_m2']:g} − 隔墙 {measured['partition_m2']:g} − 柱 {measured['columns_m2']:g} = 净地面 {measured['net_m2']:g} ㎡。门槛带计入隔墙投影。" if measured else "墙内面积已扣墙体，净面积再扣柱占地。“≤” 表示柱资料尚未齐全，只能确定上限。")
    (out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    measures=summary["current"]["rooms"]
    prior=summary["previous"]
    ledger=read(base/'studio/takeoff.json')
    def delta(k):
        before=prior and prior['rooms'].get(k)
        now=measures[k]['net_m2']
        if before and now is not None and before['net_m2'] is not None:
            return f"{now-before['net_m2']:+.4f}"
        return '—'
    def area_row(room):
        k=room['id'];a=measures[k]
        return [room["name"],f"{a['axis_m2']:.2f}",f"{a['inside_m2']:.4f}",f"{a['column_m2']:.4f}",net(a),delta(k)]
    columns=['空间','轴线分区','墙内','扣柱','净面积','较 '+prior['revision'] if prior else '变动']
    view_caption='吊灯、木饰板与陈设用于讨论空间氛围，未计入估算。照明效果尚未实测。'
    view_html=('<h2>室内视角</h2><img src="interior.png" alt="访谈桌与隔墙"><p>'+view_caption+'</p>') if interior.exists() else ''
    plan_title="入口到座位" if v.get("paths") else v['id']
    by_net=d.get("quantity_policy",{}).get("floor")=="net"
    if prior:
        old=dict(areas={k:q["axis_m2"] for k,q in prior["rooms"].items()},estimate=prior["estimate"],currency=prior["currency"])
        change='  ·  '.join(f"{room['name']} {room['area']-old['areas'][room['id']]:+.2f} ㎡" for room in rooms if room['id'] in old['areas'] and room["area"]!=old["areas"][room['id']])
        if by_net:
            change='  ·  '.join(f"{room['name']} {float(delta(room['id'])):+.2f} ㎡" for room in rooms if delta(room['id'])!='—')
        if old["estimate"] is not None and m["estimate"] is not None and m['currency']==old['currency']:
            change+=(('  ·  ' if change else '')+f"估算 {m['estimate']-old['estimate']:+,.2f} {m['currency']}")
    else:change=''
    aisles=[q['central_aisle_mm'] for q in v['space_reviews'] if q.get('central_aisle_mm') is not None]
    aisle=f"中心通道 {min(aisles):g} mm" if aisles else '详见各区通行复核'
    if v.get("paths"):aisle=f"通行校核 {d['layout_solution']['clearance_mm']:g} mm"
    if change: change=('净地面　' if by_net else '轴线口径　')+change
    metric=f"{cover_label} {cover_amount}    /    {v['metrics']['placed_seats']} 席    /    {aisle}"
    title=d['project'];revision=f"{title}   /   {r}"
    total=f"{m['currency']}  {fnum(m['estimate'])}"
    rows=est['lines'];esc=html.escape
    architecture=read(base/'architecture/report.json')
    has_evidence=architecture['metrics']['evidence_count']>0
    evidence="依据与定位见建筑检查表" if has_evidence else "仅据输入推演，未核验外部任务书或案例"
    review=read(base/'exchange/areas.json')['status']!='ok' or any(read(base/k/'report.json')['status']!='ok' for k in ('architecture','studio','interiors','authoring'))
    gate="待复核" if review else "概念方案"
    route_label="入口至座位可达比例" if v.get("paths") else "从门区可达的空闲网格比例"
    path_text='　'.join(q['name']+" "+(f"{q['path']['reachable_fraction']:.1%}" if q['path'].get('checked') else '未检') for q in v['space_reviews'])
    image="axon.png" if pic.exists() else selected
    visit_distances=[record["current"]["routes_m"][f["id"]] for f in v["fixtures"] if f["kind"]=="meeting_chair" and f["id"] in record["current"]["routes_m"]]
    path_detail=f"最远访谈席 {max(visit_distances):.2f} m" if visit_distances else ""
    def tr(cells):return '<tr>'+''.join('<td>'+esc(str(c))+'</td>' for c in cells)+'</tr>'
    legend=''.join('<div><span style="background:'+room['color']+'"></span>'+esc(room['name'])+'　'+fnum(room['area'])+' ㎡　'+esc(room['material'])+'<small>'+esc(room['joint'])+'</small></div>' for room in rooms)
    body=f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>{esc(revision)}</title><meta name="viewport" content="width=device-width,initial-scale=1"><style>
body{{margin:auto;max-width:1120px;background:#f7f6f1;color:#153d37;font:16px/1.75 system-ui,'Microsoft YaHei';padding:4vw}}header{{font-size:13px;letter-spacing:2px;border-bottom:1px solid #879e94;padding-bottom:14px}}h1{{font:600 clamp(42px,7vw,84px)/1.1 Georgia,serif;margin:36px 0 15px}}h2{{margin:42px 0 12px}}img{{display:block;width:100%;max-height:76vh;object-fit:contain;margin:24px auto}}p{{max-width:780px}}.rooms{{display:grid;gap:1.5rem;grid-template-columns:repeat(auto-fit,minmax(min(280px,100%),1fr))}}span{{display:block;height:30px;margin:10px 0}}small{{display:block;color:#536e66}}table{{width:100%;border-collapse:collapse}}td{{text-align:right;padding:10px 3px;border-bottom:1px solid #b4c5bd}}td:first-child{{text-align:left}}a{{color:#185950}}section{{overflow:auto}}@media print{{h2{{break-after:avoid}}img,tr{{break-inside:avoid}}}}
</style><header>DESIGN STUDY　 /　{esc(r)}　 /　{gate}</header><h1>{esc(title)}</h1><b>{esc(metric)}</b><p>{esc(change)}</p><p>{evidence}。<a href="../architecture/checks.json">核对依据</a></p>
<img src="{image}" alt="方案示意"><h2>01　{esc(plan_title)}</h2>
<p>{route_label}　{esc(path_text)}。{esc(path_detail)}　仅为粗筛，未核验无障碍通行。<br>按墙体轴线计算分区面积。门洞及家具使用范围见平面，通道以当前座椅位置测算。<a href="../interiors/review.html">比较布置方案</a>　<a href="../architecture/design.html">查看空间推敲</a></p>
{('<img src="'+selected+'" alt="平面">') if pic.exists() else ''}
<h2>面积复核　㎡</h2><section><table>{tr(columns)}{''.join(tr(area_row(room)) for room in rooms)}</table></section>
<p>{esc(explanation)} <a href="../exchange/areas.json">查看测量依据</a>　<a href="../technical/revision.html">面积、逐席通路和费用变化</a></p>
{view_html}
<h2>02　{esc(style["name"])} </h2><p>{esc(style['focus'])} {esc(style['light'])}</p><small>分区面积按轴线展示，计价口径详见估算。</small><div class="rooms">{legend}</div>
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
    meeting_ids={a['id'] for a in d['spaces'] if a['use'] in ('meeting','conference','会谈','会议')}
    routes=v.get("paths",{})
    visitor=next((routes[f['id']] for f in v['fixtures'] if f['space_id'] in meeting_ids and f['id'] in routes),[])
    def mapplan(x,y,w,h,illustrate=False):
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
        for col in d.get('columns',[]):
            xs,ys=zip(*col["polygon"])
            rect(Xp(min(xs)),Yp(max(ys)),(max(xs)-min(xs))*scale,(max(ys)-min(ys))*scale,"A14D2B")
        for wall in d['walls']:
            (x1,y1),(x2,y2)=wall['a'],wall['b'];t=wall['thickness']*scale*.65
            begin=0
            for o in sorted([i for i in d['openings'] if i['wall']==wall['id']],key=lambda i:i['offset'])+[dict(offset=abs(x2-x1)+abs(y2-y1),width=0)]:
                end=o['offset']
                if end>begin:
                    if x1==x2:rect(Xp(x1)-t/2,Yp(y1+(end if y2>y1 else -begin)),t,(end-begin)*scale,ink)
                    else:rect(Xp(x1+(begin if x2>x1 else -end)),Yp(y1)-t/2,(end-begin)*scale,t,ink)
                begin=end+o['width']
        if illustrate and visitor:
            for start,finish in zip(visitor,visitor[1:]):
                steps=max(1,round(math.dist(start,finish)*scale/6))
                for i in range(steps):
                    u,t=[a+(b-a)*i/steps for a,b in zip(start,finish)]
                    add('shape',**box(Xp(u)-1.7,Yp(t)-1.7,3.4,3.4),geometry='ellipse',fill='8A3918',line='none')
            for p in (visitor[0],visitor[-1]):
                add('shape',**box(Xp(p[0])-3.5,Yp(p[1])-3.5,7,7),geometry='ellipse',fill='8A3918',line='none')
    slide('空间概览')
    if pic.exists():add("picture",**box(310,86,610,385.26),src=str(pic.resolve()))
    else:mapplan(338,98,553,340)
    text(title,40,107,254,110,min(33,max(14,425/max(1,len(title)))) if len(title)>11 else min(34,265/max(1,len(title))),ink,True)
    text(cover_amount,40,250,254,69,42 if len(cover_amount)<9 else 34,ink,True)
    text(f"{v['metrics']['placed_seats']} 席  ·  {m['doors']} 处门洞",40,333,245,34,17)
    text(cover_label+"  /  "+gate+"  /  "+evidence,40,470,800,29,13,faint)
    slide('家具与通行')
    text(plan_title,40,74,850,60,30,ink,True);mapplan(46,155,590,307,True)
    text(aisle,671,164,250,70,20,ink,True)
    if path_detail:text(path_detail,671,225,250,46,16,ink,True)
    text(((route_label+' ')+format(min(q["path"].get("reachable_fraction",0) for q in v["space_reviews"]),".0%")+'。' if all(q["path"].get("checked") for q in v["space_reviews"]) else '网格通行待查。')+'座椅按使用位置示意，门扇开启方向须现场确认。' ,671,252,233,155,16,faint)
    text("深绿为座椅，浅色为桌面。墙线断口表示门洞。"+("  砖红为固定柱。" if d.get('columns') else '')+("  点线为一条访客通路。" if visitor else ""),40,472,870,33,13,faint)
    for first in range(0,len(rooms),4):
        slide("面积复核")
        text("从分区到净面积",40,71,610,57,31,ink,True)
        text("单位   /   ㎡",724,85,195,30,14,faint,False,'right')
        for i,row in enumerate([columns]+[area_row(q) for q in rooms[first:first+4]]):
            y=150+i*53
            for j,(a,w) in enumerate([(40,180),(228,115),(351,126),(480,108),(592,163),(764,155)]):
                text(row[j],a,y,w,44,16 if i else 13,ink if i else faint,j==4,'right' if j else 'left')
            rect(40,y+46,880,.7,'B6C5C1')
        text(explanation,40,434,873,58,15,faint)
    if interior.exists():
        slide("室内视角")
        add("picture",**box(40,69,688,430),src=str(interior.resolve()))
        text("访谈空间",750,96,170,48,24,ink,True)
        text("视点高度 1.48 m",750,148,170,36,14,faint)
        text(view_caption,750,209,167,200,16,ink)
    for k,wall in ledger['walls'].items():
        if wall["faces"]!=2:continue
        slide("隔墙展开")
        text(k+"   /   隔墙立面",40,66,600,51,27,ink,True)
        length,h=wall['length_mm'],wall['height_mm']
        scale=min(510/length,236/h)
        x=40+(510-length*scale)/2
        y=286-h*scale/2
        rect(x,y,length*scale,h*scale,"A6BBB1")
        rect(x,y,length*scale,2,ink)
        for door in wall['openings']:
            left=x+door['offset_mm']*scale
            top=y+(h-door['height_mm'])*scale
            rect(left,top,door['width_mm']*scale,door['height_mm']*scale,paper)
        rect(x,y+h*scale,length*scale,1,ink)
        text(f"轴长 {length:g}   ×   高 {h:g}   /   厚 {wall['thickness_mm']:g} mm",40,118,510,33,14,faint,False,"center")
        openings="　".join(f"{i['width_mm']:g} × {i['height_mm']:g}" for i in wall["openings"])
        text(("门洞 "+openings+" mm") if openings else "无门洞",40,410,510,39,15,ink,False,"center")
        text(f"净长 {wall['finish_length_mm']:g} mm，双面扣洞" if wall.get("finish_length_mm",length)!=length else "两面涂饰扣除洞口",594,135,322,32,16,faint)
        text(f"{wall['net_finish_m2']:.2f} ㎡",594,172,328,58,34,ink,True)
        text(wall['formula'],594,227,328,59,15,ink)
        spec=d.get('assemblies',{}).get(k)
        text("分层做法" if spec else "分层资料待补",594,304,326,35,16,faint,True)
        layers='  /  '.join(f"{a['name']} {a['thickness_mm']:g}" for a in spec['layers'])+" mm" if spec else "仅表达墙厚，选型后复核基层与收口。"
        text(layers,594,347,326,86,15,ink)
        before=prior and prior['walls'].get(k)
        axis=0 if wall['a'][0]==wall['b'][0] else 1
        now=wall["a"][axis]
        marker=('X' if axis==0 else 'Y')+f" = {now:g} mm"
        if before:marker+=f"　/　较 {prior['revision']} 变化 {now-before[0][axis]:+g} mm"
        text(marker+"　　构造示意，节点及性能待专项复核。",40,465,880,40,14,faint)
    for first in range(0,len(rooms),4):
        slide("材料选择");text(style["name"],40,74,620,53,32,ink,True)
        text("分区按轴线统计" if not by_net else "轴线分区展示，地面按净量计价",630,80,290,40,13,faint,False,"right")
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
        basis_text=change or est['basis']
        text(basis_text,40,403,880,52,13 if len(basis_text)>50 else 16,ink,True)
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
