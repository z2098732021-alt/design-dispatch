# 随附工具与可复现操作

使用 Python 3.11+，媒体检查需 PATH 中的 ffmpeg、ffprobe。制作 PPT 需要 OfficeCLI，生成应急 PDF 另需 PyMuPDF（独立可选环境，不随包分发）。相机脚本由 Blender 内置 Python 运行。只用到哪个环节就准备哪组依赖。示例为 PowerShell 7，工作目录设为项目的独立制作目录，禁止在技能目录写入成片。

## 1　准备计划

复制 [计划样本](../assets/plan.json) 和 [相机样本](../assets/rail.json) 到工作目录后按实际素材填写。样本是 6 秒的旋钮解释片，只有方法和参数，不含客户资产。操作时将下列路径改为真实位置。脚本输出目录须为新路径。

```powershell
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$skill = Join-Path $SkillRoot 'cinema'  # SkillRoot 与 PythonExe 见 LOCAL.md
function Invoke-BriefingStep {
    param([string]$Name,[string[]]$Arguments)
    & $PythonExe -B -X utf8 (Join-Path $skill "scripts/$Name.py") @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Name failed $LASTEXITCODE" }
}
Invoke-BriefingStep brief @('plan.json','run01')
```

[brief.py](../scripts/brief.py) 输出带 BOM 的 rundown.csv 与 FFmetadata chapters.txt。timebase 用有理数。fps 可用整数或字符串 30000/1001。size 为宽高，wall_seconds 是可选的现场目标秒数，允许半帧舍入。forbidden 填本次已废弃的唯一词组，注意合法的历史对比与通用词误报。

- shots 每项有唯一英文或数字 id（允许下划线和短横线）、标题 title、整数帧数 frames、片外停留秒数 hold、进出状态 in/out、依据 evidence、画面动作 action、讲解 note、可选指令 cue。跨段状态确需改变时用 cut_reason 解释。id 决定素材名，次序由数组决定。
- 现场读图在 hold 中计时。时间表的 start 从 0 起，stop 不含本帧。Blender 的起止帧对应 start+1 到 stop，均含端点。相机和合成若是两套时间线，保留单独映射表，不能直接把秒数当帧号。
- 备查 appendix 可省略。每项给 title、image（素材目录内唯一的图片文件名）和 note。PDF 主讲页给 still_frame（从 0 起的段内帧号）或 still（定版同画幅图片）。links 中 box 为相对左上角归一化 x0,y0,x1,y1，page 是从 1 起的物理页码。热区只加在画面中已有按钮或明确可点击区域上，脚本不会画按钮。

## 2　可选的摄影机与渲染

[rail.py](../scripts/rail.py) 在已建场景副本中创建独立相机、插入每帧关键帧、添加段落标记，另存并重开核对控制点。样本使用 Blender 5.3.1。先检查原工程相对路径、链接库与外部贴图，生成副本留在能正确解析依赖的位置。

```powershell
$blender = (Get-Command blender -ErrorAction Stop).Source
& $blender -b --disable-autoexec 'scene.blend' --python-exit-code 1 -P (Join-Path $skill 'scripts/rail.py') -- 'plan.json' 'rail.json' 'camera-v01.blend'
if ($LASTEXITCODE) { throw 'camera bake failed' }
```

仅为整数帧率、透视相机、水平感光面与世界 Z 向上设计。所有坐标采用场景单位。每个关键帧给 frame、eye、aim、lens，按需给 shift_x、shift_y、stop。第一帧和最后一帧需覆盖整个计划。以分量单调三次插值控制眼点、目标、镜头与偏移，输出速度峰值所在帧供排查。不能自动避障或保持恒定弧长，不适用已有绑定相机标记、翻滚、正交切换和接近垂直观察的镜头。复杂项目保留原绑定。场景搭建、构件动作、渲染与合成由任务自身完成。

对白盒、交接点及最难光照先做短测。定版后按区间导出无损连续帧。以下是将合成后的 90 帧样本编码为一段的示例，确保源帧齐全且约定帧率一致。不同分辨率分别做一次，统一同一版本所有片段的参数。

```powershell
ffmpeg -v error -n -framerate 30 -start_number 1 -i 'frames/%04d.png' -frames:v 90 -c:v libx264 -crf 18 -pix_fmt yuv420p -g 30 -keyint_min 30 -sc_threshold 0 -x264-params 'open-gop=0' -movflags +faststart 'clips/overview.mp4'
if ($LASTEXITCODE) { throw 'encoding failed' }
```

## 3　成片、PPT 与应急版

[produce.py](../scripts/produce.py) 适用于整数帧率、16∶9、单视频流、无声 H.264 yuv420p 的一页一片模式。提前准备 clips/<id>.mp4 和备查图片。运行时会在新目录保留素材快照和操作记录，预留足够空间。默认 both，也可指定 film 或 deck。若项目包含声音、其他比例或特定模板，按项目编排，另用相应工具检查。

```powershell
Invoke-BriefingStep produce @('plan.json','clips','build01','--mode','both')
Invoke-BriefingStep proof @('pdf','clips','build01/fallback.pdf','--plan','plan.json')
```

逐段核读、完整解码并比较流参数后，无再编码封装 master.mp4。通过 OfficeCLI 批次写入并保存 show.pptx，保存后回读实际页序、媒体和海报、备注、备查与播放命令。仅在需要兼容时加入 --compat-mainseq，须先用当前 OfficeCLI 版本和两款播放器验证。checks.json 出现只代表文件级检查完成。若时间戳舍入或流参数不兼容，统一时间基或从无损序列连续编码，不得跳过核验。

[proof.py](../scripts/proof.py) 的 pdf 模式创建同页码图片 PDF、书签与指定内部链接，回读所有页和链接目标。需要可搜索文字、矢量 CAD 或复杂导航时另做相应源页和检查，不要把图片 PDF 当成矢量文件。

## 4　只读复验与版本冻结

```powershell
Invoke-BriefingStep audit @('video','plan.json','build01/master.mp4','--out','movie-check.json')
Invoke-BriefingStep audit @('deck','plan.json','build01/show.pptx','--clips','build01/source','--out','deck-check.json')
Invoke-BriefingStep proof @('freeze','delivery-v01','release-v01.json')
Invoke-BriefingStep audit @('release','release-v01.json','delivery-v01')
```

[audit.py](../scripts/audit.py) 的 video 模式适用于一包对应一帧、从零开始的恒帧率影片，检查显示时间、解码顺序、包时长、分辨率、帧率、章节和解码。可选 codec_name 与 pix_fmt 指定格式，chapters 为 false 时不要求章节，--quick 跳过解码与接缝。joins 为相邻边界缩到 160×90 的灰度 MAD，范围 0–255。按合格样片设置可选 max_join_mad，排除有明确 cut_reason 的切换。它不能判定运动连续或识别全部烧录文字。

deck 模式仅适合上述单片、单海报、主讲在前、隐藏图页在后的结构。默认禁止外部关系，明确许可外部网页超链接时用 allow_links。--clips 指向含 <id>.mp4、<id>.jpg 与备查原图的目录，省略时不做外部内容同一性比对。生产程序保留该目录。不会验证播放器行为。

先把确认的成品复制到新 delivery-v01，再将 SHA-256 清单写到其外。release 模式分别报告丢失、被改和多余文件，发现差异时退出码为 2。清单只证明文件身份，不能代替内容审核。不要覆盖上一轮结果来消除差异。

## 5　筛查运动异常

[motion.py](../scripts/motion.py) 另需 NumPy。它将画面逐帧缩成 192×108 灰度，统计段内最大变化、近静止区间和低对比帧。按段给出从 0 开始的帧号。优先查看变化峰值前后几帧，正常速度复看前后半秒；将低变化区间与主动停留、字幕动画、局部动作逐一对照。纯色过渡、图纸停留或高速前景掠过均可能触发提示。默认阈值是初筛起点，不能自动认定画面故障。

~~~powershell
Invoke-BriefingStep motion @('plan.json','build01/master.mp4','motion-check.json','--quiet','0.1','--seconds','0.5')
~~~
