"""Blender background only. Load generated model, add editable test fit, render low cutaway."""
from pathlib import Path
import sys,json,math,bpy,hashlib
from mathutils import Vector
args=sys.argv[sys.argv.index('--')+1:]
base=Path(args[0]); out=base/'release'
def read(p):return json.loads((base/p).read_text(encoding='utf8'))
data=read('input.json');rooms=read('studio/materials.json')['rooms']
layouts=read('interiors/layouts.json')
chosen=next(o for o in layouts['variants'] if o['id']==layouts['selected_variant_id'])
scene=bpy.context.scene
scene['revision']=data['revision']
scene['design_fixtures']=len(chosen['fixtures'])
scene.unit_settings.scale_length=.001
def material(name,color,rough=.64,grain=False):
    mat=bpy.data.materials.new(name);mat.use_nodes=True
    if isinstance(color,str):color=tuple((int(color[i:i+2],16)/255)**2.2 for i in (1,3,5))
    mat.diffuse_color=(*color,1)
    nt=mat.node_tree;bs=nt.nodes.get('Principled BSDF')
    bs.inputs['Base Color'].default_value=(*color,1);bs.inputs['Roughness'].default_value=rough
    if grain:
        tc=nt.nodes.new('ShaderNodeTexCoord');mp=nt.nodes.new('ShaderNodeMapping')
        mp.inputs['Scale'].default_value=(2,35,3)
        noise=nt.nodes.new('ShaderNodeTexNoise'); noise.inputs["Scale"].default_value=3
        cr=nt.nodes.new('ShaderNodeValToRGB')
        cr.color_ramp.elements[0].color=(*(v*.62 for v in color),1);cr.color_ramp.elements[1].color=(*(min(v*1.18,1) for v in color),1)
        for a,b in [(tc.outputs['Generated'],mp.inputs['Vector']),(mp.outputs[0],noise.inputs['Vector']),(noise.outputs['Fac'],cr.inputs[0]),(cr.outputs[0],bs.inputs['Base Color'])]:nt.links.new(a,b)
    return mat
chalk=material('Warm plaster','#EDE9DE');wood=material('Oak face','#C48A56',.5,True);coal=material('Graphite','#283A39');felt=material('Wool','#477568')
rust=material('Clay','#A75833');ash=material('Architectural base','#C7BFAF');ivory=material('Paper','#FFFBEA');gray=material('Perimeter','#EEEDE7')
swatches={r['id']:material("Floor "+r['id'],r['color'],.84,r['material']=='工程木地板') for r in rooms}
def cube(name,x,y,z,w,d,h,m,bev=0,rot=0):
    bpy.ops.mesh.primitive_cube_add(size=1,location=(x,y,z))
    ob=bpy.context.object;ob.name=name;ob.scale=(w,d,h)
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    ob.rotation_euler[2]=rot;ob.data.materials.append(m)
    if bev:
        mod=ob.modifiers.new('Edge radius','BEVEL');mod.width=min(bev,.46*min(w,d,h));mod.segments=4
    return ob
points=[p for r in data['spaces'] for p in r['polygon']]
X,Y=zip(*points);span=max(X)-min(X);depth=max(Y)-min(Y)
cx=(max(X)+min(X))/2;cy=(max(Y)+min(Y))/2
for o in list(scene.objects):
    if o.type!='MESH':continue
    o.data.materials.clear()
    if o.name.startswith("floor_"):
        o.data.materials.append(swatches[o.name[6:].rsplit("_",1)[0]])
    else:
        o.data.materials.append(chalk)
        o.hide_render=True
        o['cutaway_note']='Full geometry retained in viewport'
for box in read('authoring/geometry.json')['boxes']:
    x,y=zip(*box['polygon']);z=min(box['z1'],520 if max(x)-min(x)>max(y)-min(y) else 519.2)
    if z<=box['z0']:continue
    ob=cube("Section "+box['id'],(max(x)+min(x))/2,(max(y)+min(y))/2,(box['z0']+z)/2,max(x)-min(x),max(y)-min(y),z-box['z0'],chalk,5)
    ob.hide_set(True)
cube("Plinth",cx,cy,-94,span+150,depth+150,178,ash,18)
cube("Ground",cx,cy,-205,span*10,depth*20,32,gray)
for f in chosen['fixtures']:
    k=f["kind"];w=f["width_mm"];d=f["depth_mm"];x=f['x_mm']+w/2;y=f['y_mm']+d/2
    vx,vy={'east':(1,0),'west':(-1,0),'north':(0,1),'south':(0,-1),None:(0,1)}[f.get('facing')]
    def part(s,dx,dy,z,W,D,H,m,b=0):
        ob=cube(f["id"]+" "+s,x+dx,y+dy,z,W,D,H,m,b);ob['fixture']=f["id"];return ob
    if "chair" in k:
        fabric=rust if "meeting" in k else felt
        part("seat",0,0,446,w*.83,d*.83,92,fabric,44)
        part("back",-vx*w*.38,-vy*d*.38,629,66 if vx else w*.79,66 if vy else d*.79,374,fabric,30)
        if "task" in k:
            part('pedestal',0,0,225,62,62,395,coal,22)
            for i in range(5):
                theta=i*math.tau/5
                ob=part("foot",math.cos(theta)*107,math.sin(theta)*107,27.5,235,32,55,coal,12);ob.rotation_euler[2]=theta
        else:
            for i in [-1,1]:
                for j in [-1,1]:part("leg",i*w*.31,j*d*.31,204,37,37,408,wood,7)
    else:
        part('desk',0,0,735,w,d,42,wood,17)
        for i in [-1,1]:
            for j in [-1,1]:part('leg',i*(w/2-63),j*(d/2-63),357,42,42,714,coal,7)
        if k=='work_desk':
            dx=-vx*140;dy=-vy*140
            part('stand',dx,dy,831,38,38,160,coal)
            part('display',dx,dy,1040,32 if vx else 510,32 if vy else 510,310,coal,11)
            part('keys',vx*96,vy*96,762,136 if vx else 366,136 if vy else 366,12,ivory,5)
        else:
            part('sample',0,0,764.5,290,202,17,felt,4)
            part('swatch',34,0,778.5,240,175,11,ivory,3)
def look(o,target):o.rotation_euler=(Vector(target)-o.location).to_track_quat('-Z','Y').to_euler()
bpy.ops.object.camera_add(location=(cx+span*.32,cy-depth*1.8,span*1.42));cam=bpy.context.object;scene.camera=cam;cam.data.type="ORTHO";cam.data.clip_end=500000;cam.data.ortho_scale=max(span*1.38,depth*2.1);look(cam,(cx,cy,300))
bpy.ops.object.light_add(type="SUN",location=(cx-5000,cy-6000,11000));sun=bpy.context.object;sun.data.energy=2.45;sun.data.angle=.21;look(sun,(cx,cy,0))
world=bpy.data.worlds.new('Sky');world.use_nodes=True;world.node_tree.nodes.get("Background").inputs[0].default_value=(.93,.96,1,1);world.node_tree.nodes.get("Background").inputs[1].default_value=.66;scene.world=world
scene.render.engine='CYCLES';scene.cycles.samples=12;scene.cycles.use_denoising=True;scene.cycles.max_bounces=3
scene.render.resolution_x=1520;scene.render.resolution_y=960;scene.render.resolution_percentage=100
scene.render.use_stamp_filename=False
scene.render.image_settings.file_format="PNG";scene.render.filepath="//axon.png"
bpy.ops.wm.save_as_mainfile(filepath=str(out/"studio.blend"))
bpy.ops.render.render(write_still=True)
bpy.ops.wm.open_mainfile(filepath=str(out/"studio.blend"))
names={o.get('fixture') for o in bpy.context.scene.objects if o.get('fixture')}
if names!={o["id"] for o in chosen["fixtures"]}:raise ValueError("furniture readback")
(out/'blender-readback.json').write_text(json.dumps(dict(revision=bpy.context.scene['revision'],fixtures=sorted(names),version=bpy.app.version_string,objects=len(bpy.context.scene.objects),
    image_sha256=hashlib.sha256((out/'axon.png').read_bytes()).hexdigest(),
    model_sha256=hashlib.sha256((out/'studio.blend').read_bytes()).hexdigest())),encoding='utf8')
