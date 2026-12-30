"""Render current and previous case records as offline HTML."""
import argparse
import base64
from io import BytesIO
import json
from pathlib import Path
from html import escape as e
from urllib.parse import urlsplit

MAX_IMAGE = 12 * 1024**2
MAX_BATCH = 48 * 1024**2


def required(row, key, location):
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{location} 缺少文本字段 {key}')
    return value


def url(s):
    u = urlsplit(s)
    if u.scheme not in ('http','https') or not u.hostname or u.username is not None:
        raise ValueError('来源网址无效')
    return e(s, quote=True)


def image_data(root, case, remaining):
    from PIL import Image
    name = required(case,'image',case['id'])
    rel = Path(name)
    if rel.is_absolute() or rel.drive or rel.root or '..' in rel.parts or not rel.parts:
        raise ValueError('图片需位于底稿目录内')
    candidate = root.resolve()
    for part in rel.parts:
        candidate /= part
        if candidate.is_symlink() or getattr(candidate.lstat(),'st_file_attributes',0) & 1024:
            raise ValueError('图片路径不允许符号链接或目录联接')
    if not candidate.is_file() or not candidate.resolve().is_relative_to(root.resolve()):
        raise ValueError('请检查图片路径')
    limit = min(remaining, MAX_IMAGE)
    if candidate.stat().st_size > limit:
        raise ValueError('图片超过单张 12 MiB 或合计 48 MiB 上限')
    with candidate.open('rb') as stream:
        data = stream.read(limit+1)
    if len(data)>limit:
        raise ValueError('图片过大')
    try:
        header = Image.open(BytesIO(data))
    except Image.DecompressionBombError as exc:
        raise ValueError('图片像素过多') from exc
    with header as im:
        if im.format not in ('PNG','JPEG','WEBP') or im.width*im.height>24000000 or getattr(im,'is_animated',False):
            raise ValueError('仅支持 2400 万像素内的 PNG、JPEG、WEBP 静态图片')
        mime = im.format.lower()
        im.verify()
    with Image.open(BytesIO(data)) as im:
        im.load()
    return mime,base64.b64encode(data).decode('ascii'),len(data)


def load(p):
    data=json.loads(p.read_text(encoding='utf-8-sig'))
    if not isinstance(data,dict) or not isinstance(data.get('cases'),list):
        raise ValueError('需要 cases 数组')
    terms=data.get('conditions')
    if not isinstance(terms,list) or any(not isinstance(t,str) or not t.strip() for t in terms) or len(set(terms))!=len(terms):
        raise ValueError('conditions 需要唯一的条件名称')
    rows={}
    for i,c in enumerate(data['cases'],1):
        if not isinstance(c,dict):
            raise ValueError(f'第 {i} 条案例需为对象')
        k=required(c,'id',f'案例 {i}')
        for key in ('name','takeaway','limits','url'):
            required(c,key,k)
        url(c['url'])
        if k in rows or not isinstance(c.get('checks'),dict) or set(c['checks'])!=set(terms):
            raise ValueError('检查重复 ID 或硬条件 '+k)
        if c.get('image') is not None:
            required(c,'image',k)
            required(c,'credit',k)
            url(required(c,'image_url',k))
            if c.get('reviewed') is not True:
                raise ValueError('请先人工核图 '+k)
        status=set()
        for term,x in c['checks'].items():
            if not isinstance(x,dict):
                raise ValueError(f'{k} 条件格式有误 {term}')
            v=required(x,'status',k)
            required(x,'note',k)
            if v not in ('unknown','supported','contradicted'):
                raise ValueError(f'{k} 条件状态有误 {term}')
            status.add(v)
            if v!='unknown':
                required(x,'locator',k)
                if x.get('read') is not True:
                    raise ValueError('需核原文 '+k)
                url(required(x,'url',k))
        label='有冲突' if 'contradicted' in status else '待核实' if 'unknown' in status else '直接符合' if status else '参考'
        rows[k]=(label,c)
    return rows


def render(p,old):
    output=['''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>建筑案例对照</title><style>
    body{background:#f5f3ed;color:#183831;font:16px/1.65 system-ui;margin:5vw}main{display:grid;gap:20px;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr))}article{background:white;padding:22px;border-top:4px solid #347766}img{width:100%;max-height:350px;object-fit:contain}a{color:#226654}small{color:#82592a}select{font:inherit;margin:0 0 20px;padding:.4em}</style><h1>案例核对</h1><select aria-label="筛选" onchange="for(let a of document.querySelectorAll('article'))a.hidden=this.selectedIndex>0&&a.dataset.level!==this.value"><option>全部</option><option>直接符合</option><option>待核实</option><option>有冲突</option><option>参考</option></select>''']
    remaining=MAX_BATCH
    rows=load(p)
    if old is not None:
        output.append('<p>本轮未收录 · '+e('、'.join(old[k][1]['name'] for k in old if k not in rows) or '无')+'</p>')
    output.append('<main>')
    for k,(level,c) in rows.items():
        delta='' if old is None else '新增' if k not in old else old[k][0]+' → '+level if old[k][0]!=level else '记录变更' if old[k][1]!=c else '沿用'
        output.append(f'<article data-level="{level}"><small>{level}　{delta}</small><h2>'+e(c['name'])+'</h2>')
        if c.get('image'):
            mime,img,size=image_data(p.parent,c,remaining)
            remaining-=size
            output.append(f'<img alt="项目资料" src="data:image/{mime};base64,{img}"><a href="'+url(c['image_url'])+'">'+e(c['credit'])+'</a>')
        else:output.append('<small>文字资料 · 未附图</small>')
        for term,x in c['checks'].items():
            text={'supported':'有依据','unknown':'待核','contradicted':'冲突'}[x['status']]
            link='' if x['status']=='unknown' else ' <a href="'+url(x['url'])+'">'+e(x['locator'])+'</a>'
            output.append('<p>'+e(term)+' · '+text+'<br>'+e(x['note'])+link+'</p>')
        output.append('<b>可借鉴</b> '+e(c['takeaway'])+'<br><b>差异</b> '+e(c['limits'])+'<p><a href="'+url(c['url'])+'">阅读原文</a></p></article>')
    return ''.join(output)+'</main></html>'


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('current',type=Path,help='本轮案例 JSON')
    ap.add_argument('output',type=Path,help='新的 HTML 文件路径')
    ap.add_argument('old',type=Path,nargs='?',help='上一轮 JSON，可省略')
    a=ap.parse_args()
    try:
        if a.output.exists() or a.output.is_symlink():
            raise ValueError('输出文件已存在，请另选新路径以保留旧版')
        html=render(a.current,load(a.old) if a.old else None)
        with a.output.open('x',encoding='utf8') as f:
            f.write(html)
    except (ValueError,OSError,ImportError,KeyError,TypeError,SyntaxError,RuntimeError) as exc:
        ap.error(str(exc))
