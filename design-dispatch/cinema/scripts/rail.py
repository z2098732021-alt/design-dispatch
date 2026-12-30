"""Bake camera poses in an isolated Blender process. Supply plan rail new.blend after --."""
import sys,math,bpy
from pathlib import Path
from mathutils import Vector
sys.path.insert(0,str(Path(__file__).resolve().parent))
import sys,os
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from brief import load,timeline,require
plan,rail,dest=map(Path,sys.argv[sys.argv.index('--')+1:])
d=load(plan);cfg=load(rail);fps,rows=timeline(d);keys=cfg['keys'];frames=[k['frame'] for k in keys]
require(dest.suffix.lower()=='.blend' and not dest.exists() and dest.parent.is_dir(),'new .blend required')
require(fps.denominator==1 and frames[0]==1 and frames[-1]==rows[-1]['stop'],'integer fps; first and last frames must match plan')
require(all(type(t)==int for t in frames) and all(b>a for a,b in zip(frames,frames[1:])),'frame order')
def unpack(k):
    require(len(k['eye'])==len(k['aim'])==3 and k['lens']>0,'eye aim lens')
    return k['eye']+k['aim']+[k['lens'],k.get('shift_x',0),k.get('shift_y',0)]
vals=list(map(unpack,keys))
def slope(i,c):
    if i==0 or i==len(keys)-1 or keys[i].get('stop'):return 0
    a=(vals[i][c]-vals[i-1][c])/(frames[i]-frames[i-1])
    b=(vals[i+1][c]-vals[i][c])/(frames[i+1]-frames[i])
    return 2*a*b/(a+b) if a*b>0 else 0
def pose(i,t):
    n=frames[i+1]-frames[i];u=(t-frames[i])/n;v=1-u
    return [(1+2*u)*v*v*a+(1+2*v)*u*u*b+n*u*v*(v*slope(i,c)-u*slope(i+1,c))
            for c,(a,b) in enumerate(zip(vals[i],vals[i+1]))]
scene=bpy.context.scene
require(not any(m.camera for m in scene.timeline_markers),'camera-bound markers would override rail')
camdata=bpy.data.cameras.new(cfg['camera']);cam=bpy.data.objects.new(cfg['camera'],camdata)
scene.collection.objects.link(cam);scene.camera=cam;cam.rotation_mode='QUATERNION'
camdata.sensor_width=cfg['sensor_mm'];camdata.sensor_fit='HORIZONTAL'
camdata.clip_start,camdata.clip_end=cfg['clip']
scene.frame_start=1;scene.frame_end=frames[-1];scene.render.fps=int(fps);scene.render.fps_base=1
scene.render.resolution_x,scene.render.resolution_y=d['size'];scene.render.resolution_percentage=100
scene.render.pixel_aspect_x=scene.render.pixel_aspect_y=1
for x in rows:scene.timeline_markers.new(x['id'],frame=x['start']+1)
prev=None;last=None;i=0;vmax=(0,0);amax=(0,0);checks={}
for t in range(1,frames[-1]+1):
    if t>frames[i+1]:i+=1
    v=pose(i,t);eye=Vector(v[:3]);axis=Vector(v[3:6])-eye
    require(axis.length>1e-7 and abs(axis.normalized().z)<.99999,f'look-at singularity at {t}, use explicit rotation for vertical shots')
    rot=axis.to_track_quat('-Z','Y')
    if prev is not None:
        if rot.dot(prev)<0:rot.negate()
        vmax=max(vmax,((eye-last).length*float(fps),t))
        amax=max(amax,(math.degrees(prev.rotation_difference(rot).angle)*float(fps),t))
    cam.location=eye;cam.rotation_quaternion=rot;camdata.lens,camdata.shift_x,camdata.shift_y=v[6:]
    for obj,props in [(cam,['location','rotation_quaternion']),(camdata,['lens','shift_x','shift_y'])]:
        for prop in props:obj.keyframe_insert(data_path=prop,frame=t)
    if t in frames:checks[t]=(eye,rot,v[6:])
    prev,last=rot,eye
scene.frame_set(1)
bpy.ops.wm.save_as_mainfile(filepath=str(dest.resolve()),compress=True)
bpy.ops.wm.open_mainfile(filepath=str(dest.resolve()),load_ui=False)
s=bpy.context.scene;c=s.camera
for t,(eye,rot,lens) in checks.items():
    s.frame_set(t)
    require((c.location-eye).length<1e-4 and abs(c.rotation_quaternion.dot(rot))>.99999 and
      max(abs(x-y) for x,y in zip(lens,[c.data.lens,c.data.shift_x,c.data.shift_y]))<1e-4,f'readback {t}')
print('POSES',frames[-1],'peak units/s,frame',vmax,'peak degrees/s,frame',amax,'verified keys',len(checks))
