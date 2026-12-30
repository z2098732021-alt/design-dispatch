# 材料、算量与计价复核

独立执行时向 modules/studio/run.py 传入绝对输入 JSON 路径和新输出目录。先查 report.json，确认 revision、status 与 issues。表格为 UTF-8 CSV。先用材料和构造推敲空间，再按实测材料替换参考方案。

catalog.json 有六类设计方向和八类地材。先按采光、噪声、清洁频率、耐久和预算排除不适配项，再到样板上看颜色、纹理、反射和收口。materials.json 与 schedule.csv 保留每间房的检查项。湿区选木地板或地毯会提出复核。样例参数不能证明产品性能。

quantities.csv 为地面与墙面汇总，wall_faces.csv 为逐墙扣减，estimate.json 有计价依据和排除项。分区按墙轴闭合面积，外墙算一侧，隔墙算两侧，每侧扣除该墙上的完整门洞面积。对真实工程单独核对洞口扣减规则、洞侧、踢脚、实际墙高、损耗与定额。omni_project.json 用于外部核算，--omni 只接受本地可信源码。比较结果另存 omni_check.json。

## 斯维尔

1. 核对所在地区、工程专业、清单库和版本。使用 ths_list_libraries 与 ths_search_bill 搜索。ths_plan.json 内候选编号只在指定广东 2013 库中提示，还要核对项目特征、单位、附注和计算规则。
2. 对有权读取的已保存工程，取 ths_list_items 的全部对应清单行，保持 ID 的原有类型，作为 JSON 数组另存。根据图号逐项建立映射，示意如下，替换为实际值并补齐其余键。多个分区合并计价时先编制同口径汇总计划，不可重复映射同一行。

~~~json
{"revision":"R2","whole_project":false,"matches":{"F-A":{"ID":123,"code":"011104002001"}}}
~~~

3. 依次向 modules/studio/ths_compare.py 传入计划、回读数组、映射和新的结果文件路径。检查修订、清单 ID、编号、单位及数量，差量超过 0.005 会失败。whole_project 为 true 时未映射的其他清单也报错。结果保留回读摘要。只对选中行结论负责。正式写入须另行核对授权、备份、保存与回读，套定额、换材、费率和税费仍需逐项审核。
