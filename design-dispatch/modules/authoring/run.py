"""Portable, dependency-free architectural geometry authoring (millimetres)."""
import argparse
import json
import math
from pathlib import Path
import subprocess
import sys


def num(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label} must be a finite number")
    return float(value)


def pt(value, label):
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError(f"{label} must be [x,y]")
    return [num(value[0], label + '.x'), num(value[1], label + '.y')]


def area(poly):
    return sum(a[0]*b[1] - b[0]*a[1] for a,b in zip(poly, poly[1:]+poly[:1])) / 2


def polygon_valid(poly, label):
    if len(poly) < 4:
        raise ValueError(f"{label}: polygon needs at least four corners")
    if len(set(map(tuple, poly))) != len(poly):
        raise ValueError(f"{label}: repeated vertex")
    for a,b in zip(poly, poly[1:]+poly[:1]):
        if (abs(a[0]-b[0]) < 1e-7) == (abs(a[1]-b[1]) < 1e-7):
            raise ValueError(f"{label}: edges must be nonzero and orthogonal")
    if abs(area(poly)) < 1e-7:
        raise ValueError(f"{label}: zero area")
    # Only nonadjacent orthogonal edges may intersect; a simple polygon is required.
    edges = list(zip(poly, poly[1:]+poly[:1]))
    for i,(a,b) in enumerate(edges):
        for j,(c,d) in enumerate(edges):
            if j <= i or j == i+1 or (i == 0 and j == len(edges)-1):
                continue
            if a[0] == b[0] and c[1] == d[1]:
                if min(c[0],d[0]) <= a[0] <= max(c[0],d[0]) and min(a[1],b[1]) <= c[1] <= max(a[1],b[1]):
                    raise ValueError(f"{label}: self-intersection")
            elif a[1] == b[1] and c[0] == d[0]:
                if min(a[0],b[0]) <= c[0] <= max(a[0],b[0]) and min(c[1],d[1]) <= a[1] <= max(c[1],d[1]):
                    raise ValueError(f"{label}: self-intersection")
    return poly


def rect(a, b, half):
    dx,dy=b[0]-a[0],b[1]-a[1]
    length=math.hypot(dx,dy)
    nx,ny=-dy/length*half,dx/length*half
    return [[a[0]-nx,a[1]-ny],[b[0]-nx,b[1]-ny],[b[0]+nx,b[1]+ny],[a[0]+nx,a[1]+ny]]


def point_inside(p, poly):
    inside=False
    for a,b in zip(poly,poly[1:]+poly[:1]):
        if (a[1]>p[1]) != (b[1]>p[1]):
            x=a[0]+(p[1]-a[1])*(b[0]-a[0])/(b[1]-a[1])
            if x>p[0]: inside=not inside
    return inside


def spaces_overlap(a,b):
    xs=sorted(set(p[0] for p in a+b));ys=sorted(set(p[1] for p in a+b))
    return any(point_inside(((x0+x1)/2,(y0+y1)/2),a) and point_inside(((x0+x1)/2,(y0+y1)/2),b)
               for x0,x1 in zip(xs,xs[1:]) for y0,y1 in zip(ys,ys[1:]))


def offset_pt(a, ux, uy, dist):
    return [a[0]+ux*dist,a[1]+uy*dist]


def make_geometry(data):
    if data.get('units') != 'mm':
        raise ValueError('units must be mm')
    height=num(data.get('height'), 'height')
    if height <= 0: raise ValueError('height must be positive')
    spaces=[]; wallmap={}; openings=[]; boxes=[]
    ids=set()
    for s in data.get('spaces',[]):
        sid=str(s['id'])
        if sid in ids: raise ValueError(f'duplicate id: {sid}')
        ids.add(sid)
        poly=polygon_valid([pt(p,f'space {sid} vertex') for p in s['polygon']], f'space {sid}')
        spaces.append({'id':sid,'name':str(s.get('name',sid)),'polygon':poly,'triangles':triangulate(poly),'area_mm2':abs(area(poly)),
                       'floor':str(s.get('floor','default')),'use':str(s.get('use',''))})
    if not spaces: raise ValueError('at least one space required')
    for i,first in enumerate(spaces):
        for second in spaces[i+1:]:
            if spaces_overlap(first['polygon'],second['polygon']):
                raise ValueError(f"spaces {first['id']} and {second['id']} overlap")
    for w in data.get('walls',[]):
        wid=str(w['id'])
        if wid in ids: raise ValueError(f'duplicate id: {wid}')
        ids.add(wid)
        a,b=pt(w['a'],f'wall {wid}.a'),pt(w['b'],f'wall {wid}.b')
        length=math.dist(a,b); thick=num(w['thickness'],f'wall {wid}.thickness')
        if length <= 0 or thick <= 0: raise ValueError(f'wall {wid}: length and thickness must be positive')
        if abs(a[0]-b[0]) > 1e-7 and abs(a[1]-b[1]) > 1e-7:
            raise ValueError(f'wall {wid}: must be orthogonal')
        wallmap[wid]={'id':wid,'a':a,'b':b,'length':length,'thickness':thick,'height':height,'openings':[]}
    if not wallmap: raise ValueError('at least one wall required')
    for o in data.get('openings',[]):
        oid=str(o['id'])
        if oid in ids: raise ValueError(f'duplicate id: {oid}')
        ids.add(oid)
        wid=str(o['wall'])
        if wid not in wallmap: raise ValueError(f'opening {oid}: unknown wall {wid}')
        w=wallmap[wid]; off=num(o['offset'],f'opening {oid}.offset'); width=num(o['width'],f'opening {oid}.width')
        oh=num(o['height'],f'opening {oid}.height'); sill=num(o.get('sill',0),f'opening {oid}.sill')
        if width <= 0 or oh <= 0 or sill < 0 or off < -1e-7 or off+width > w['length']+1e-7 or sill+oh > height+1e-7:
            raise ValueError(f'opening {oid}: outside wall or invalid size')
        obj={'id':oid,'wall':wid,'offset':off,'width':width,'height':oh,'sill':sill,'type':str(o.get('type','door' if sill==0 else 'window'))}
        w['openings'].append(obj); openings.append(obj)
    for w in wallmap.values():
        w['openings'].sort(key=lambda o:o['offset'])
        for left,right in zip(w['openings'],w['openings'][1:]):
            if left['offset']+left['width'] > right['offset']+1e-7:
                raise ValueError(f"wall {w['id']}: overlapping openings")
        a,b=w['a'],w['b']; ux=(b[0]-a[0])/w['length']; uy=(b[1]-a[1])/w['length']; cursor=0.0
        for o in w['openings']:
            start=o['offset']; end=start+o['width']
            if start > cursor+1e-7:
                boxes.append({'id':f"{w['id']}_wall_{len(boxes)}",'kind':'wall','wall':w['id'],'polygon':rect(offset_pt(a,ux,uy,cursor),offset_pt(a,ux,uy,start),w['thickness']/2),'z0':0,'z1':height})
            opoly=rect(offset_pt(a,ux,uy,start),offset_pt(a,ux,uy,end),w['thickness']/2)
            if o['sill'] > 0:
                boxes.append({'id':f"{o['id']}_sill",'kind':'sill','wall':w['id'],'polygon':opoly,'z0':0,'z1':o['sill']})
            if o['sill']+o['height'] < height:
                boxes.append({'id':f"{o['id']}_lintel",'kind':'lintel','wall':w['id'],'polygon':opoly,'z0':o['sill']+o['height'],'z1':height})
            o['a']=offset_pt(a,ux,uy,start);o['b']=offset_pt(a,ux,uy,end)
            cursor=end
        if cursor < w['length']-1e-7:
            boxes.append({'id':f"{w['id']}_wall_{len(boxes)}",'kind':'wall','wall':w['id'],'polygon':rect(offset_pt(a,ux,uy,cursor),b,w['thickness']/2),'z0':0,'z1':height})
    for c in data.get("columns",[]):
        polygon=[pt(p,"column "+c["id"]) for p in c["polygon"]]
        polygon_valid(polygon,c["id"])
        if area(polygon)<0:polygon.reverse()
        boxes.append(dict(id="column_"+c["id"],kind="column",column=c["id"],wall=None,polygon=polygon,z0=0,z1=height))
    allp=[p for s in spaces for p in s['polygon']]
    bbox=[min(p[0] for p in allp),min(p[1] for p in allp),max(p[0] for p in allp),max(p[1] for p in allp)]
    return {'project':str(data.get('project','Untitled')),'revision':str(data.get('revision','')),'units':'mm',
            'height':height,'bbox':bbox,'spaces':spaces,'walls':list(wallmap.values()),'openings':openings,'boxes':boxes}


def dxf_pair(code,value): return f'{code}\n{value}\n'


def write_dxf(g,path):
    out=[]
    def add(*pairs):
        for c,v in pairs: out.append(dxf_pair(c,v))
    def line(layer,a,b):
        add((0,'LINE'),(8,layer),(10,fmt(a[0])),(20,fmt(a[1])),(30,0),(11,fmt(b[0])),(21,fmt(b[1])),(31,0))
    def poly(layer,points):
        add((0,'POLYLINE'),(8,layer),(66,1),(70,1),(10,0),(20,0),(30,0))
        for p in points: add((0,'VERTEX'),(8,layer),(10,fmt(p[0])),(20,fmt(p[1])),(30,0))
        add((0,'SEQEND'),(8,layer))
    def text(layer,string,p,h=150):
        add((0,'TEXT'),(8,layer),(10,fmt(p[0])),(20,fmt(p[1])),(30,0),(40,fmt(h)),(1,string))
    add((0,'SECTION'),(2,'HEADER'),(9,'$ACADVER'),(1,'AC1009'),(9,'$LUNITS'),(70,2),(9,'$INSUNITS'),(70,4),(0,'ENDSEC'))
    add((0,'SECTION'),(2,'TABLES'),(0,'TABLE'),(2,'LAYER'),(70,7))
    for layer,color in [('SPACES',8),('WALLS',7),('OPENINGS',2),('DIMENSIONS',3),('LABELS',5),('FURNITURE',4),('COLUMNS',1)]:
        add((0,'LAYER'),(2,layer),(70,0),(62,color),(6,'CONTINUOUS'))
    add((0,'ENDTAB'),(0,'ENDSEC'),(0,'SECTION'),(2,'ENTITIES'))
    for si,s in enumerate(g['spaces']):
        poly('SPACES',s['polygon'])
        cx=sum(p[0] for p in s['polygon'])/len(s['polygon']);cy=sum(p[1] for p in s['polygon'])/len(s['polygon'])
        text('LABELS',f"{s['id']} {s['area_mm2']/1e6:.2f} m2",[g['bbox'][0]+(si%4)*2100,g['bbox'][3]+260+int(si/4)*300])
    for box in g['boxes']:
        if box['z0'] == 0 and box['z1'] > 1200: poly('COLUMNS' if box.get("kind")=="column" else 'WALLS',box['polygon'])
    for f in g.get("fixtures",[]):
        x,y,dx,dy=[f[q] for q in ("x_mm","y_mm","width_mm","depth_mm")]
        poly("FURNITURE",[[x,y],[x+dx,y],[x+dx,y+dy],[x,y+dy]])
    for o in g['openings']:
        line('OPENINGS',o['a'],o['b'])
        mid=[(o['a'][0]+o['b'][0])/2,(o['a'][1]+o['b'][1])/2]
        text('LABELS',f"{o['id']} {fmt(o['width'])}x{fmt(o['height'])}",[mid[0]+80,mid[1]+80],90)
    x0,y0,x1,y1=g['bbox']; dy=y0-450;dx=x0-450
    line('DIMENSIONS',[x0,y0],[x0,dy]);line('DIMENSIONS',[x1,y0],[x1,dy]);line('DIMENSIONS',[x0,dy],[x1,dy])
    text('DIMENSIONS',fmt(x1-x0),[(x0+x1)/2-150,dy-180],120)
    line('DIMENSIONS',[x0,y0],[dx,y0]);line('DIMENSIONS',[x0,y1],[dx,y1]);line('DIMENSIONS',[dx,y0],[dx,y1])
    text('DIMENSIONS',fmt(y1-y0),[dx-300,(y0+y1)/2],120)
    add((0,'ENDSEC'),(0,'EOF'))
    path.write_text(''.join(out),encoding='ascii',newline='\n')


def fmt(v): return f'{v:.6f}'.rstrip('0').rstrip('.') if abs(v) >= 1e-7 else '0'


def decode_console(blob):
    if not blob: return ''
    if blob.startswith((b'\xff\xfe',b'\xfe\xff')): return blob.decode('utf-16',errors='replace')
    if blob[1::2].count(0) > len(blob)//5: return blob.decode('utf-16-le',errors='replace')
    return blob.decode('utf-8',errors='replace')


def write_obj(g,path,mtlpath):
    colors={'metal':(.1,.15,.15),'fabric':(.16,.35,.3),'oak':(0.63,0.42,0.25),'carpet':(0.49,0.48,0.43),'default':(0.72,0.72,0.68),'wall':(0.85,0.83,0.78)}
    for s in g['spaces']: colors.setdefault(s['floor'],colors['default'])
    mtlpath.write_text(''.join(f'newmtl {name}\nKd {r:.3f} {gg:.3f} {b:.3f}\nKa 0.2 0.2 0.2\nKs 0 0 0\n\n' for name,(r,gg,b) in colors.items()),encoding='utf-8')
    lines=['# Design Dispatch editable OBJ; units millimetres, Z up\n',f'mtllib {mtlpath.name}\n']; index=1
    def face(verts,material,name):
        nonlocal index
        lines.append(f'o {name}\nusemtl {material}\n')
        for x,y,z in verts: lines.append(f'v {fmt(x)} {fmt(y)} {fmt(z)}\n')
        lines.append('f '+' '.join(str(i) for i in range(index,index+len(verts)))+'\n');index+=len(verts)
    for s in g['spaces']:
        # Orthogonal interiors can be concave; ear clipping makes each surface portable.
        for tri in s['triangles']: face([(x,y,0) for x,y in tri],s['floor'],f"floor_{s['id']}")
    for box in g['boxes']+g.get('parts',[]):
        p=box['polygon'];z0=box['z0'];z1=box['z1']; material=box.get('material','wall')
        face([(x,y,z1) for x,y in p],material,box['id']+'_top')
        face([(x,y,z0) for x,y in reversed(p)],material,box['id']+'_bottom')
        for a,b in zip(p,p[1:]+p[:1]): face([(a[0],a[1],z0),(b[0],b[1],z0),(b[0],b[1],z1),(a[0],a[1],z1)],material,box['id']+'_side')
    path.write_text(''.join(lines),encoding='utf-8',newline='\n')


def triangulate(poly):
    points=poly[:] if area(poly)>0 else list(reversed(poly)); remaining=list(range(len(points))); tris=[]
    def cross(a,b,c): return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    def inside(p,a,b,c): return cross(a,b,p)>=-1e-8 and cross(b,c,p)>=-1e-8 and cross(c,a,p)>=-1e-8
    while len(remaining)>3:
        found=False
        for k in range(len(remaining)):
            ia,ib,ic=remaining[k-1],remaining[k],remaining[(k+1)%len(remaining)]
            a,b,c=points[ia],points[ib],points[ic]
            if cross(a,b,c)<=1e-8: continue
            if any(inside(points[j],a,b,c) for j in remaining if j not in (ia,ib,ic)): continue
            tris.append([a,b,c]);del remaining[k];found=True;break
        if not found: raise ValueError('space triangulation failed')
    tris.append([points[i] for i in remaining]);return tris


SKETCHUP_SCRIPT = r'''# Run in SketchUp Ruby Console: load "absolute/path/build_sketchup.rb"
require 'json'
data = JSON.parse(File.read(File.join(__dir__, 'geometry.json'), encoding: 'UTF-8'))
model = Sketchup.active_model
raise 'Save or close the current model before building' unless model.path.to_s.empty? && model.entities.empty?
model.start_operation('Build Design Dispatch geometry', true)
begin
  mats = model.materials
  palette = {'wall'=>[217,212,199], 'oak'=>[161,107,64], 'carpet'=>[125,122,110], 'default'=>[184,184,173]}
  palette.each do |name,rgb|
    mat = mats[name] || mats.add(name)
    mat.color = Sketchup::Color.new(*rgb)
  end
  to_inch = 1.0 / 25.4
  add_surface = lambda do |entities, coords, material|
    pts = coords.map { |v| Geom::Point3d.new(v[0]*to_inch, v[1]*to_inch, v[2]*to_inch) }
    face = entities.add_face(pts)
    if face
      face.material = mats[material] || mats['default']
      face.back_material = face.material
    end
  end
  data['spaces'].each do |s|
    group = model.entities.add_group
    group.name = "Floor #{s['id']} #{s['name']}"
    add_surface.call(group.entities, s['polygon'].map {|p| [p[0],p[1],0]}, s['floor'])
  end
  (data['boxes'] + (data['parts'] || [])).each do |b|
    group = model.entities.add_group
    group.name = "#{b['kind']} #{b['id']}"
    p = b['polygon']; z0=b['z0']; z1=b['z1']
    add_surface.call(group.entities, p.map {|v| [v[0],v[1],z1]}, 'wall')
    add_surface.call(group.entities, p.reverse.map {|v| [v[0],v[1],z0]}, 'wall')
    p.each_with_index do |a,i|
      c=p[(i+1)%p.length]
      add_surface.call(group.entities, [[a[0],a[1],z0],[c[0],c[1],z0],[c[0],c[1],z1],[a[0],a[1],z1]], 'wall')
    end
  end
  model.commit_operation
  model.active_view.zoom_extents
  raise 'SketchUp save failed' unless model.save(File.join(__dir__, 'model.skp'))
rescue => e
  model.abort_operation
  raise e
end
'''

BLENDER_SCRIPT = r'''# blender --background --python build_blender.py
import bpy, json, os
base=os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(base,'geometry.json'),encoding='utf-8') as f: data=json.load(f)
bpy.ops.object.select_all(action='SELECT'); bpy.ops.object.delete(use_global=False)
scene=bpy.context.scene;scene.unit_settings.system='METRIC';scene.unit_settings.scale_length=0.001
def material(name,color):
    m=bpy.data.materials.new(name);m.diffuse_color=(*color,1);return m
mats={'wall':material('wall',(0.85,0.83,0.78)),'oak':material('oak',(0.63,0.42,0.25)),
      'carpet':material('carpet',(0.49,0.48,0.43)),'default':material('default',(0.72,0.72,0.68))}
def add(name,verts,faces,mat):
    mesh=bpy.data.meshes.new(name);mesh.from_pydata(verts,[],faces);mesh.update()
    obj=bpy.data.objects.new(name,mesh);bpy.context.collection.objects.link(obj)
    obj.data.materials.append(mats.get(mat,mats['default']))
for s in data['spaces']:
    for i,poly in enumerate(s['triangles']):
        add('floor_'+s['id']+'_'+str(i),[(x,y,0) for x,y in poly],[(0,1,2)],s['floor'])
for b in data['boxes']:
    p=b['polygon'];n=len(p);z0=b['z0'];z1=b['z1']
    verts=[(x,y,z0) for x,y in p]+[(x,y,z1) for x,y in p]
    faces=[tuple(reversed(range(n))),tuple(range(n,2*n))]
    faces += [(i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n)]
    add(b['id'],verts,faces,'wall')
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(base,'model.blend'))
'''


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('input_json',type=Path);parser.add_argument('output_dir',type=Path)
    parser.add_argument('--native-blender',metavar='BLENDER_EXE',help='Run generated Blender script and save model.blend')
    parser.add_argument('--native-dwg',metavar='ACCORECONSOLE_EXE',help='Convert plan.dxf to model.dwg with AutoCAD Core Console')
    parser.add_argument('--layout',type=Path)
    args=parser.parse_args()
    source=args.input_json.resolve(strict=True);out=args.output_dir.resolve()
    if out.exists(): raise ValueError('output directory already exists')
    if source == out or source in out.parents: raise ValueError('output must be separate from input')
    data=json.loads(source.read_text(encoding='utf-8-sig'))
    g=make_geometry(data)
    if args.layout:
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        from furniture import furnish
        furnish(g,json.loads(args.layout.read_text(encoding="utf8")))
    out.mkdir(parents=True)
    artifacts=['plan.dxf','model.obj','model.mtl','geometry.json','build_sketchup.rb','build_blender.py']
    (out/'geometry.json').write_text(json.dumps(g,ensure_ascii=False,indent=2),encoding='utf-8')
    write_dxf(g,out/'plan.dxf');write_obj(g,out/'model.obj',out/'model.mtl')
    (out/'build_sketchup.rb').write_text(SKETCHUP_SCRIPT,encoding='utf-8')
    (out/'build_blender.py').write_text(BLENDER_SCRIPT,encoding='utf-8')
    issues=[];status='ok'
    if args.native_blender:
        exe=Path(args.native_blender).resolve(strict=True)
        try:
            proc=subprocess.run([str(exe),'--background','--factory-startup','--disable-autoexec','--python-exit-code','1',
                                 '--python',str(out/'build_blender.py')],capture_output=True,text=True,encoding='utf-8',
                                errors='replace',timeout=180)
            (out/'blender.log').write_text(proc.stdout+'\n'+proc.stderr,encoding='utf-8')
            artifacts.append('blender.log')
            if proc.returncode==0 and (out/'model.blend').exists(): artifacts.append('model.blend')
            else: status='review';issues.append(f'Blender native export failed with code {proc.returncode}; see blender.log')
        except (subprocess.TimeoutExpired, OSError) as exc:
            status='review';issues.append(f'Blender native export failed: {exc}')
    if args.native_dwg:
        exe=Path(args.native_dwg).resolve(strict=True)
        dwg=out/'plan.dwg'
        script=out/'save_dwg.scr'
        # AutoCAD command line consumes one line per prompt. Paths are quoted because spaces are common.
        script.write_text('_FILEDIA\n0\n_CMDDIA\n0\n_.SAVEAS\n2018\n"'+dwg.name+'"\n',encoding='ascii',newline='\n')
        artifacts.append('save_dwg.scr')
        try:
            proc=subprocess.run([str(exe),'/i',str(out/'plan.dxf'),'/s',str(script),'/l','en-US'],cwd=out,capture_output=True,timeout=180)
            (out/'autocad.log').write_text(decode_console(proc.stdout)+'\n'+decode_console(proc.stderr),encoding='utf-8')
            artifacts.append('autocad.log')
            if proc.returncode==0 and dwg.exists() and dwg.stat().st_size>1000: artifacts.append('plan.dwg')
            else: status='review';issues.append(f'AutoCAD native export failed with code {proc.returncode}; see autocad.log')
        except (subprocess.TimeoutExpired, OSError) as exc:
            status='review';issues.append(f'AutoCAD native export failed: {exc}')
    metrics={'spaces':len(g['spaces']),'walls':len(g['walls']),'openings':len(g['openings']),
             'wall_solids':len(g['boxes']),'floor_area_m2':round(sum(s['area_mm2'] for s in g['spaces'])/1e6,4),
             'bbox_mm':g['bbox']}
    report={'status':status,'revision':g['revision'],'artifacts':artifacts,'issues':issues,'metrics':metrics}
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':
    try: main()
    except Exception as exc:
        print(f'authoring: {exc}',file=sys.stderr);sys.exit(2)
