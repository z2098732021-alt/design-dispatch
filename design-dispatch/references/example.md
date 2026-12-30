# 完整示例与故障处理

## 例一　办公改造的初次开单

用户给一张底图和任务书，要求保留原柱网、公共接待与安静办公互不影响，交 CAD、模型和汇报。选择 --only research,base,design,model,cad,deck，不派计价。总控把评分要求落实到四类证据，结构复核对应原底图，访客路径对应标色平面，通高和隔声对应剖面与模型，使用体验对应同机位室内视图。

1. 先回读比例、入口和不可动区。按 brief 记录已定事项。底图岗核几何，调研岗查工作场景和运营要求。两人各自交输入快照、发现与依据。
2. 试算一个冲突。假设入口与访谈区相邻，访客最短路径会穿过工位。先比较靠前接待和深处接待两案的穿越次数、关门后候等面积、员工绕行和视线。若可直接解决则选影响最小者。若必须取消已指定工位才可满足隐私要求，先核实工位数是否硬指标。
3. 仍有取舍时只问一题。「能否把两席固定工位改成预约共享席？建议这样做以保留独立访客路径，代价是同时到岗的固定席少两席。」收到答复后立即记录。如果固定席数不可动，改为比较接待前移或局部屏风。不得把推荐当授权。
4. 在设计表登记隔墙端点、门扇开启和材料号。建模与 CAD 各自核一个典型空间，回传洞口控制尺寸及机位。主代理比对后再放量。发现柱位冲突就退回最早出错的节点，只有标注错就只退 CAD。
5. 汇报从访客入口讲到员工安静区，展示动线与剖面，最后以真实视角验证。按原稿覆盖表检查必留内容。质检岗用任务书与候选文件独审，主代理从解压副本回读。最终给出唯一入口和未验证项。

## 例二　已有 PPT 只改分组

指定总览、平面、立面和机位分开讲。选择 presentation，先建原页与新版映射，保留未改镜头和讲解。拿一张最密立面与一处转场试放。若脚本发现外链，回到组装源修正，不能仅复制一个播放器所在目录。手卡和应急页同步更新。只因讲解时长变化就检查停讲与动画，不重建 CAD 或模型。

## 例三　最小可重复的命令序列

示例需先设置项目、真实任务书、证据文件路径及[执行手册](run.md)中的 Invoke-DesignStep。已有证据文件要放在独立内部目录。命令逐步执行，每一步均需真实工作，不能直接跑到底登记通过。

~~~powershell
Invoke-DesignStep 'project.py' @('new',$project,'--route','presentation','--note','仅重排原稿，保留全部章节')
Invoke-DesignStep 'workflow.py' @($file,'start','brief','--note','总控回读任务书与版本')
Invoke-DesignStep 'workflow.py' @($file,'record','brief','--source','user','--note','保留全部章节，模型不动')
Invoke-DesignStep 'workflow.py' @($file,'accept','brief','--rev','0','--evidence',$brief,'--note','已核对底稿与页序')
Invoke-DesignStep 'workflow.py' @($file,'start','deck','--note','汇报岗只写新版本')
Invoke-DesignStep 'briefing.py' @($file,'deck','--input',$original,'--goal','重排并给出覆盖表','--output',$work,'--limit','保留章节，不覆盖原件')
~~~

实际派发、回收、读回。若需询问，使用 ask 后检查 waiting.id，按用户的实际回复 resolve。未决不能登记验收。

~~~powershell
Invoke-DesignStep 'workflow.py' @($file,'accept','deck','--rev','0','--evidence',$deck,'--note','实测页数、引用与原稿覆盖结果')
Invoke-DesignStep 'workflow.py' @($file,'start','qa','--note','交叉核验候选成品')
Invoke-DesignStep 'audit.py' @($audit)
~~~

核对自动报告和人工问题。此处假定仅一个必交文件，压缩清单已核定。

~~~powershell
Invoke-DesignStep 'workflow.py' @($file,'accept','qa','--rev','0','--evidence',$audit,'--evidence',$manifest,'--evidence',$deck,'--evidence',$review,'--note','逐条验收记录见复核文件')
Invoke-DesignStep 'workflow.py' @($file,'start','release','--note','总控准备候选包')
Invoke-DesignStep 'project.py' @('pack',$project,'--out',$zip)
~~~

将包解压到新目录实际打开，核对离线播放和关键内容后执行。

~~~powershell
Invoke-DesignStep 'workflow.py' @($file,'accept','release','--rev','0','--evidence',$zip,'--note','据实记录解压重开与现场未测项')
Invoke-DesignStep 'workflow.py' @($file,'verify')
~~~

## 故障处理

- 没有可派任务。依次查 waiting、recheck、running、上游验收和软件占用，不能强改 JSON。进程消失先看文件最后保存状态；可接回时在同一修订完成验收，不能接回则退单。
- 证据变更。verify 列出任务与路径。先查是否同名异版，再核内容，重新验收受影响项。禁止只更新摘要。手卡等持续变化的工作表按修订另存。
- 非完整几何。面积表分区口径不同，保留原数据，按同层同界重新计量。不要为了过检修改容差。留意图纸和模型中同名空间的层号。
- 发布被拒。逐项核 qa 证据是否含两张清单、全部文件，路径是否指向独立冻结副本，ZIP 是否同名。已发布文件另建修订，不覆盖。
- 安装自检。在技能目录用 LOCAL.md 中的 Python 解释器执行 -B -X utf8 tests/test_studio.py。临时样本不会启动原生子代理、GUI 或上传。需要独立验证真实工作时，用允许的原生工具另做样本，不得用模拟测试代替。
