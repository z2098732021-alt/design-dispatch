"""Package mute 16:9 CFR clips into a master and/or OfficeCLI presentation."""
import sys,os
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from audit import *
import shutil
def pack(d,root,out,mode,compat):
    rate,rows=timeline(d);out=out.resolve();root=root.resolve()
    require(d['size'][0]*9==d['size'][1]*16 and rate.denominator==1,'packer: 16:9, integer fps only')
    out.mkdir(parents=True,exist_ok=False)
    bank=out/'source';bank.mkdir()
    ops=[];lines=['ffconcat version 1.0'];fingerprints=set();inputs={}
    def add(path,t,**kwargs):ops.append(dict(op='add',path=path,type=t,props=kwargs))
    def pic(path):return dict(src=str(path),x='0pt',y='0pt',width='960pt',height='540pt')
    def snapshot(name):
        p=(root/name).resolve();require(root in p.parents and p.is_file(),f'input {name}')
        q=bank/p.name
        require(not q.exists(),f'nonunique {q.name}')
        shutil.copyfile(p,q);inputs[name]=sha(q)
        require(sha(p)==inputs[name],f'input changed {name}')
        return q
    for row in rows:
        name=row['id'];n=row['page'];s=f'/slide[{n}]';f=snapshot(name+'.mp4')
        st=video(f,d,row)['stream']
        require(st['codec_name']=='h264' and st['pix_fmt']=='yuv420p',f'{name} requires H.264 yuv420p')
        specs=json.loads(run('ffprobe','-v','error','-show_data_hash','sha256','-show_entries',
          'stream=codec_type,extradata_hash,time_base,sample_aspect_ratio,color_space,color_transfer,color_primaries,color_range','-of','json',f))['streams']
        require(len(specs)==1 and specs[0]['codec_type']=='video','supply silent video-only clips or use audio workflow')
        fingerprints.add(json.dumps(specs,sort_keys=True))
        lines.append(f"file 'source/{name}.mp4'")
        if mode=='film':continue
        poster=bank/(name+'.jpg')
        run('ffmpeg','-nostdin','-v','error','-n','-i',f,'-frames:v','1','-q:v','2',poster)
        add('/','slide',name=f"{n:02}  {row['title']}",background='202125')
        add(s,'video',**pic(f),poster=str(poster),autoPlay='true',loop='false')
        if compat:ops.append(dict(op='raw-set',part=s,xpath="//p:cTn[@nodeType='mainSeq']",action='setattr',xml='dur=1'))
        add(s,'notes',text=f"{row['title']}\n现场 {row['live']} – {row['live_end']}　连播 {row['movie']} – {row['movie_end']}\n{row['note']}\n{row['cue']}")
    result={'inputs':inputs}
    if mode!='deck':
        require(len(fingerprints)==1,'different codec parameters: normalize clips first')
        lst=out/'concat.txt';lst.write_text('\n'.join(lines)+'\n',encoding='utf8')
        meta=out/'chapters.txt';meta.write_text(chapters(d),encoding='utf8')
        movie=out/'master.mp4'
        run('ffmpeg','-nostdin','-v','error','-n','-f','concat','-safe','1','-i',lst,'-f','ffmetadata','-i',meta,
          '-map','0:v:0','-map_metadata','1','-map_chapters','1','-c:v','copy','-movflags','+faststart',movie)
        result['movie']=video(movie,d)
    if mode!='film':
        for n,v in enumerate(d.get('appendix',[]),len(rows)+1):
            f=snapshot(v['image']);s=f'/slide[{n}]'
            dimensions=run('ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=width,height','-of','csv=p=0',f)
            w,h=map(int,dimensions.split(b','))
            require(9*w==16*h,'letterbox appendix image first')
            add('/','slide',name=v['title'],hidden='true');add(s,'picture',**pic(f));add(s,'notes',text=v['note'])
        spec=out/'office_ops.json';spec.write_text(json.dumps(ops,ensure_ascii=False,indent=1),encoding='utf8')
        dst=out/'show.pptx'
        def cli(*args):
            v=sp.run(['officecli',*map(str,args)],stdout=sp.PIPE,stderr=sp.STDOUT,timeout=4200)
            text=v.stdout.decode('utf8',errors='replace')
            with (out/'office.log').open('a',encoding='utf8') as log:log.write(str(args)+'\n'+text+'\n')
            require(v.returncode==0 and 'UNSUPPORTED props' not in text,text[-1000:])
            return text
        cli('--version');cli('create',dst)
        try:
            cli('batch',dst,'--input',spec);cli('save',dst)
            val=cli('validate',dst);require('Validation passed' in val,val)
            cli('view',dst,'outline')
        finally:cli('close',dst)
        result['deck']=deck(dst,d,bank)
    (out/'checks.json').write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding='utf8')
    print(out,'File checks only. Inspect the joins, text, and live playback.')
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('plan');ap.add_argument('clips',type=Path);ap.add_argument('newdir',type=Path)
    ap.add_argument('--mode',choices=['film','deck','both'],default='both');ap.add_argument('--compat-mainseq',action='store_true')
    a=ap.parse_args();pack(load(a.plan),a.clips,a.newdir,a.mode,a.compat_mainseq)
