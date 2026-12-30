"""Validate a single flat orthogonal storey. All lengths in mm, floor areas by centre lines."""
import math, re, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))
from simple_polygon import Polygon

def need(ok,msg):
    if not ok: raise ValueError(msg)
def segments(poly):
    return zip(poly,poly[1:]+poly[:1])
def point_inside(poly,x,y):
    return sum(1 for (u,v),(r,t) in segments(poly) if u==r and u>x and min(v,t)<y<max(v,t))%2==1
def positive(value):
    return type(value) in (int,float) and math.isfinite(value) and 0<value<=1e7
def axis(a,b):
    x,y=a;u,v=b
    need((x==u) != (y==v),"仅支持正交非零边")
    return (0,y,min(x,u),max(x,u)) if y==v else (1,x,min(y,v),max(y,v))
def validate(doc):
    need(doc["units"]=="mm" and positive(doc["height"]),"单位必须是 mm，层高必须为正数")
    need(re.fullmatch("R[1-9][0-9]*",doc["revision"]),"修订号格式为 R1、R2 等")
    need(0<len(doc['project'])<=70 and doc["project"].isprintable(),"请提供可读项目名称")
    walls=doc["walls"];rooms=doc["spaces"];ops=doc["openings"]
    need(0<len(rooms)<=128 and 0<len(walls)<=1000,"单层需 1–128 个空间和 1–1000 道墙")
    ids=set();axes={};edges={};areas={};cuts={}
    for item in rooms+walls+ops:
        k=item['id']
        need(re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}',k) and k not in ids,"非法或重名 ID "+k)
        ids.add(k)
    def point(p):
        need(len(p)==2 and all(type(v) in (float,int) and math.isfinite(v) and abs(v)<1e7 for v in p),'二维有限坐标')
    for r in rooms:
        k=r['id'];pts=r['polygon']
        need(len(pts)>=3 and pts[0]!=pts[-1],"多边形不重复首点 "+k)
        need(r['name'].isprintable() and 0<len(r['name'])<=40 and r['name'][0] not in "=+-@","无效空间名")
        for p in pts:point(p)
        shape=Polygon(pts);need(shape.is_valid,"无效边界 "+k)
        areas[k]=shape.area/1e6
        edges[k]=[axis(a,b) for a,b in segments(pts)]
    for w in walls:
        point(w['a']);point(w['b'])
        need(positive(w['thickness']),"墙厚必须为正")
        axes[w['id']]=axis(w['a'],w['b'])
    for i,r in enumerate(rooms):
        for q in rooms[:i]:
            a,b=r["polygon"],q["polygon"]
            # Sweep between consecutive horizontal edges and test overlapping X intervals.
            ys=sorted({p[1] for p in a+b})
            for lo,hi in zip(ys,ys[1:]):
                y=(lo+hi)/2
                def cross(poly):
                    xs=sorted(p[0] for p,t in segments(poly) if min(p[1],t[1])<y<max(p[1],t[1]))
                    return list(zip(xs[::2],xs[1::2]))
                need(not any(max(x,u)<min(z,v) for x,z in cross(a) for u,v in cross(b)),"重叠空间 "+r['id']+" / "+q['id'])
    def intervals(d,c,start,end,items):
        spans=[(max(lo,start),min(hi,end),k) for k,elist in items.items() for orientation,pos,lo,hi in elist if (orientation,pos)==(d,c) and max(lo,start)<min(hi,end)]
        partition=sorted({start,end}|{t for a,b,k in spans for t in (a,b)})
        return [(a,b,sorted(k for l,h,k in spans if l<=a and h>=b)) for a,b in zip(partition,partition[1:])]
    for k,lines in edges.items():
        for e in lines:
            need(all(len(keys)==1 for _,_,keys in intervals(*e,{i:[a] for i,a in axes.items()})),f"{k} 空间边界与墙轴缺失或重叠 {e}")
    for w in walls:
        k=w["id"];d,c,l,h=axes[k];parts=intervals(d,c,l,h,edges)
        need(len({len(ids) for a,b,ids in parts})==1 and 1<=len(parts[0][2])<=2,k+" 在邻接关系变化处拆墙并逐段编号")
        cuts[k]={"parts":parts,"start":w["a"][d],"sign":1 if w["b"][d]>w["a"][d] else -1,"faces":len(parts[0][2]),"length":h-l,"deduct":0,"voids":[]}
    graph={k:set() for k in areas};graph["$"]=set()
    for o in ops:
        k=o['wall'];need(k in cuts,"未定义宿主墙 "+k)
        w=cuts[k];u=o['offset'];v=u+o['width']
        need(positive(o['width']) and positive(o['height']) and 0<=u<v<=w["length"] and o["height"]<=doc["height"],"洞口越界 "+o["id"])
        need(all(l>=v or h<=u for l,h in w['voids']),"洞口重叠 "+o["id"])
        w["voids"].append([u,v]);w["deduct"]+=o['width']*o['height']/1e6
        l,h=sorted((w["start"]+w["sign"]*u,w["start"]+w["sign"]*v))
        adjacent=[ids for x,y,ids in w["parts"] if x<=l and h<=y]
        need(len(adjacent)==1,"洞口与墙交接点冲突 "+o["id"])
        a,b=(adjacent[0]+["$"])[:2];graph[a].add(b);graph[b].add(a)
    seen={"$"}
    while True:
        z=seen.union(*(graph[k] for k in seen))
        if z==seen:break
        seen=z
    need(set(areas)<=seen,"无法从外部到达 "+str(sorted(set(areas)-seen)))
    return areas,cuts
