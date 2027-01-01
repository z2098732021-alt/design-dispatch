# Design Dispatch · 环境设计工作流

[![License](https://img.shields.io/badge/license-Apache%202.0-186554.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/z2098732021-alt/design-dispatch)](https://github.com/z2098732021-alt/design-dispatch/releases/latest)

An agent workflow for spatial design, versioned drawings, 3D models, estimates and presentation QA.

把任务书、底图和最近改动交给本地 Agent。总控先查证，合并需要你判断的关键取舍，安排调研、制图、建模与评审，按同一版空间数据检查成果。支持从中断位置继续，修改后只退回受影响的工作。

![Studio 32 · 单层办公空间联动示例](example/Studio32/release/axon.png)

## 快速使用

从 [Releases](https://github.com/z2098732021-alt/design-dispatch/releases/latest) 下载一个发行包。需要断网首次安装时，按[离线介质制作说明](design-dispatch/references/exchange.md)在联网准备机从 Lite 制作 Win64-Offline，内含隔离 Python 和依赖。Lite 或本仓库源码需要 Python 3.11+，首次安装需要联网获取二进制依赖。请用 SHA256SUMS.txt 核对下载文件。

在能运行本地命令的 Agent 中打开解压后的目录，发送以下指令。

> 读取根目录 AGENTS.md，按当前宿主自动配置 Design Dispatch。使用独立 Studio 工作区，完成安装和样例验收，报告实际可用的接口和缺项，保留我的全局设置。

安装后可直接开工。

> 使用 design-dispatch 处理这次环境设计任务。先确认底稿和已定事项，先约定审阅停点和等待方式，只问会改变结果的问题，按可用岗位自动分工，最后从交付目录复验。

[中文安装说明](先读我.txt) · [项目调度](design-dispatch/references/run.md) · [联动生产命令](design-dispatch/references/pipeline.md) · [集成取舍](design-dispatch/references/integrations.md) · [验收范围](design-dispatch/references/validation.md)

离线阅读请打开 Guide.html。示例入口为 example/Studio32/release/index.html，保留所在目录结构。

## 0.4.9 跨环境交付复验

[交付包复验与换机](design-dispatch/references/handoff.md) 直接复验候选 ZIP、重建核心几何并追溯上版。按本机工具重开原生图纸、模型与汇报，明确区分缺软件和核验通过。

## 0.4.8 实测边界与改稿算量

[量测边界与改稿对照](design-dispatch/references/intake.md) 保留室内可用边界、从墙面推导轴线，按指定墙位及门位比选。净地面、隔墙涂饰、逐席路线和费用变化可回查。

## 0.4.7 室内视角与交付核验

[表现与汇报](design-dispatch/references/presentation.md) 可从剖轴测场景复原全高室内视角，按同一修订生成 OfficeCLI 汇报、比较净面积并回读图片与清单。按委托声明的必交文件检查缺项。

## 0.4.6 构造与计量

[墙面展开与取价复核](design-dispatch/references/detailing.md) 生成墙体展开 DXF、分层剖面和逐洞口算量，选配 DWG 重开。单价缺少来源时保留缺项，复核清单、计算式和汇报总价。

## 0.4.5 跨软件改稿

[改稿与专业扩展](design-dispatch/references/sync.md) 以已确认版本比对 DXF、IFC 和可选的 DWG、SKP、BLEND 改动，复算隔墙、门、面积和通路。支持保留原件的局部更新和多来源冲突复核。

## 0.4.4 设计方案

[方案比较与匿名评阅](design-dispatch/references/concepts.md) 复核同一底图下的不同分区，生成同尺度平面、剖轴测、真实路线和灯位建议。另附庭院、展厅、商店的共用几何验例。

## 0.4.3 家具与空间规划

[从底图规划](design-dispatch/references/planning.md) 可比较已有布局、规则搜索与 CP-SAT。用[未分区样例](design-dispatch/assets/office-shell.json)生成两个房间、隔墙和门，复核入口至每一席的连续通路。当前自动分区限矩形单层、单入口和两个房间。

## 0.4.2 项目几何与交换

[测量与交换命令](design-dispatch/references/exchange.md) 可以读入 DXF 外壳、柱和入口，从通用设计表建立生产数据，独立复算分区、墙内和扣柱面积。新项目以毫米为单位，楼层和构件具有稳定编号。IFC4 和可编辑 DXF 输出后均重开，对照几何实体、洞口、材料和构件映射。

## 0.4.1 审阅和协作

[停点与改稿示例](design-dispatch/references/checkpoints.md) · [自动回归与版本记录](design-dispatch/references/validation.md)

新全案可一次约定平面、代表性视图等停点和等待方式。用户确认绑定具体预览和修订，复验后才进入下一步。常规标注直接修改。换机按相对路径和文件摘要恢复可核实的决定，重新检查本机权限和工具。

## 工作流程

|阶段|执行方式|
|---|---|
|需求对齐|提取任务书、案例和图纸依据，记录未决问题和验收条件|
|岗位调度|依赖、软件锁、空位和任务卡由脚本管理，主代理调用宿主提供的子代理接口。无接口时按岗位顺序执行|
|空间推敲|比较分区、家具、门区、通行与材料，按修订关联空间编号|
|生产|默认可生成 DXF、OBJ、SVG、HTML 和 CSV。选配 AutoCAD、SketchUp、Blender、OfficeCLI 后可生成原生文件|
|复验与返工|检查几何、数量、修订、文件摘要和候选包，按受影响的分支重做|

## 示例与限制

示例为合成的 32 ㎡ 办公空间。隔墙移动 400 mm 后，会谈区面积从 12 ㎡ 增加到 13.6 ㎡，工作区通道由 1840 mm 缩至 1440 mm，教学饰面估算增加 200 元。用 [输入文件](design-dispatch/assets/studio32.json) 和 [复现命令](design-dispatch/references/pipeline.md) 可以检查第一轮拦截与第二轮打包。

自动几何生成限单层正交办公室和会谈空间。复杂建筑、住宅、展陈、景观采用通用协作流程，须按实际项目深化。规则检查不能替代施工审查、消防、无障碍或正式计价。斯维尔支持候选清单及只读对账。专业软件、许可证、外部模型和宿主接口需自行提供。

安装器适配 Codex、Claude Code、Gemini CLI 和通用目录。已在 Windows 验证两种安装方式，其他平台及客户端自动发现情况有待实测。仅使用可信的本机程序和配置。公开项目前请核对原生文件的作者、工作路径及嵌入数据。

## 许可

本项目原创部分采用 [Apache License 2.0](LICENSE)。第三方组件遵循各自的许可证，见 [NOTICE](NOTICE)、[THIRD_PARTY.txt](THIRD_PARTY.txt) 和 [Architecture Agent Skills 的 MIT 许可](design-dispatch/modules/architecture/vendor/LICENSE)。
