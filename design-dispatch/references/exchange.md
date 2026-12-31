# 项目数据、原图与交换

核心几何使用毫米和本地笛卡尔坐标，逐层计算。原始测绘、候选设计与已确认修订分别保存。先保留原件和摘要，再在新目录生成结果。文件时间不决定采用哪一版。

## 从底图开始

`scripts/exchange.py` 接收下列命令。运行时使用本项目安装的 Python 和独立输出目录，命令中的文件名是示例。

~~~text
exchange.py prepare survey.dxf base --config layers.json
exchange.py prepare design_spec.json proposal --config choices.json
exchange.py measure project.json --baseline base/project.json
exchange.py exchange project.json exchange-R2 --baseline base/project.json
exchange.py verify exchange-R2
exchange.py inspect exchange-R2/project.ifc
~~~

- DXF 的 layers.json 至少提供 project、project_id 和实测 height。例为 `{"project":"Study","project_id":"study","height":3200,"layer_map":{"shell":"OUTLINE","holes":"VOID","columns":"STRUCT","entrances":"ENTRY"}}`。原图无单位时须提供 unit_scale_to_mm。闭合直线多段线表示边界或柱，直线表示入口。未识别弧、块、图层、无标识实体和重复标识在 diagnostics 或 unresolved 中标出句柄及图层。未核实的对象不自动获得修改许可。
- 通用设计表按 design_spec.schema.json 验证。choices.json 为补充的开口原点、用途、席位与生产选择。例如 `{"opening_anchor":"center","spaces":{"A":{"use":"meeting","seats":4,"basis":"axis","floor":"oak"}}}`。originMm 标记洞口起点时填 start。多楼层须明确 levels 和各层标高。项目中的真实墙线、材料与原有家具优先，不能为出图套用样例。
- 生产数据延续 studio32.json。新增 levels 数组，逐层给出 id、elevation、height，空间、墙、柱和入口用 level 关联。shell 是坐标环，holes 是洞口环列表。columns 含 id 和 polygon，entrances 含 id、a、b。柱和入口自动列为固定项，其他禁改对象设 locked。--baseline 对比已留存的完整 project.json，禁止更改项目、坐标基准、层、外轮廓、柱、入口和锁定对象。应保留原始文件另行比对。
- prepare 仅生成数据、固定项清单和面积明细。exchange 写出与重开 project.dxf、project.ifc 及 mapping.json。项目内正式交换遵循[审阅约定](checkpoints.md)。用 --state 指定项目时，先用 prepare 形成供审阅的 project.json。mapping 记录一个业务对象对应的原生句柄和 IFC GlobalId 列表，门洞关联洞口实体及门实体。
- 只处理约定的数据子集。IFC4 导出楼层、等层高墙、落地门、柱和直线轮廓空间，包含空间内环。任意旋转实体、曲面、不等高墙、窗台和复杂连接须单独深化。DXF 的材料图层、XDATA、IFC 实体关系用于回读。两种格式未交换的属性分别列在 unmapped，核对后保留项目数据。原始图中已有的非几何信息不要直接丢弃。

## 面积口径

`basis` 取 axis、zone 或 inside。axis 以完整墙轴围合，墙厚向两侧各分一半，门槛按整条墙连续计界。zone 只是设计分区，须另附 inside 坐标环才能量到内壁。inside 表示边界本身就是内壁。finish_mm 为可选的均匀饰面内缩厚度。孔洞和结构柱按相交并集扣减，重叠部分只扣一次。柱清单核实后明确填 column_inventory_complete 为 true，否则仅输出 net_upper_m2，net_m2 为空。这里的扣柱面积不包含其他法规或特定计量规则认定。

任务要求可用 axis_area_m2:A、zone_area_m2:A、inside_area_m2:A 或 net_area_m2:A。原 space_area_m2:A 只用于轴线。要求写净面积却传轴线指标时返回 uncheckable。所有 review、unresolved、未交换字段和原生重开结果分别核查，几何自检不能替代审图。

原图为矩形且可定位墙面时，`scripts/section_area.py drawing.dxf map.json` 可按原生句柄独立取数。map 文件包含 zone 分区句柄、columns 柱句柄列表、height、inside_faces 的 west/south/east/north 四组墙实体句柄。确知分区边就是内壁的那一侧填 ["zone"]。可选 adjacent 是相邻分区句柄，返回的平均分区进深并非通行净宽。

## 断网首次安装

Lite 发行包附准备工具和固定依赖清单。准备机用 CPython 3.12 或 3.13。先核对发行包 SHA256，解压到新目录。在其根目录运行以下命令。缓存和输出都放在包外。fetch 从 python.org、PyPI、IfcOpenShell 上游和本仓库指定标签取得运行库、许可和专业扩展并逐项核对哈希。build 可以断网执行，拒绝错误缓存、混版或多余文件。

~~~text
python -B -X utf8 prepare_offline.py fetch --lock win64-lock.json --cache ../dd-cache
python -B -X utf8 prepare_offline.py build --lock win64-lock.json --cache ../dd-cache --source . --out ../dd-offline
~~~

把所得 ZIP 及 SHA256SUMS.txt 用于获授权的 Windows x64 环境，按 AGENTS.md 执行 check、plan、install。生成的本地介质内含完整核心与原始依赖许可记录。IfcOpenShell 原生库转发条件尚待逐项核清，请通过 Lite 和准备工具分发。安装器不会接管旧版个人配置。遇到已有修改时保留旧目录，另建工作区再迁入项目。云模型和商业程序仍需相应授权。
