# 量测边界与改稿对照

## 入图前区分墙轴和室内面

已是可用边界的外框不能再向内扣半个外墙。先查底图、门洞和任务书，确认原点、方向、哪个面作为边界、单价覆盖范围等。以下处理只适用于单层无孔矩形、统一外墙厚、室内面测绘、完整柱清单与两间正交办公空间。墙体外伸的负坐标保持原点。其他情况沿用[项目交换](exchange.md)后人工复核。

将任务文件与确认的换算依据分开保存。示例假设室内外框 10800 × 9000 mm，南侧访谈、北侧办公，外墙厚 120 mm。以下 JSON 是选择记录，依据请替换为本项目来源。没有分层资料时勿把 assemblies 写入保护字段。

~~~json
{
  "source": "教学委托中规定使用墙内边界、两个房间的净地面及新隔墙双面净涂饰",
  "shell_basis": "inside",
  "quantity_policy": {"floor": "net", "paint": "partitions", "length": "inside"},
  "divider_study": {
    "axis": "y", "flipped": false,
    "coordinates_mm": [3150, 3350, 3750], "door_offsets_mm": [1260, 2460]
  },
  "protect": ["height", "style", "rates", "currency", "price_basis", "brief", "column_inventory_complete"]
}
~~~

- `shell_basis` 为 inside 时原始外框与入口保存在 survey_faces，墙轴向外平移半墙厚，入口沿法线投影，保留洞宽和纵向坐标。为 axis 时沿用原始轴线。不得多次换算同一底图。
- `quantity_policy` 可省略。默认地面按轴线分区、按全部室内墙面计量。floor 可选 net 或 axis。paint 可选 partitions 或 all。length 可选 inside 或 axis，其中 inside 仅用于经换算的内面测绘与隔墙计价。计入全部两侧临室的隔墙，若存在其他保留内隔墙须另列清单。净地面扣除隔墙投影及柱，门槛带归隔墙投影。涂饰另按每面实长扣洞。
- `divider_study` 可选。x 为竖墙的横坐标，y 为横墙的纵坐标。flipped 为 false 时任务书第一间在低坐标一侧。洞口偏距从墙轴起点量至洞口起点。范围只决定首轮比选。改稿仍按审阅约定复验新墙线、门扇预留、家具、通路和净面积。
- `protect` 固定列出的字段，修改时须重新核定。材料风格词与系统目录不一致时，经核对设计意图可另列 style 的有效值并记录来源。原始文件、确认记录、工具输出分别保留。

## 复核步骤

~~~text
python scripts/intake.py survey.json decisions.json prepared.json
python scripts/planning.py plan prepared.json plans --count 3 --seconds 30
python scripts/concepts.py plans options --blind 17
~~~

重开方案页检查取舍。按已约定节点完成方案审阅和工程复验后，使用[生产与汇报](presentation.md)的命令。委托指定的正式成果写入 required_outputs。生成时在 technical/revision.html 查看两版墙位、净面积、逐席路径、分项金额与总差额，在 technical/revision.json 回查输入和固定项摘要。逐侧列出门扇方形包络遇到的障碍。已指定开启方向时在洞口用 swing_into 填房间编号，受阻即停。未指定时须有至少一侧可用，再按门打开后计算路径。实际五金、净通宽和回转空间另核。

**手算抽检**　室内边界长 10.8 m，隔墙两侧面各高 3.3 m，门洞 1.0 × 2.2 m。涂饰量为 (10.8 × 3.3 − 2.2) × 2 = 66.88 ㎡。隔墙移动 0.2 m 后，一侧净地面增加 2.16 ㎡，另一侧等量减少。演示价差 285 − 145 = 140 元/㎡，总差额 302.40 元。不能将轴长 10.92 m 代入该委托的净长公式，也不能据此报价。
