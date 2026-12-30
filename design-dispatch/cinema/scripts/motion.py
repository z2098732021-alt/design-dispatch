"""Rank frame discontinuities and low-change runs. Luma proxy only, not a playback test."""
import sys,os
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from audit import *
import numpy as np
def scan(d,file,quiet,min_seconds):
    rate,rows=timeline(d); video(file,d,decode=False)
    w,h=192,108
    data=[]
    with sp.Popen(['ffmpeg','-v','error','-nostdin','-xerror','-i',str(file),'-map','0:v:0','-vf',
        f'scale={w}:{h}:flags=area,format=gray','-fps_mode','passthrough','-f','rawvideo','-'],stdout=sp.PIPE) as proc:
        last=None
        while True:
            buf=proc.stdout.read(w*h*64)
            if not buf:break
            block=np.frombuffer(buf,dtype=np.uint8).reshape(-1,w*h).astype(np.int16)
            seq=np.vstack([block[0] if last is None else last,block]);last=block[-1].copy()
            delta=np.abs(np.diff(seq,axis=0))
            data.append(np.stack([delta.mean(1),block.std(1),(delta>12).mean(1)],axis=1))
        require(proc.wait()==0,'decode error')
    arr=np.concatenate(data);require(len(arr)==rows[-1]['stop'],'decoded count')
    def runs(flags,limit):
        edges=np.diff(np.r_[0,flags,0].astype(int))
        return [[int(a),int(b)]for a,b in zip(np.where(edges==1)[0],np.where(edges==-1)[0])if b-a>=limit]
    pages=[]
    for x in rows:
        a,b=x['start'],x['stop'];ma,sd,changed=arr[a:b].T;static=ma<=quiet;static[0]=False
        i=int(np.argmax(ma[1:])+1)if len(ma)>1 else 0
        pages.append(dict(id=x['id'],page=x['page'],peak_frame=i,peak_mad=round(float(ma[i]),4),
             changed_fraction=round(float(changed[i]),5),low_change=runs(static,math.ceil(float(rate)*min_seconds)),
             low_contrast=runs(sd<2,1)))
    return dict(sha256=sha(file),frames=len(arr),gray_proxy=[w,h],fps=str(rate),quiet_mad=quiet,
        min_seconds=min_seconds,units='zero-based local frame intervals [start,end); low_change counts differences',pages=pages)
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('plan');ap.add_argument('movie');ap.add_argument('newfile',type=Path)
    ap.add_argument('--quiet',type=float,default=.1);ap.add_argument('--seconds',type=float,default=.5)
    a=ap.parse_args();require(a.quiet>=0 and a.seconds>0,'thresholds')
    result=scan(load(a.plan),a.movie,a.quiet,a.seconds)
    with a.newfile.open('x',encoding='utf8') as fp:json.dump(result,fp,ensure_ascii=False,indent=2)
    print('Decoded frames',result['frames'],'highest within-shot changes',[(p['page'],p['peak_frame'],p['peak_mad'])for p in sorted(result['pages'],key=lambda p:-p['peak_mad'])[:5]])

