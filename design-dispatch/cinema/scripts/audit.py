"""Read-only audit of a progressive CFR film or a one-video-per-slide OfficeCLI deck."""
import sys,os
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from brief import *
import subprocess as sp,zipfile,hashlib,posixpath,xml.etree.ElementTree as ET
from urllib.parse import unquote
def sha(p):
    with Path(p).open('rb') as fp:return hashlib.file_digest(fp,'sha256').hexdigest()
def run(*args):
    return sp.check_output([str(x) for x in args])
def check_text(d,content):
    for bad in d.get('forbidden',[]):require(bad not in content,f'stale term {bad}')
def video(file,d,shot=None,decode=True):
    rate,rows=timeline(d)
    n=shot['frames'] if shot else rows[-1]['stop']
    info=json.loads(run('ffprobe','-v','error','-select_streams','v:0','-show_entries',
      'stream=width,height,codec_name,pix_fmt,avg_frame_rate,time_base,duration:format_tags=title:chapter=start_time,end_time:chapter_tags=title:packet=pts,dts,duration,flags','-of','json',file))
    st=info['streams'][0];pk=info.pop('packets')
    require([st['width'],st['height']]==d['size'] and F(st['avg_frame_rate'])==rate, f'{file} size/rate {st}')
    require(len(pk)==n,f'{file}: {len(pk)} packets vs {n}')
    for key in ['codec_name','pix_fmt']:
        if key in d:require(d[key]==st[key],f'{key}: {st[key]}')
    tb=F(st['time_base']); step=1/(tb*rate)
    pts=sorted(int(p['pts']) for p in pk);dts=[int(p['dts']) for p in pk]
    require(pts[0]==0 and len(set(pts))==n and all(abs(x-i*step)<=1 for i,x in enumerate(pts)),'PTS gap or duplicate')
    require(all(b>a for a,b in zip(dts,dts[1:])),'non-increasing DTS')
    require(all(abs(int(p['duration'])-step)<=1 for p in pk),'packet duration')
    require(abs(F(st['duration'])-n/rate)<=max(tb,F(1,1000000)),'duration')
    check_text(d,json.dumps(info,ensure_ascii=False))
    keys={int(p['pts']) for p in pk if 'K' in p['flags']}
    require(0 in keys,'first frame is not random access')
    ch=info.get('chapters',[])
    if not shot and d.get('chapters',True):
        require(len(ch)==len(rows),'chapter count')
        for c,x in zip(ch,rows):
            for field,k in [('start_time','start'),('end_time','stop')]:
                require(abs(F(c[field])-x[k]/rate)<=max(F(1,1000),tb),f'chapter timing {x["id"]}')
            require(x['title'] in c.get('tags',{}).get('title',''),f'chapter title {x["id"]}')
            require(pts[x['start']] in keys,f'chapter keyframe {x["id"]}')
    result=dict(stream=st,packets=n,chapters=len(ch),decode=False,sha256=sha(file))
    if decode:
        if shot:
            run('ffmpeg','-v','error','-xerror','-i',file,'-map','0:v:0','-f','null','-')
        else:
            select=sorted({f for x in rows for f in (x['start'],x['stop']-1)})
            expr='+'.join(f'eq(n\\,{i})' for i in select)
            b=run('ffmpeg','-v','error','-xerror','-i',file,'-map','0:v:0','-vf',
              'select='+expr+',scale=160:90:flags=area,format=gray','-fps_mode','passthrough','-f','rawvideo','-')
            size=160*90;require(len(b)==size*len(select),'boundary decode')
            frames={k:b[i*size:(i+1)*size] for i,k in enumerate(select)}
            result['joins']=[]
            for x in rows[1:]:
                f=x['start'];mad=sum(abs(a-b)for a,b in zip(frames[f-1],frames[f]))/size
                result['joins'].append(dict(page=x['page'],mad=round(mad,4),cut=x['cut']))
                if not x['cut'] and 'max_join_mad' in d:require(mad<=d['max_join_mad'],f'join {x["page"]} MAD {mad:.3f}')
        result['decode']=True
    return result
def local(src,path):
    return posixpath.normpath(posixpath.join(posixpath.dirname(src),unquote(path))).lstrip('/')
def deck(file,d,folder=None):
    rate,rows=timeline(d);ann=d.get('appendix',[]);media=[];notes=0
    with zipfile.ZipFile(file) as z:
        require(z.testzip() is None,'corrupt zip')
        for f in z.namelist():
            if f.endswith('.rels'):
                for e in ET.fromstring(z.read(f)):
                    if e.get('TargetMode')=='External':
                        require(e.get('Type','').endswith('/hyperlink') and d.get('allow_links'),f'external {f}')
            if f.endswith('.xml'):check_text(d,z.read(f).decode('utf8',errors='replace'))
        def rel(src):
            a,b=posixpath.split(src)
            return {e.get('Id'):(e.get('Type').split('/')[-1],local(src,e.get('Target'))) for e in ET.fromstring(z.read(a+'/_rels/'+b+'.rels'))}
        src='ppt/presentation.xml';mapping=rel(src)
        pres=ET.fromstring(z.read(src));ids=pres.findall('./{*}sldIdLst/{*}sldId')
        require(len(ids)==len(rows)+len(ann),'page count')
        for i,node in enumerate(ids):
            rid=next(val for k,val in node.attrib.items() if k.endswith('}id'))
            uri=mapping[rid][1];sl=ET.fromstring(z.read(uri));links=rel(uri)
            hidden=sl.get('show')in ('0','false');require(hidden==(i>=len(rows)),f'visibility {i+1}')
            refs={v for t,v in links.values() if t in ('media','video')}
            ns=[v for t,v in links.values() if t=='notesSlide']
            require(len(ns)==1,f'notes {i+1}')
            body=''.join(ET.fromstring(z.read(ns[0])).itertext());notes+=1
            item=ann[i-len(rows)] if hidden else rows[i]
            compact=lambda x:''.join(x.replace('\\n','').split())
            require(compact(item['note']) in compact(body),f'note mismatch {i+1}')
            imgs=[v for t,v in links.values()if t=='image']
            require(len(imgs)==1 and imgs[0] in z.namelist(),f'image {i+1}')
            if hidden:
                require(not refs,f'video in annex {i+1}')
                if folder:require(sha(Path(folder)/item['image'])==hashlib.sha256(z.read(imgs[0])).hexdigest(),f'appendix {i+1}')
                continue
            require(len(refs)==1 and sl.find('.//{*}video') is not None,f'video {i+1}')
            require(sl.find('{*}transition') is None and b'playFrom(0)' in z.read(uri) and b'loop="1"' not in z.read(uri),f'playback {i+1}')
            target=refs.pop();digest=hashlib.sha256(z.read(target)).hexdigest()
            if folder:
                require(sha(Path(folder)/(item['id']+'.mp4'))==digest,f'clip mismatch {i+1}')
                require(sha(Path(folder)/(item['id']+'.jpg'))==hashlib.sha256(z.read(imgs[0])).hexdigest(),f'poster mismatch {i+1}')
            media.append(digest)
    return dict(visible=len(media),hidden=len(ann),notes=notes,sha256=sha(file),embedded=media,compared_to_files=bool(folder))
def release(folder,manifest):
    folder=Path(folder).resolve();issues=[];matched=0
    for it in manifest['items']:
        p=(folder/it['name']).resolve()
        require(folder in p.parents,'path outside release')
        if not p.is_file():issues.append(['missing',it['name']])
        elif sha(p)!=it['sha'].lower():issues.append(['changed',it['name']])
        else:matched+=1
    require(matched+len(issues)>0,'empty manifest')
    extra=sorted({p.relative_to(folder).as_posix() for p in folder.rglob('*')if p.is_file()}-{Path(it['name']).as_posix() for it in manifest['items']})
    return dict(matched=matched,issues=issues,extra=extra)
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('kind',choices=['video','deck','release'])
    ap.add_argument('json_file');ap.add_argument('target');ap.add_argument('--clips');ap.add_argument('--quick',action='store_true')
    ap.add_argument('--out',type=Path);a=ap.parse_args();d=load(a.json_file)
    if a.kind=='video':res=video(a.target,d,decode=not a.quick)
    elif a.kind=='deck':res=deck(a.target,d,a.clips)
    else:res=release(a.target,d)
    raw=json.dumps(res,ensure_ascii=False,indent=2)
    if a.out:
        with a.out.open('x',encoding='utf8') as f:f.write(raw)
    else:print(raw)
    if res.get('issues') or res.get('extra'):raise SystemExit(2)
