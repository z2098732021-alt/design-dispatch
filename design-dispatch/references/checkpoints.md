# 约定停点与局部改稿

先核对任务书、原图和已确认决定。常规改字或标注直接修正并复验。不同岗位报告同一个矛盾，总控用同一个构件号、同一条约束合并，查清后仍需用户做取舍才提问。岗位不得单独访谈。所有命令均由总控执行。

## 一次约定

完整项目用 `project.py new 目录 --note 范围`。默认提议审阅 design 平面及 model 代表性视图，等待时仅继续独立工作。按需要调整，用户可简短确认或更改。

> 建议在平面和代表性效果图完成后各看一次。等待时继续核对独立资料，建模和批量出图分别等对应节点通过。这样安排可以吗？

后续命令均接在 `workflow.py .workflow/design.json` 之后。以 show 返回的实际编号替换示例。已说明约定的新项目直接传 `--stops design --wait independent --source user` 并在 --note 中保留用户原意。已有状态用 show 验证，沿用有效约定。非全案可按需 propose，清晰小改不强制新增停点。无停点明确用 none。

~~~text
agree --id 1 --source user --note "同意两次审阅，等待时继续独立工作"
start design --note "依据已验收的底图推敲方案"
preview design --rev 0 --evidence plan.pdf --evidence input.json --note "请审阅布局及通道取舍"
approve design --id 1 --rev 0 --source user --note "同意本版平面"
accept design --rev 0 --evidence input.json --evidence checked.csv --note "复验面积、门位、通道和锁定项"
~~~

approve 只登记用户对指定修订和预览的答复。审阅后仍要复验并 accept。用户退回时改用 reject，参数同 approve。预览内容发生改变先 return，关联任务与旧审阅随修订失效。问询可用 `ask design --issue P-access --kind constraint --recommend 建议 --impact 影响 --note 问题`。同一未决问题追加报告不重复发问。授权与审阅不得用推断答复。

|策略|等待时允许的工作|
|---|---|
|pause|停止正式派单和验收，处理待答问题|
|independent|只做依赖已足且与待答项无关的任务|
|trial|增加低成本试做。用 trial 任务名 --note 范围 取得隔离目录，试做件不能直接交付或验收|

正在运行的外部软件由总控负责叫停。任务卡的修订与输出目录须匹配。正式联动 build 在所有约定的生产停点复验后执行，审阅预览先用单岗工具制作。若 design 是停点，同一份设计 JSON 须列入预览及复验证据。生产、维修和打包使用同一份 --state，项目内自动发现。候选包还要求 qa 已验收且 release 运行中。请勿把独立示例当成已审项目。

## 变更与交接

`scripts/change.py 测量.json` 比较既有读数。最小示例见下。面积用平方米，长度用毫米。checked 只在相邻几何、通行和禁改项核对后填写。缺失扣减时输出上限。直边平移试算未计新增相交，须以改后实测为准。脚本不修改图纸，也不替用户授权。

~~~json
{"kind":"wall","target_m2":15,"basis":"net","inside_m2":14.4,"deductions_m2":0.25,"complete":true,
 "affected":["plan","model"],"unchanged":["finishes"],
 "edges":[{"id":"P","length_mm":4000,"move_mm":300,"authorized":true,"locked":false,
 "checked":true,"clear_mm":1550,"min_clear_mm":1350}]}
~~~

这里净宽将从 1550 降至 1250，低于约定 100 mm。总控先核对能否改用其他边界，保留无关材料决定。硬性要求发生冲突时禁止继续正式生产。

换机后先 show，再 `relocate --note 迁入依据`。按相对路径和摘要复核文件，外部缺失证据或原机运行中任务及其下游退回。保留可复核的已确认决定。重新核查工具、写权限与许可证，执行 `local-check --source evidence --note 实际核对结果` 后再派工。即使路径相同，换机也要主动执行这两步。历史中的旧绝对路径只作审计。
