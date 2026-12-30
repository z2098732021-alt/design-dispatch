"""Extract reviewable evidence and compare normalized architectural briefs."""
from pathlib import Path
import argparse
import hashlib
import json
import math
import re
import tempfile
import zipfile
import posixpath
from xml.etree import ElementTree as ET

MIB = 1024**2
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
X = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def docx(z, add, asset):
    def text(el):
        return ''.join(t.text or '' for t in el.iter(W + 't'))

    names = ['word/document.xml'] + sorted(n for n in z.namelist() if
        re.fullmatch(r'word/(?:(?:header|footer)\d*|footnotes|endnotes|comments)\.xml', n))
    used = {}
    for name in names:
        root = ET.fromstring(z.read(name))
        body = root.find(W + 'body') if name == names[0] else root
        rels = 'word/_rels/' + Path(name).name + '.rels'
        targets = {}
        if rels in z.namelist():
            for rel in ET.fromstring(z.read(rels)):
                if rel.get('TargetMode') != 'External':
                    targets[rel.get('Id')] = posixpath.normpath(
                        posixpath.join('word', rel.get('Target', ''))).lstrip('/')
        for i, el in enumerate(body, 1):
            prefix = '' if name == names[0] else name + ' '
            loc = prefix + f'block {i}'
            if el.tag == W+'tbl':
                for j, row in enumerate(el.findall(W+'tr'), 1):
                    add(f'{loc} row {j}', ' | '.join(text(c) for c in row.findall(W+'tc')))
            elif el.tag in [W+s for s in ('footnote','endnote','comment')]:
                if el.get(W+'type') not in ('separator','continuationSeparator'):
                    add(loc + ' id=' + el.get(W+'id','?'), '\n'.join(text(p) for p in el.iter(W+'p')))
            elif el.tag in [W+'p', W+'sdt']:
                add(loc, text(el))
            for node in el.iter():
                key = node.get(R+'embed') or node.get(R+'id')
                if key and key in targets:
                    used.setdefault(targets[key], []).append(loc)
    for i, name in enumerate(sorted(z.namelist()), 1):
        if not re.fullmatch(r'word/media/[^/\\]+', name):
            continue
        ext = Path(name).suffix.lower()
        if ext not in ('.jpg','.jpeg','.png','.webp','.gif','.tif','.tiff','.bmp','.wmf','.emf'):
            ext = '.bin'
        if z.getinfo(name).file_size > 32*MIB:
            raise ValueError('单份 DOCX 媒体超过 32 MiB')
        asset(f'media-{i:04d}{ext}', z.read(name), name, used.get(name, []))


def xlsx(z, add, out):
    def rich(node):
        return ''.join(t.text or '' for t in node.iter(X+'t'))
    strings = [rich(s) for s in ET.fromstring(z.read('xl/sharedStrings.xml'))] if 'xl/sharedStrings.xml' in z.namelist() else []
    rels = {r.get('Id'):posixpath.normpath(posixpath.join('xl', r.get('Target',''))).lstrip('/')
            for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels')) if r.get('TargetMode') != 'External'}
    out['sheets'] = []
    for sheet in ET.fromstring(z.read('xl/workbook.xml')).iter(X+'sheet'):
        name = sheet.get('name')
        src = rels.get(sheet.get(R+'id'), '')
        if not src.startswith('xl/worksheets/'):
            out['warnings'].append('未读取工作表 '+name)
            continue
        root = ET.fromstring(z.read(src))
        merges = [el.get('ref') for el in root.iter(X+'mergeCell')]
        out['sheets'].append(dict(name=name, state=sheet.get('state','visible'), merged=merges))
        for cell in root.iter(X+'c'):
            v = cell.findtext(X+'v')
            kind = cell.get('t','n')
            if kind=='inlineStr':
                v = rich(cell)
            if kind=='s' and v is not None:
                index = int(v)
                if not 0 <= index < len(strings):
                    raise ValueError('共享字符串索引异常')
                v = strings[index]
            formula = cell.find(X+'f')
            if v is None and formula is None:
                continue
            expr = None if formula is None else '='+(formula.text or '[共享或数组公式，回看原表]')
            add(name+'!'+cell.get('r','?'), expr or v, cell_type=kind, value=v, formula=expr)
    out['warnings'].append('保留表内原始值和公式，不重算。日期、百分比、共享公式及缓存值需回看原表。')


def dxf(p, add, out):
    import ezdxf
    doc = ezdxf.readfile(str(p))
    out['insunits'] = int(doc.header.get('$INSUNITS',0))
    out['layers'] = [layer.dxf.name for layer in doc.layers]
    for obj in doc.modelspace():
        kind = obj.dxftype()
        loc = f'{obj.dxf.layer} / {kind} / {obj.dxf.handle}'
        if kind in ('TEXT','MTEXT'):
            add(loc, obj.plain_text())
        elif kind == 'DIMENSION':
            add(loc, str(obj.dxf.get('text','<>')), measurement=obj.get_measurement())
        elif kind == 'LWPOLYLINE' and obj.closed:
            row = dict(points=[list(pt) for pt in obj.get_points('xyb')])
            if not obj.has_arc and tuple(obj.dxf.extrusion) == (0,0,1):
                pts = row['points']
                row['drawing_units_squared'] = abs(math.fsum(
                    (x-pts[0][0])*(b-pts[0][1])-(y-pts[0][1])*(a-pts[0][0])
                    for (x,y,_),(a,b,_) in zip(pts,pts[1:]+pts[:1])))/2
            add(loc,'闭合多段线候选',**row)
    out['warnings'].append('仅读模型空间顶层对象。核实单位、红线归属、自交和块内信息。含弧或非默认法向的多段线不估算面积。')


def extract(p, output, render_pages=False):
    with p.open('rb') as stream:
        sha = hashlib.sha256()
        for buf in iter(lambda:stream.read(MIB), b''):
            sha.update(buf)
    out = dict(file=p.name, sha256=sha.hexdigest(), blocks=[], images=[], warnings=[])
    folder = output.with_name(output.stem+'.assets')
    def add(loc, text, **extra):
        text = text.strip()
        out['blocks'].append(dict(locator=loc,text=text,review=len(text)<20,**extra))
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        work = Path(temp) / 'assets'
        total = 0
        def asset(name, data, locator, refs):
            nonlocal total
            total += len(data)
            if total > 256*MIB:
                raise ValueError('图片合计超出 256 MiB，请分段处理')
            work.mkdir(exist_ok=True)
            with (work/name).open('xb') as file:
                file.write(data)
            out['images'].append(dict(file=folder.name+'/'+name, locator=locator, references=refs,
                                      sha256=hashlib.sha256(data).hexdigest(), reviewed=False))
        ext = p.suffix.lower()
        if render_pages and ext!='.pdf':
            raise ValueError('--render-pages 仅支持 PDF')
        if ext=='.pdf':
            import pymupdf
            with pymupdf.open(p) as doc:
                for i,page in enumerate(doc,1):
                    loc = f'PDF p.{i}'
                    add(loc,page.get_text())
                    if render_pages and out['blocks'][-1]['review']:
                        scale=min(1.6,2400/max(page.rect.width,page.rect.height))
                        pix=page.get_pixmap(matrix=pymupdf.Matrix(scale,scale),alpha=False)
                        asset(f'page-{i:04d}.png', pix.tobytes('png'), loc, [loc])
        elif ext in ('.docx','.xlsx'):
            with zipfile.ZipFile(p) as z:
                entries=z.infolist()
                if (len(entries)>10000 or len(z.namelist())!=len(set(z.namelist())) or
                    sum(info.file_size for info in entries)>256*MIB or any(info.file_size>64*MIB for info in entries)):
                    raise ValueError('压缩包存在重复条目或超出读取上限')
                if ext=='.docx':
                    docx(z,add,asset)
                else:
                    xlsx(z,add,out)
        elif ext=='.dxf':
            dxf(p,add,out)
        elif ext in ('.md','.txt'):
            for i,s in enumerate(p.read_text(encoding='utf-8-sig').splitlines(),1):
                add('line '+str(i),s)
        else:
            raise ValueError('支持 DOCX、PDF、XLSX、DXF、TXT 或 MD')
        if work.exists():
            if folder.exists() or folder.is_symlink():
                raise ValueError('图片目录已存在，请指定新输出名')
            work.rename(folder)
    return out


def facts(p):
    d=json.loads(p.read_text(encoding='utf-8-sig'))
    rows={}
    for f in d['facts']:
        k=f['id']
        if not k or k in rows or f['kind'] not in ('fact','assumption','inference','unknown'):raise ValueError(k)
        if f['kind']=='fact' and not (f.get('source') and f.get('locator')):raise ValueError('证据缺失 '+k)
        if f['kind']=='unknown' and f['value'] is not None:raise ValueError('未知项须用 null')
        if type(f['value']) in (float,int) and (not math.isfinite(f['value']) or not f.get('unit')):raise ValueError('检查单位和数值 '+k)
        rows[k]=f
    return rows
def compare(a,b):
    result={'changes':[]}
    for k in sorted(a.keys()|b.keys()):
        if a.get(k)==b.get(k):continue
        tag='added' if k not in a else 'removed' if k not in b else 'modified'
        if tag=='modified' and all(a[k].get(s)==b[k].get(s) for s in ('kind','value','unit','scope','op')):
            tag='metadata'
        result['changes'].append(dict(id=k,status=tag,before=a.get(k),after=b.get(k)))
    return result

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('mode',choices=['extract','validate','diff'])
    ap.add_argument('source',type=Path)
    ap.add_argument('revision',nargs='?',type=Path)
    ap.add_argument('-o',type=Path,required=True)
    ap.add_argument('--render-pages',action='store_true',help='Export low-text PDF pages as PNG')
    a=ap.parse_args()
    if (a.mode=='diff') != bool(a.revision):
        ap.error('仅 diff 需要两个输入文件')
    if a.render_pages and a.mode!='extract':
        ap.error('--render-pages 仅用于 extract')
    try:
        if a.o.exists() or a.o.is_symlink():
            raise ValueError('输出文件已存在，请另选文件名')
        if a.mode=='extract':
            data=extract(a.source,a.o,a.render_pages)
        elif a.mode=='diff':
            data=compare(facts(a.source),facts(a.revision))
        else:
            data={'validated':len(facts(a.source))}
        with a.o.open('x',encoding='utf8') as f:
            json.dump(data,f,ensure_ascii=False,indent=2,allow_nan=False)
    except (ValueError, OSError, KeyError, TypeError, ImportError, ET.ParseError, zipfile.BadZipFile, RuntimeError) as exc:
        ap.error(str(exc))
