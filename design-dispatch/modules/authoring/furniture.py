"""Rectilinear furniture components in local design millimetres."""
def furnish(g,layout):
    if layout["revision"]!=g["revision"] or layout["units"]!="mm":raise ValueError("Layout revision mismatch")
    v=next(o for o in layout["variants"] if o["id"]==layout["selected_variant_id"])
    if v["status"]=="blocked":raise ValueError("No admissible layout")
    g['fixtures']=v['fixtures'];parts=g['parts']=[]
    for f in v['fixtures']:
        w,d=f['width_mm'],f['depth_mm'];x,y=f['x_mm']+w/2,f['y_mm']+d/2
        u,t={"east":(1,0),"west":(-1,0),"south":(0,-1),"north":(0,1),None:(0,1)}[f.get("facing")]
        def add(key,dx,dy,z,a,b,h,material):
            X=x+dx-a/2;Y=y+dy-b/2
            parts.append(dict(id="fx_"+f['id']+"_"+key,material=material,polygon=[[X,Y],[X+a,Y],[X+a,Y+b],[X,Y+b]],z0=z,z1=z+h))
        chair='chair' in f["kind"]
        if chair:
            add("seat",0,0,400,w*.83,d*.83,92,"fabric")
            add("back",-u*w*.38,-t*d*.38,492,66 if u else w*.79,66 if t else d*.79,324,"fabric")
        else:
            add("desk",0,0,714,w,d,42,"oak")
            if f['kind']=='work_desk':
                add("stand",-u*140,-t*140,756,38,38,130,"metal")
                add("screen",-u*140,-t*140,886,32 if u else 510,32 if t else 510,310,"metal")
        for i in (-1,1):
            for j in (-1,1):add(f"leg_{i}_{j}",i*(.31*w if chair else w/2-63),j*(.31*d if chair else d/2-63),0,38,38,400 if chair else 714,"metal")
