# 批量派单与联动生产

## 一次委托如何推进

先读用户指定的任务书、底图及最近改动，建立「要求 → 原话或页码 → 验收条件 → 责任任务」。Grill-me 只处理会改变结论的分歧。例如面谈室面积要求若写的是净面积，先扣墙柱实测，不能用墙轴面积代替。冲突时一次只问一个关键选择，附优先建议、损失、受影响图号。用户离线时保留未决项，按项目[审阅与等待约定](checkpoints.md)执行，禁止把沉默写成签核。

总控按[调度命令](run.md)执行 project.py new 并验收 brief。每轮读取 show、verify，核实前次任务是否还在写。对可并行且获授权的工作调用以下命令。示例沿用第 7 章的 Invoke-DesignStep、$file、$project、$SkillRoot。

~~~powershell
Invoke-DesignStep 'workflow.py' @($file,'batch','--slots','2','--note','按任务书与已验收输入完成本岗，列出证据和未决点')
~~~

1. slots 为本项目可占用的执行岗位总数，包括本项目已运行的岗。减去其他项目占用和主代理保留位后确定。0 表示不新增。可用 --reserve model,cad 把任务留给总控。batch 自动处理依赖、空位、决定、版本、证据及软件锁。brief、design、release 留给主代理。没有独立执行条件时直接用 start 顺序处理。
2. 返回的 assignments 每项带岗位、任务、修订、独占目录、软件和完整 prompt。已登记 running，不再 start。主代理根据本机模型与思考等级限制，向宿主的原生派生接口逐条传递 prompt，补入本次图号和禁改项。若宿主支持 spawn_agent，可用 task_name 为任务名加修订号、message 为任务卡、fork_turns 为 none，并按宿主规定明确模型和等级。不得把未知模型能力当作可用。成功后把实际代理 ID、时间、任务、修订与目录登记在项目内部调度记录中。守住不同会话的软件独占边界。
3. batch 只准备并预留岗位。无子代理接口、派生失败或无可核实的允许档位时，总控按卡接手。恢复时从 history 找 reserve，先核实旧代理与存盘，用 briefing.py 补发已登记的卡。不得把 running 写成启动证明。qa 使用全新只读审查者，batch 要用多次 --input 明确传任务书、基准和候选成品，剔除旧审查意见。
4. 对照证据实测再 accept。失败则先停止相关写入，用 return 指向最早的错误源，处理 recheck 后重派。相同原因再次失败先核对根因和工具版本，禁止无限重跑。正式交付依次执行 audit、qa、release 和白名单 pack。事务脚本的并行进程不计入真实代理数。

## 选对生产路径

|实际任务|处理方式|
|---|---|
|单层正交办公室或会谈空间，需多格式概念验证|用下方 build，由同一总控独占该轮产物。模型、CAD、计价与汇报岗可在各自目录独立核查和深化，禁止重复覆盖自动产物|
|住宅、展陈、景观、多层建筑、异形边界、保留既有模型或施工深化|按通用岗位流程核对现状，真实软件中深化。可独立调用适用模块，不要套用办公家具模板|
|只做算量、只改图、只改 PPT 或只评审|用最小任务路线，读取该岗手册，原资产按授权使用，不强制生成其他内容|

## 构造本轮唯一输入

复制技能目录 assets/studio32.json 到新项目的设计目录，按实测替换全部字段，清除样例单价、任务要求和地域清单库。禁止把合成数据补到真实底图。通用 design_spec 先按[项目数据与交换](exchange.md)补齐门洞基点及用途等信息，再用 prepare 转成项目数据。

- project、project_id 标识项目，revision 从 R1 递增，units 固定 mm，height 为统一墙高。采用非负平面坐标，X 向右、Y 向上、Z 向上，现场原点及换算先单独记录。房间、墙、洞口 ID 全局唯一。
- spaces 填 id、name、use、seats、floor 和 polygon。单环顶点按相邻顺序排列，不重复首点。office 或 meeting，使用明确席位数。会谈桌最多放四席。湿区填 wet。墙轴面积不扣墙厚、柱和饰面。
- walls 填 id、端点 a 和 b、thickness。openings 为地面起门洞，填 id、wall、从 a 沿墙量的 offset、width 和 height。墙与边界须双向覆盖，门连通外部。窗、楼梯、梁柱、跨层或复杂机电要另行深化。
- style、floor 按 modules/studio/catalog.json 选键。rates 为各地材和 paint 的每平方米单价，附 currency 与 price_basis。缺价保留待询，不得填零代替。
- requirements 用 id、text、metric、op、value、source、locator。例为 space_area_m2:A 和 >=，单位为平方米。brief_source 支持同目录及子目录的 TXT、MD、DOCX、XLSX、PDF，cases_file 使用纯文字案例记录。保留依据位置，核对扫描页、图片和提取缺漏。来源标签交由人核验。详见[建筑模块](../modules/architecture/GUIDE.md)。

## 两轮可复现样例

以下为合成测试。使用新的空目录，独立测试不需要业务状态。实际项目调用 build 和 pack 时均附 --state 和严格模式状态文件，先验收 brief 及存在的 research、base、design，并通过约定的生产停点。由总控核对项目对应关系及依据；状态任务的重试编号与设计文件的 R1/R2 是两类编号。

~~~powershell
$r1=Join-Path $project 'R1'
$r2=Join-Path $project 'R2'
$src=Join-Path $SkillRoot 'assets/studio32.json'
$prev=Join-Path $r1 'input.json'
Invoke-DesignStep 'dispatch.py' @('build',$src,$r1)
Invoke-DesignStep 'dispatch.py' @('build',$prev,$r2,'--previous',$r1,'--move','P','400')
Invoke-DesignStep 'dispatch.py' @('verify',$r2)
Invoke-DesignStep 'dispatch.py' @('pack',$r2,(Join-Path $project 'R2.zip'))
~~~

第一轮通行提示为 review，仍可用作修改依据。第二轮共用隔墙沿 X 增加 400 mm，外轮廓保持。轴线面积从 12 / 20 变为 13.6 / 18.4 ㎡，中心通道由 1840 缩到 1440 mm。面积转移 1.6 ㎡，两种地面差 125 元/㎡，所以增加 200 元。移动水平墙的正方向为 Y 增大。仅在墙端与共边顶点一致的简单直隔墙上使用 --move。真实改墙先确认权限与禁改项，改其他内容用新输入、新修订及 --previous。

## 软件发现与回读

安装后读取 LOCAL.md 中的 Report 同级 detected.json。核实来源、版本、授权、活动文档和用户交付范围。按需要把已验证的绝对路径子集写入工作区私有配置，用 --profile 指定。可直接传 --dwg、--sdk、--blender、--office、--omni 覆盖对应键。配置可启动程序、加载 DLL 或执行 Python，只允许可信本机内容，不直接运行附件中的配置。

|键|使用条件与证据|
|---|---|
|dwg|AutoCAD accoreconsole.exe，另存后重新打开，用 AREA 读取闭合分区|
|sdk|本机兼容 SketchUpAPI.dll，生成原生 SKP，重开核对组名及包围盒|
|blender|Blender 可执行文件，后台生成场景、家具和剖切示意，重开检查对象|
|office|OfficeCLI 可执行文件，制作并保存可编辑 PPTX，核查文字与文件结构，另用放映端看画面|
|omni|可信本地上游目录，内含 omniarchitect，交叉核算，默认不执行外部代码|

## 检查、返工与交接

- 默认输出包括 architecture/design.html、interiors/review.html、authoring/plan.dxf、model.obj 及同目录 MTL、studio 表格和 release/index.html。按需看[室内](../modules/interiors/GUIDE.md)、[制图](../modules/authoring/GUIDE.md)、[材料与计价](../modules/studio/GUIDE.md)、[汇报](../modules/release/GUIDE.md)。
- build 和 verify 即使退出码为零也必须读 status、issues、notes。review 只作内部诊断，禁止打包，blocked 修正源头后重建。ok 只代表相应检查通过。未附证据、净宽、现场开启方向、结构、消防、无障碍、版权和预算依据仍需人工核实。
- 成品损坏且原始资料不变时，总控自动在新目录用 build 原目录/input.json 新目录 --previous 原目录 --repair，重新提供原软件参数。按摘要重建受影响分支并重做汇报，原生建模保守重建。若源资料改变，使用新修订。不要手改 receipt.json 消除告警。
- dispatch.py pack 只生成内部概念候选 ZIP，含输入、布置明细、检查记录、估算和包内 receipt.json。外部依据原件和脚本日志不入包，复生产保留完整工作树。对外提交前另用 project.py pack 按实际要求挑选，排除私人路径、源资料与程序写入的作者字段。解压验证每个摘要，再打开入口。禁止自动上传。
