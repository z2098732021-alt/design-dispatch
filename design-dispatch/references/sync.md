# 跨软件改稿

适用于已核实的单层正交室内项目。只编辑本流程签出的副本。原始底图、已确认项目与用户改稿分开保存。旧版未带标记的文件先按[几何交换](exchange.md)对照，缺少对应关系时禁止自动写入。只在获授权且来源可信的本地软件中打开文件。

## 启用扩展

DXF、IFC4 由核心完成。安装后用项目解释器执行以下命令。完整 Win64 包已含三个扩展的源文件。Lite 按需获取，示例为 SketchUp。将 skp 换成 dwg 或 blend 可获取其他适配器。扩展只包含本项目代码，商业软件和许可证由接收方提供。

~~~text
python scripts/extensions.py list --cache ../adapters
python scripts/extensions.py skp --cache ../adapters --online
~~~

核对实际安装位置。必要时在当前进程设置 DD_SKETCHUP_API、DD_ACCORE、DD_BLENDER，分别指向获准使用的 SketchUpAPI.dll、accoreconsole.exe、Blender 可执行文件。list 仅表示文件已发现，连接和原生重开另行记录。账号和工程不会随下载请求发送。扩展源限定本仓库指定标签，按 SHA256 验证后使用。换机重查软件、权限与缓存。CLI-Anything 可用于只读清点，本流程的受管写入使用带标记的适配器。不得同时让多个接口写同一文件。

## 一面隔墙的示例

从技能目录运行，以下相对路径仅为示例。每次给新的输出目录。先用[空间规划](planning.md)产生 Office/V1.json，确认相应的审阅约定。默认只签出 DXF 和 IFC，选配其他格式时使用 --formats dxf ifc dwg skp blend 并传 --cache。只指定已具备的软件。受管项目自动查找 .workflow/design.json，也可显式传 --state。正式签出与写回仍需满足项目审批和任务状态。

~~~text
python scripts/sync.py checkout Office/V1.json R1 --formats dxf ifc
python scripts/sync.py review R1 Comparison
python scripts/sync.py apply R1 Comparison R2 --allow P/move
~~~

1. 签出完成后再编辑 R1/edit.dxf 等工作副本。示例将 P 墙线及同墙门线沿 X 正向一起移动 300 mm，保持共边空间不变或同步移动。保留 base.json、index.json、各文件标记和原修订。不要编辑仅供汇报的渲染模型。SketchUp 移动整个墙组和门组，Blender 移动同编号所有墙片和关联门。门宽变动保持起点或中心。修改墙材料时保留身份标记。
2. 保存并关闭写入会话，再运行 review。系统对照已确认版本逐项测量。review.json 保存前后值、来源、净面积与每席通路长度。move 是移动方向的轴坐标，width 是宽度和起点偏移组成的数对。若原项目无布局，access 明示 unverified。只有批注或相机变化时返回 unchanged，保留副本，无需重新生成墙。
3. 有歧义、重复、丢失、硬约束冲突时保留原件，退出码 2，不写 proposal.json。两个来源分别移墙 300 和 200 mm 时，只就 P/move 的差异取得决定。若用户选择 DWG，使用下列方式保留旧的比较证据并生成新提案。选项必须来自实际冲突，禁止按时间覆盖。
4. 对照 proposal.json 和影响范围，若约定的平面审阅已受影响，退回相应任务，按约定重新审阅该文件。apply 的 --allow 仅列明确授权的全部改动，例如 P/move P/material DOOR-P/width。这个参数不构成用户批准。写回前复读来源、批准与提案，发现漂移则废弃临时结果。复核后在全新目录输出下一修订、原生重开记录与 revision.json。保留无关工作，新修订可继续比较。后续生产以新目录的 base.json 为准。

~~~text
python scripts/sync.py review R1 Resolved --previous Comparison --choose P/move=dwg --cache ../adapters
python scripts/sync.py apply R1 Resolved R2 --allow P/move --cache ../adapters
~~~

## 验收边界

- 仅自动合并一面直隔墙的垂直平移、墙材和关联落地门宽。占用柱、破坏硬性净面积或原家具通路时暂缓。分拆、斜墙、多墙、曲面、门平移、非矩形 SketchUp 柱和复杂变形需单独处理。文件标记用于核对来源，不能证明签发人身份。
- DWG 通过 AutoCAD Core Console 另存、重开，再经 DXF 读取实体与 XDATA。采用 ASCII 临时目录，目标可含中文。复核受支持的独立线、圆、弧、多段线、点和文字。遇到无法确认的无关图元或附加数据时停止。
- 原生 SKP 以稳定属性、组变换和面数据复验，换墙时重建对应门洞并检查其他组和相机方向。BLEND 读取网格、矩阵及分片身份，限制带修改器、父子关系等复杂对象。受管构件内的自定义细节、材质节点、SketchUp 场景和原生注释未做全面保真验证，应保留原件并单独复核。IFC4 保留原有 GlobalId、无关属性集和文档信息，不支持未知建筑产品。
- 参考环境为 AutoCAD 2026、SketchUp 2027 C API 和 Blender 5.3.1。开源仓库 tools/native 下的测试仅用于具备相关软件的独立验收。缺软件时核心可独立运行，列明相应的原生交付缺项。
