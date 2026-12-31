import re, markdown, posixpath
from pathlib import Path
from bs4 import BeautifulSoup

root = Path(__file__).resolve().parents[1]
skill = root / "design-dispatch"
out = root / "Guide.html"
version = (root / "VERSION").read_text(encoding="utf8").strip()
chapters = [
    ("安装与开工", "references/overview.md"),
    ("需求对齐", "references/alignment.md"),
    ("八岗分工", "references/studio.md"),
    ("生产与交接", "references/production.md"),
    ("专业验收", "references/review.md"),
    ("完整示例", "references/example.md"),
    ("调度命令", "references/run.md"),
    ("验证记录", "references/validation.md"),
    ("技能指令", "SKILL.md"),
    ("设计流程", "references/course.md"),
    ("变更记录", "references/coordination.md"),
    ("项目底表", "references/forms.md"),
    ("三维汇报", "cinema/guide.md"),
    ("分镜设计", "cinema/references/direction.md"),
    ("相机制作", "cinema/references/production.md"),
    ("放映交付", "cinema/references/release.md"),
    ("媒体工具", "cinema/references/tools.md"),
]
chapters.extend(
    [("工具接入", "references/connectors.md"), ("迁移说明", "references/portable.md")]
)
chapters.extend(
    [
        ("联动生产", "references/pipeline.md"),
        ("同类项目", "references/integrations.md"),
        ("建筑分析", "modules/architecture/GUIDE.md"),
        ("室内比选", "modules/interiors/GUIDE.md"),
        ("制图与建模", "modules/authoring/GUIDE.md"),
        ("材料与计价", "modules/studio/GUIDE.md"),
        ("汇报与复验", "modules/release/GUIDE.md"),
    ]
)
chapters.append(("审阅与改稿", "references/checkpoints.md"))
chapters.append(("项目几何与交换","references/exchange.md"))
chapters.append(("从底图规划","references/planning.md"))
chapters.append(("方案比较与匿名评阅","references/concepts.md"))
chapters.append(("改稿与专业扩展","references/sync.md"))
chapters.append(("墙面展开与取价复核","references/detailing.md"))
chapters.append(("表现与汇报","references/presentation.md"))
chapters.append(("量测边界与改稿对照","references/intake.md"))
chapters.append(("交付包复验与换机","references/handoff.md"))
index = {p: f"#c{i:02d}" for i, (_, p) in enumerate(chapters, 1)}
nav = ""
body = ""
for i, (label, p) in enumerate(chapters, 1):
    if i in (1, 9, 13, 18, 20):
        nav += (
            "<strong>"
            + {
                1: "项目实务",
                9: "内部约定",
                13: "动画专项",
                18: "环境配置",
                20: "生产模块",
            }[i]
            + "</strong>"
        )
    nav += f'<a href="#c{i:02d}"><small>{i:02d}</small>{label}</a>'
    src = (skill / p).read_text(encoding="utf-8-sig")
    if i == 1:
        src = src.replace(
            "# 使用方式与设计依据",
            "# 把整个文件夹交给 Agent\n\n在能运行命令的本地 Agent 中打开解压后的目录，发送下面这句话。Windows x64 版可离线安装，Lite 版需 Python 3.11+ 与首次联网。\n\n> 请按根目录 AGENTS.md 自动配置本工作流，选择当前宿主，完成安装和端到端样例自检。保留我的全局设置，报告可用能力与尚缺的工具。\n\n安装后的 Studio 目录是工作区。入口在 .design-dispatch 下版本子目录内的 START.md，内含已装技能路径。软件授权、子代理和 MCP 接口由宿主提供。不要把个人工作区随原始包分发。\n\n## 第一个项目",
        )
    src = re.sub(r"\A---\n.*?\n---\n", "", src, flags=re.S)
    soup = BeautifulSoup(
        markdown.markdown(src, extensions=["tables", "fenced_code", "sane_lists"]),
        "html.parser",
    )
    for a in soup.select("a[href]"):
        h = a["href"]
        if h.startswith("http"):
            continue
        target = posixpath.normpath(posixpath.join(posixpath.dirname(p), h))
        if target in index:
            a["href"] = index[target]
        else:
            a.replace_with(a.get_text() + "（随包 " + target + "）")
    for table in soup.find_all("table"):
        table.wrap(soup.new_tag("div", attrs={"class": "grid"}))
    body += f'<section id="c{i:02d}"><em>CHAPTER &nbsp; {i:02d} &nbsp; / &nbsp; {label}</em>{soup}</section>'
page = (
    """<!doctype html><html lang="zh-CN"><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>环境设计工作流 · 生产手册</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f7f7f3;color:#182e32;font:16px/1.88 "Microsoft YaHei UI",sans-serif}main{max-width:1260px;display:grid;grid-template-columns:200px minmax(0,1fr);gap:64px;margin:auto;padding:36px 48px}nav{position:sticky;top:18px;align-self:start;max-height:95vh;overflow:auto;padding:16px 14px 32px 0}nav strong{display:block;color:#617373;font-size:12px;letter-spacing:2px;margin:16px 8px 6px}a{color:#146457;text-underline-offset:4px;overflow-wrap:anywhere}nav a{display:block;font-size:14px;padding:3px 10px;color:#203b40;text-decoration:none;border-left:2px solid #dde3df}nav a:hover,nav a.on{color:#006a5b;background:#e1eee9;border-color:#00806c}nav small{margin-right:15px;font-family:Consolas;color:#638682}article{min-width:0}header{padding:46px 40px 32px;color:#faf9ed;background:#0a3939;position:relative;overflow:hidden}header svg{position:absolute;top:0;right:-40px;width:46%;opacity:.73}header div{position:relative}header b{display:block;font-size:clamp(31px,4vw,53px);font-weight:600;letter-spacing:1px;line-height:1.3;margin:30px 0 14px}header span{font-size:12px;letter-spacing:2px;color:#b8ddd2}header p{font-size:15px;max-width:65%}header footer{margin-top:38px;border-top:1px solid #54807d;padding-top:15px;font-size:13px;font-weight:500;word-spacing:6px}section{padding:50px 0 40px;border-bottom:1px solid #aebfba;overflow-wrap:anywhere}em{color:#117260;font:600 12px/1.7 Consolas,sans-serif;letter-spacing:1px}h1{font-size:29px;line-height:1.48;margin:10px 0 26px}h2{font-size:21px;margin:34px 0 10px}h3{font-size:18px}li{margin:8px 0}ul,ol{padding-left:1.5em}blockquote{padding:12px 18px;margin:14px 0;background:#e9f0e9;border-left:3px solid #1a7e68}blockquote p{margin:0}blockquote p+p{border-top:1px solid #c6d9d0;padding-top:12px;margin-top:12px}.grid,pre{max-width:100%;overflow:auto}pre{padding:20px;background:#15383b;color:#f0fff5;font:14px/1.7 Consolas,monospace;white-space:pre-wrap;overflow-wrap:anywhere}code{font-family:Consolas,monospace}table{border-collapse:collapse;width:100%;line-height:1.65;font-size:14px;min-width:560px}td,th{padding:12px 13px;text-align:left;border-bottom:1px solid #d0dad4;vertical-align:top}td:first-child{font-weight:600;min-width:112px}th{background:#dae6df}tr:nth-child(even){background:#eef2ec}summary{display:none}
@media(max-width:880px){main{padding:14px 18px;display:block}nav{position:relative;top:0;padding:0;max-height:none;margin-bottom:14px}summary{display:block;cursor:pointer;padding:10px 0;font-weight:bold}header{padding:28px 22px 16px}header svg{opacity:.28;width:70%}header p{max-width:100%}header footer{margin-top:20px;font-size:12px;word-spacing:0}header b{font-size:30px}section{padding-top:32px}h1{font-size:24px}body{font-size:15px}}
@media print{nav{display:none}main{display:block;padding:0}body{background:white;font-size:11pt}section{break-before:page}tr,h1,h2{break-inside:avoid}h1,h2{break-after:avoid}.grid{overflow:visible}table{min-width:0}header,pre{color:#173132;background:white}}
</style>
<main><nav><details open><summary>目录 · """
    + str(len(chapters))
    + """ 章</summary>"""
    + nav
    + """</details></nav><article><header>
<svg viewBox="0 0 400 360" fill="none" stroke="#a8d7c8" stroke-width="1.2"><defs><g id="level"><path d="M30 124L218 36L373 106L183 198Z M30 124v7l153 74 190-92v-7M183 198v7M77 102l153 74M124 80l153 74M171 58l153 74M81 149l189-89M131 173l190-90"/><path d="M77 102v46l51 25v-46M128 127l94-44v46l-94 44M222 83l51 25v46M273 108l48-25v46l-48 25M183 198v46M30 124v46M373 106v46"/></g></defs><use href="#level" y="117"/><use href="#level" y="35"/><path stroke-dasharray="4 5" d="M30 6v345M183 74v285M373 0v328M218 4v228"/></svg>
<div><span>DESIGN DISPATCH　/　"""
    + version
    + """</span><b>环境设计工作流</b><p>开包配置 · 从任务书到交付<br>建筑 · 室内 · 展陈 · 景观</p><footer>需求对齐 → 方案推敲 → 图模协同 → 汇报与复验</footer></div></header>"""
    + body
    + """</article></main>
<script>const d=document.querySelector('details'),m=matchMedia('(max-width:880px)');function mode(){d.open=!m.matches}mode();m.addEventListener('change',mode);document.querySelectorAll('nav a').forEach(a=>a.onclick=mode);const io=new IntersectionObserver(es=>{for(const e of es)if(e.isIntersecting){document.querySelectorAll('nav a').forEach(a=>a.classList.toggle('on',a.hash==='#'+e.target.id))}},{rootMargin:'-5% 0% -80% 0%'});document.querySelectorAll('section').forEach(s=>io.observe(s))</script></html>"""
)
out.write_text(page, encoding="utf8", newline="\r\n")
