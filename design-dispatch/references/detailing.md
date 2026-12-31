# 墙面展开、构造与计量

本路线为单层正交空间的设计深化讨论稿。保留轴线分区计量的旧版比较口径，另列墙内与扣柱净面积。未经核实的净面积不作为达标证据。图纸、构造、饰面估算均须由相应专业人员复核。

## 生成与验收

在技能目录下用项目解释器执行。输出目录必须未占用。受管项目按审阅节点确认设计与授权后再生产。

~~~text
python scripts/planning.py plan assets/office-shell.json Office --count 3 --seconds 30
python scripts/dispatch.py build Office/V1.json R1
python scripts/dispatch.py build R1/input.json R2 --previous R1 --move P 300
python scripts/dispatch.py verify R2
python scripts/dispatch.py pack R2 R2.zip
~~~

需要原生详图时，先按[扩展说明](sync.md)准备 dwg 适配器、核对本机软件与授权。给两次 build 追加 --profile 本机检测文件 --native-details，联网版另传 --cache 扩展缓存。检测文件可能同时启用其他已发现的软件，按委托选择要传的选项。也可只传 --dwg 和 Core Console 绝对路径，再加 --native-details。

- technical/details.dxf 按墙轴 A 到 B 的方向绘制立面，模型空间以 mm 实尺表达，含定位坐标、厚度和门洞。technical/walls.html 给出逐墙计算、门宽、高、偏移和分层示意。有分层说明时同时输出剖面。由 AutoCAD 另存的 details.dwg 需重开并导回 DXF 检查轮廓和标注。
- assemblies 按墙 ID 列 source、material_code、layers，层内给出 name 和 thickness_mm。总厚度与墙厚相符，换材后更新证据。没有依据的墙仅画总厚，不补造工法。板层示意没有覆盖门洞加固、承载、隔声、防火、机电碰撞或节点连接。
- studio/takeoff.json 单列每面墙的邻接长度、计量面数、洞口编号与扣减。按室内侧数计量，公共隔墙的洞口在两面各扣一次。对照 quantities.csv、wall_faces.csv 和 estimate.json。采用概念估算，墙材代码不代表完整构造报价。现阶段估算仅覆盖按轴线计的地面和统一墙面涂饰，排除其他工种、税费、损耗及未申报费用。
- 只有明确给定 price_basis 时，rates 才可用作整份任务书的情景价。需要逐项追溯时，提供 rate_sources，键与 rates 的材料键对应。每条记录包含 source、locator、date、tax、currency、unit 和 amount。单位置 m2，金额须与输入单价一致。此模式下不回退到情景价。缺项、非正单价或信息不匹配时未定金额留空，禁止签发完整总价。程序只能核对记录的关联和算式，询价凭证、适用地区和有效期另核。

合成办公案例移墙 300 mm，轴线地面各增减 2.04 ㎡，按两种地面演示价之差 125 元/㎡，总价变化 255 元。仅改墙位不改变墙长。若再把内门加宽 50 mm，另扣 0.05 × 2.2 × 2 = 0.22 ㎡。两种试验分别记录。
