"""Optional same-page fallback, or fingerprint a settled delivery tree outside that tree."""
import sys,os
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from audit import *
def freeze(root,path):
    root=root.resolve()
    require(root.is_dir() and root not in path.resolve().parents,'save the manifest outside the release')
    def inventory():
        files=sorted(root.rglob('*'));require(not any(p.is_symlink() or getattr(p,'is_junction',lambda:False)() for p in files),'use a physical delivery directory')
        return {p:(p.stat().st_size,p.stat().st_mtime_ns) for p in files if p.is_file()}
    first=inventory()
    require(first and not any(p.name.startswith('~$') or p.suffix.lower() in ('.tmp','.part') for p in first),'empty or unsettled directory')
    items=[dict(name=p.relative_to(root).as_posix(),bytes=b,sha=sha(p)) for p,(b,t) in first.items()]
    require(first==inventory(),'changed during fingerprinting')
    with path.open('x',encoding='utf8') as out:json.dump({'items':items},out,ensure_ascii=False,indent=2)
    print(len(items),'fingerprints')
def pdf(d,root,path):
    import pymupdf as mu
    require(path.suffix.lower()=='.pdf' and not path.exists(),'new PDF required')
    fps,rows=timeline(d);root=root.resolve();pages=[];toc=[];links=[]
    with mu.open() as doc:
        for i,item in enumerate(d['shots']+d.get('appendix',[]),1):
            if i<=len(rows) and 'still' not in item:
                k=item['still_frame'];require(type(k)==int and 0<=k<item['frames'],'zero-based still_frame')
                f=root/(item['id']+'.mp4')
                video(f,d,rows[i-1],decode=False)
                buf=run('ffmpeg','-v','error','-xerror','-i',f,'-vf',f'select=eq(n\\,{k})','-frames:v','1','-c:v','png','-f','image2pipe','-')
            else:
                f=(root/(item['still'] if i<=len(rows) else item['image'])).resolve()
                require(root in f.parents,'still outside root');buf=f.read_bytes()
            pix=mu.Pixmap(buf);w,h=d['size'];require(pix.width*h==pix.height*w,f'page {i} aspect')
            page=doc.new_page(width=960,height=960*h/w);page.insert_image(page.rect,stream=buf)
            toc.append([1,f"{i:02}  {item['title']}",i])
            for spec in item.get('links',[]):
                x,y,r,b=spec['box'];target=spec['page']
                require(0<=x<r<=1 and 0<=y<b<=1,'normalized link box')
                links.append((i-1,(960*x,page.rect.height*y,960*r,page.rect.height*b),target-1))
        for n,rect,to in links:
            require(0<=to<len(toc),'target page')
            doc[n].insert_link({'kind':mu.LINK_GOTO,'from':mu.Rect(rect),'page':to,'to':mu.Point(0,0)})
        doc.set_metadata({'title':d['title']});doc.set_toc(toc)
        with path.open('xb') as fp:fp.write(doc.tobytes(garbage=3,deflate=True))
    with mu.open(path) as doc:
        require(not doc.is_repaired and len(doc)==len(toc) and doc.get_toc()==toc,'PDF readback')
        targets=[]
        for i,p in enumerate(doc):
            require(bool(p.get_images()),f'missing still {i+1}')
            p.get_pixmap(matrix=mu.Matrix(.25,.25))
            targets.extend((i,x['page']) for x in p.get_links())
        require(sorted(targets)==sorted((n,to) for n,r,to in links),'PDF link targets')
        print(len(doc),'pages',len(links),'links',sha(path))
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('kind',choices=['pdf','freeze']);ap.add_argument('folder',type=Path)
    ap.add_argument('newfile',type=Path);ap.add_argument('--plan');a=ap.parse_args()
    if a.kind=='freeze':freeze(a.folder,a.newfile)
    else:pdf(load(a.plan),a.folder,a.newfile)
