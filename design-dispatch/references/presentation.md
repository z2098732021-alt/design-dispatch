# 表现与汇报

## 先确定必交文件

在已确认的项目输入中把约定的相对路径写进 `required_outputs`。只写本次确实委托的文件，未知路径需要另行安排制作与复核。跨修订不得自行缩减范围。已声明必交时，缺少工具、缺少对应参数、文件为空或未加入候选 ZIP 都会阻止交付。

~~~json
{"required_outputs":["authoring/plan.dwg","technical/details.dwg","authoring/model.skp","exchange/project.ifc","release/studio.blend","release/interior.png","release/presentation.pptx"]}
~~~

| 成果 | 可声明的路径 | 依赖 |
|---|---|---|
| 通用图模 | authoring/plan.dxf、authoring/model.obj、exchange/project.dxf、exchange/project.ifc、technical/details.dxf | 核心 |
| 复核 | exchange/areas.json、studio/takeoff.json、studio/quantities.csv、studio/estimate.json、technical/walls.html、release/index.html | 核心 |
| 原生图模 | authoring/plan.dwg、authoring/model.skp、technical/details.dwg | 分别需 AutoCAD、SketchUp API、AutoCAD 加 --native-details |
| 剖轴测 | release/studio.blend、release/axon.png | Blender |
| 室内视角 | release/interior.blend、release/interior.png | Blender 加 --perspective |
| 汇报 | release/presentation.pptx | OfficeCLI |

## 生产和复验

沿用[联动生产](pipeline.md)的工作区、证据与审阅约定。下例在技能目录使用已复核的工具清单。指定的路径均为示例。绑定项目另传 `--state`。按指定的审阅节点等待答复。无原生工具的委托仍可生成核心图纸和离线网页。

~~~text
python scripts/dispatch.py build plans/V1.json output/R1 --profile detected.json --native-details --perspective
python scripts/dispatch.py build output/R1/input.json output/R2 --previous output/R1 --move P 300 --profile detected.json --native-details --perspective
python scripts/dispatch.py verify output/R2
python scripts/dispatch.py pack output/R2 output/R2.zip
~~~

室内图从本次重开的剖轴测文件另存，恢复全高墙和柱。仅接受净空足够、墙高至少 2400 mm 的矩形房间以及带访谈桌的布置。无安全机位时中止。重开后按构件回读坐标、家具标识、相机和修订，核对场景及图像摘要。效果图的吊灯、顶面、木饰板、画作与小物仅供氛围讨论。不得用作光学计算、声学证明、设备清单或采购数量。

最终 PPT 由 OfficeCLI 制作、组装与保存。审阅时逐页检查固定柱、门位、净面积和家具通路，再对照隔墙展开、材料及计价依据。未确认柱清单时用上限或待核标注。核验按实际播放顺序回读每页修订、价格、净面积、隔墙量和图像关系，逐一对照原始 PNG。另在目标放映机上检查字体、可读性与播放。输出为可编辑的课程方案，施工、消防、无障碍、完整预算与专业签章需另行验证。
