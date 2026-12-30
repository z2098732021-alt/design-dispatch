# 总控执行手册

脚本由主代理运行，用户只需给目标和材料。命令示例采用 PowerShell 7，其他平台按参数数组直接调用 Python 3.11+，UTF-8。安装位置变动时用实际技能路径。下列为独立调用示例，按状态择用，切勿整页照跑。入口在 [SKILL.md](../SKILL.md)。

## 一、工作环境与路线

~~~powershell
$ErrorActionPreference='Stop'
$env:PYTHONUTF8='1'
$env:PYTHONDONTWRITEBYTECODE='1'
$s=Join-Path $SkillRoot 'scripts'  # SkillRoot 与 PythonExe 见 LOCAL.md
# 先设置 $project 为当前任务的绝对目录
$file=Join-Path $project '.workflow/design.json'
function Invoke-DesignStep {
    param([string]$Program, [string[]]$Arguments)
    & $PythonExe -B -X utf8 (Join-Path $s $Program) @Arguments
    if ($LASTEXITCODE -ne 0) { throw "检查 $Program 输出，勿登记通过" }
}
Invoke-DesignStep 'audit.py' @('--doctor')
~~~

变量 $project 先设为用户授权的工作目录绝对路径。doctor 只发现命令与 Python 模块，不能判断许可证、MCP 连接、GUI 状态。按需检查真实软件。几何比对需 jsonschema 与内置单环多边形检查或 shapely，计价契约需 jsonschema，PDF 需 pypdfium2 或 PyMuPDF，媒体需 ffprobe，完整解码另需 ffmpeg。缺包时优先使用项目虚拟环境与随包 requirements.txt。PPT 最终制作、组装、保存用 OfficeCLI。AutoCAD、SketchUp、斯维尔、Blender 由已有可用接口操作。先查活动文件与可用版本，再做最小读写验证。不能因缺少命令行别名就判定软件未安装。

|路线|实际制作节点|
|---|---|
|full-studio|调研和底图并行，设计后模型与 CAD 并行，再造价和汇报|
|cad-detailing|底图、设计做法、CAD|
|cost-estimation|图量盘点、计价|
|research-deck|调研、概念、汇报|
|model-only|底图、方案、模型|
|presentation|已有资料汇报改版|
|review|只读审查，仅在临时目录或上下文记录|
|--only base,design,model,cad,deck|混合任务例，省略计价|

所有路线含 brief、qa、release。--only 后是一个逗号分隔的参数，覆盖 --route。缺省节点的前提由主代理在 brief 验证。无预算就省略 cost，已有定稿只改页序用 presentation。研究只读时不在原项目新建文件。需要静态成果时不自动加入影片。

- 新项目调用 project.py new 项目绝对路径 --route 路线 --note 范围。仅新建空白工程，自动启用严格模式，预置约定目录、状态、CSV 表及空清单。
- 已有项目先看原有状态、修订、活动代理及实际文件。使用 workflow.py 状态路径 show 和 verify。原 Orca state.json 只读，禁止混用。若无本技能状态，在独立 .workflow 子目录用 workflow.py 状态路径 init --strict --only 节点 --note 范围，并复制 assets 中需要的表。旧版不强制证据，verify 将列出 untracked，打包前补验相关任务。
- 调研可与底图并行。方案确认后可并行模型与 CAD。等待上游时先定讲解结构，工程量变化后再放入最终价。只读执行者不与写入者争同一软件会话。脚本锁只在本状态表有效。运行跨项目任务先查实机软件，避免同时切换活动图。

## 二、状态和派工

新全案先读[审阅约定与换机](checkpoints.md)。完整路线默认先提出平面、代表性视图两处停点。等待策略须获明确确认。show 中查看 agreement、waiting_reviews 和 local_recheck。

下列动作接在 python 脚本路径/workflow.py 状态路径 后。所有变更都要 --note。show 返回 ready、running、waiting、recheck、decisions 和修订号。主代理为唯一写入者，控制表写入时使用系统锁，异常退出后空的 .lock 文件可保留。

|动作|参数与依据|
|---|---|
|record design|--source user 或 evidence，登记已明确的决定并注明原话或图号，避免重复提问|
|ask design|--note 问题 --recommend 推荐及依据 --impact 影响。一次只登记一问，另由总控实际发问|
|resolve design|--id 问题编号 --source user 或 evidence --note 回复原意及验收动作。obsolete 仅用于有依据确认问题已不适用，严禁代替必需授权|
|start cad|先检查 ready，再登记负责人、写入范围、预期版本。running 仅表示登记，需另行派发|
|accept cad|--rev 当前修订号 --evidence 文件路径 --note 读回结果。证据可重复指定，使用不可变文件快照，禁止登记后直接覆盖|
|return cad|先停止冲突写入，再指出起因、复现证据、修复目标。依赖节点一起失效，独立分支保留|
|recheck cad|--id 旧决定编号 --source evidence 或 user --note 复核依据。若旧决定已失效用 obsolete 后重新登记新决定|
|verify|核对已验收文件的 SHA-256 与当前内容，发现变化退出码非零。先找责任源头再定向退回|
|show|只读状态，恢复后核对历史、代理是否存活、真实存盘和修订号。不要重复派单|

ask 发生在运行中时由主代理叫停相关写入，脚本阻止该任务验收，无法直接停止外部进程。若已验收再改，先 return。仍有待答问题时只做独立工作，必要时保留问题等待用户。签核只能依据用户明确答复。证据文件使用固定版本，不把持续变化的总表当作先前成果。退回后需要重查的决定继续阻止对应派单。

派工命令为 briefing.py 状态路径 任务名 --goal 目标 --output 独占目录 --limit 禁改项 --input 附件路径。--input 与 --extra 参考手册可重复。脚本生成文字，总控读后补足具体图号、时间和空间边界，再实际调用原生子代理。qa 只显式传入任务书、有效依据和候选成品，避免将旧结论带给复核者。能力或权限不足时主代理按同卡执行，不能把自检记作独审。

## 三、质检与发布

在 .workflow/audit.json 中按实际范围列应交文件，路径相对该 JSON，或使用绝对路径。没有的字段删去。示例值只是演示。

~~~json
{
  "design": "../02_design/design_spec.json",
  "areas": "../04_cad/area_takeoff.csv",
  "tolerance_m2": 0.01,
  "files": [
    {"path":"../06_presentation/答辩.pptx","pages":20,"offline":true,"video_pages":18,"videos":18},
    {"path":"../04_cad/图册.pdf","mm":[420,297],"pages":8},
    {"path":"../06_presentation/连播.mp4","width":1920,"height":1080,"fps":60,"decode":true}
  ]
}
~~~

- design 读取随包设计契约，检查毫米多边形、面积、材料、墙体、门窗与家具引用。areas 接 UTF-8 CSV，默认按「编号」「闭合面积㎡」匹配，可设 id_column 与 area_column。必须同一修订、同一面积口径，不能把功能分区当作扣柱净面积。
- 计价可另附 boq 指向清单 JSON。默认 require_readback 为 true，检查文件中声明的反查状态、条数、缺项和差异。仅计划阶段可显式设为 false。计价程序实况由总控另验。不同原始格式不要硬套例表。
- files 中可写 sha256 锁定指定输入。PDF 缩略渲染、图幅和页数，PPTX 检查页序、关系、实际嵌入视频及外链，视频检查平均帧率与选做解码，DWG/SKP 检查文件头，其他格式仅查非空和摘要。不能据此宣称软件已打开、设计合规或实现了真实 60 帧运动。
- 运行 audit.py 验收清单路径，非零先查 issues。逐条履行 manual，独立质检后再由总控重开。只有书面建议时检查回复内容与证据即可，无需制造额外产物。
- 需要 ZIP 才填写 .workflow/release.json。以 [{"path":"../04_cad/图册.pdf","name":"图纸/图册.pdf"}] 的格式列出全部交付文件，和 files 一一对应。内部校验的设计或计价输入只放顶层，不放 files。验收 qa 时使用多次 --evidence，包含 audit.json、release.json、全部交付文件、必要依据和复核记录。start release 后使用 project.py pack 项目路径 --out 全新压缩包绝对路径。工具复验清单、文件摘要和包内校验，禁止覆盖或夹带控制目录文件。输出是候选包，解压至另一目录再重开，验收 release 登记该包。普通文件交付不强制打包。
- 只在项目现场确实走通后才声明成功，外部提交需另有明确授权。软件读回、视觉检查、完整放映、实体试印分开报告。
严格状态下，成批派工优先用[联动生产](pipeline.md)中的 batch，已分配任务跳过 start。遇到退回或新问题先查 show，再决定下一批。
