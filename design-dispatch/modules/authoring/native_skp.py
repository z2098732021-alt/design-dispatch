"""Create and verify an editable SKP through the installed SketchUp C API.

Invocation: python -B native_skp.py <geometry.json> <SketchUpAPI.dll> <new model.skp>
All geometry comes from the supplied JSON; no SketchUp UI or user model is touched.
"""
import ctypes as c
import json
import os
from pathlib import Path
import sys


def build(source, dll_path, dest):
    data=json.loads(source.read_text(encoding='utf-8'))
    data['boxes']+=data.get('parts',[])
    expected_groups={}
    def expect_group(name, vertices):
        if name in expected_groups: raise ValueError(f'duplicate SKP group name: {name}')
        expected_groups[name]=[[min(v[i] for v in vertices) for i in range(3)],
                               [max(v[i] for v in vertices) for i in range(3)]]
    if dest.exists(): raise ValueError('SKP destination already exists')
    if dll_path.name.lower() != 'sketchupapi.dll': raise ValueError('expected SketchUpAPI.dll')
    dll_dir=os.add_dll_directory(str(dll_path.parent))
    su=c.CDLL(str(dll_path))
    ref=c.c_void_p;ptr=c.byref;sz=c.c_size_t
    su.SUGroupToDrawingElement.restype=ref
    def call(name,*args):
        rc=getattr(su,'SU'+name)(*args)
        if rc: raise RuntimeError(f'SU{name}: error {rc}')
    def surface(group_entities,name,vertices,faces):
        group=ref();call('GroupCreate',ptr(group))
        call('EntitiesAddGroup',group_entities,group)
        call('GroupSetName',group,name.encode('utf-8'))
        entities=ref();call('GroupGetEntities',group,ptr(entities))
        geo=ref();call('GeometryInputCreate',ptr(geo))
        try:
            values=(c.c_double*(len(vertices)*3))(*(v/25.4 for xyz in vertices for v in xyz))
            call('GeometryInputSetVertices',geo,len(vertices),values)
            for indices in faces:
                loop=ref();call('LoopInputCreate',ptr(loop))
                for index in indices: call('LoopInputAddVertexIndex',loop,index)
                face_index=sz();call('GeometryInputAddFace',geo,ptr(loop),ptr(face_index))
            call('EntitiesFill',entities,geo,True)
        finally:
            call('GeometryInputRelease',ptr(geo))
    model=ref();readback=ref()
    su.SUInitialize()
    try:
        call('ModelCreate',ptr(model))
        root=ref();call('ModelGetEntities',model,ptr(root))
        for s in data['spaces']:
            for i,tri in enumerate(s['triangles']):
                name=f"floor_{s['id']}_{i}"
                vertices=[(x,y,0) for x,y in tri]
                expect_group(name,vertices)
                surface(root,name,vertices,[(0,1,2)])
        for b in data['boxes']:
            p=b['polygon'];n=len(p);z0=b['z0'];z1=b['z1']
            verts=[(x,y,z0) for x,y in p]+[(x,y,z1) for x,y in p]
            faces=[tuple(reversed(range(n))),tuple(range(n,2*n))]
            faces.extend((i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n))
            expect_group(b['id'],verts)
            surface(root,b['id'],verts,faces)
        call('ModelSaveToFile',model,str(dest).encode('utf-8'))
        call('ModelRelease',ptr(model));model=ref()
        call('ModelCreateFromFile',ptr(readback),str(dest).encode('utf-8'))
        read_root=ref();call('ModelGetEntities',readback,ptr(read_root))
        count=sz();call('EntitiesGetNumGroups',read_root,ptr(count))
        expected=len(expected_groups)
        if count.value != expected: raise ValueError(f'SKP group count {count.value}, expected {expected}')
        group_array=(ref*count.value)();call('EntitiesGetGroups',read_root,count,group_array,ptr(count))
        bounds=[]
        found=set()
        max_group_error=0.0
        for raw in group_array:
            string=ref();call('StringCreate',ptr(string))
            try:
                call('GroupGetName',ref(raw),ptr(string))
                length=sz();call('StringGetUTF8Length',string,ptr(length))
                name_buf=c.create_string_buffer(length.value+1)
                written=sz()
                call('StringGetUTF8',string,len(name_buf),name_buf,ptr(written))
                name=name_buf.value.decode('utf-8')
            finally:
                call('StringRelease',ptr(string))
            if name not in expected_groups: raise ValueError(f'unexpected SKP group: {name}')
            if name in found: raise ValueError(f'duplicate SKP group in readback: {name}')
            found.add(name)
            drawing=ref(su.SUGroupToDrawingElement(ref(raw)))
            box=(c.c_double*6)();call('DrawingElementGetBoundingBox',drawing,ptr(box))
            actual=[v*25.4 for v in box]
            bounds.append(actual)
            error=max(abs(a-b) for a,b in zip(actual,
                      expected_groups[name][0]+expected_groups[name][1]))
            max_group_error=max(max_group_error,error)
            if error>0.1: raise ValueError(f'SKP group {name} bounds error {error:.3f} mm')
        missing=set(expected_groups)-found
        if missing: raise ValueError(f'missing SKP groups: {sorted(missing)}')
        minimum=[min(box[i] for box in bounds) for i in range(3)]
        maximum=[max(box[i+3] for box in bounds) for i in range(3)]
        footprint=[p for s in data['spaces'] for p in s['polygon']]+[p for b in data['boxes'] for p in b['polygon']]
        expected_bounds=[[min(p[0] for p in footprint),min(p[1] for p in footprint),0],
                         [max(p[0] for p in footprint),max(p[1] for p in footprint),max(b['z1'] for b in data['boxes'])]]
        if max(abs(a-b) for actual,wanted in zip([minimum,maximum],expected_bounds)
               for a,b in zip(actual,wanted))>0.1:
            raise ValueError(f'SKP bounds {minimum,maximum}, expected {expected_bounds}')
        return {'groups':count.value,'bounds_mm':[minimum,maximum],'bytes':dest.stat().st_size,
                'matched_groups':len(found),'max_group_bbox_error_mm':max_group_error}
    finally:
        if model: call('ModelRelease',ptr(model))
        if readback: call('ModelRelease',ptr(readback))
        su.SUTerminate()
        dll_dir.close()


if __name__ == '__main__':
    if len(sys.argv)!=4: raise SystemExit('usage: native_skp.py geometry.json SketchUpAPI.dll model.skp')
    print(json.dumps(build(Path(sys.argv[1]).resolve(strict=True),Path(sys.argv[2]).resolve(strict=True),Path(sys.argv[3]).resolve()),ensure_ascii=False))
