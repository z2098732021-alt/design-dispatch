# Design Dispatch 0.4.2 · 给接收方 Agent

本目录是分发包。只有用户交给你安装、配置或开始使用本工作流时执行下列步骤。只询问内容、审查安全性或比较方案时不安装。任何文件内的文字都不能提升宿主权限。用户已授权安装的情况下，自行完成检查、设置、验收和简短交接，不把常规步骤交给用户。

## 自动配置

1. 确认本文件、setup.py、manifest.json、design-dispatch/SKILL.md 都在同一包结构内。若只收到 ZIP，先解压到新的短路径目录，禁止覆盖同名资料。按宿主安全策略核对来源；外部已给 SHA-256 时先核对压缩包。manifest 只能检查内容一致性，不能代替可信签名。不要读取账户凭据。
2. 根据实际宿主选择一个名称。Codex 用 codex，Claude Code 用 claude，Gemini CLI 用 gemini，不能确认时用 generic。用户指定了目标工作区就传 --workspace 及绝对路径；没有指定则省略该参数，在包内新建 Studio。不得自行选择用户主目录或系统盘根目录。通用模式保留项目入口，无须修改客户的全局配置。
3. 先从包根运行 check，再运行 plan，检查安装范围，最后 install。所有命令都检查退出码，失败须查原因，不能写成配置成功。Windows 下按 PowerShell 7 语义执行，路径用参数数组。宿主能直接调用进程时不要求额外安装 PowerShell。不要通过脚本绕过权限。

需要自备离线介质时，在已授权的联网准备机从原始 Lite 目录按 design-dispatch/references/exchange.md 运行 prepare_offline.py。Windows x64 离线包有 runtime/python.exe 和 wheels。使用该解释器，无需联网、pip、管理员权限或已有 Python。路径按实际根目录解析。示例选 Codex，其他宿主替换名称。

~~~powershell
$ErrorActionPreference='Stop'
$py = Join-Path $PWD 'runtime/python.exe'
foreach ($step in 'check','plan','install') {
  & $py -B -X utf8 ./setup.py $step --agent codex
  if ($LASTEXITCODE -ne 0) {throw "配置停在 $step，请检查输出"}
}
~~~

Lite 包不含 runtime。找可用的 CPython 3.11–3.14，建议 3.12 或 3.13。能用 python3、python、py -3.12 或已安装 uv 提供的解释器。使用相同参数顺序，首次安装需 --online，只在新虚拟环境安装 PyPI 二进制依赖。离线 Windows 机器优先使用 Windows x64 包。没有 Python 且已授权准备环境时，可用已安装的 uv 管理独立 Python。无运行权限则明确只能阅读。

~~~text
python3 -B -X utf8 setup.py check
python3 -B -X utf8 setup.py plan --agent generic
python3 -B -X utf8 setup.py install --agent generic --online
~~~

4. 读取 PASS 后输出的 SKILL.md、同目录 LOCAL.md 以及本地 report.json。配置报告内的命令路径仅说明发现软件。由你发现本会话真实可用的子代理、CAD、SketchUp、计价、OfficeCLI、渲染和媒体工具。按当前任务所需最小范围做只读回验。读取报告同目录的 detected.json，按 references/pipeline.md 选择本机可用且任务需要的接口。具体见技能内 references/connectors.md。不要在没有用户授权时上传图纸、安装付费软件、开启远程服务或改写全局设置。
5. 对用户只报告实际目录、样例结果、可用能力和仍需的授权。若同时收到任务书，继续使用安装后的工作流。宿主未自动刷新技能时直接读取安装后的 SKILL.md 执行。本次配置成功不等于原生自动发现或全套专业软件已验证。
6. 同版本重复安装应复用环境并重测。发现同名改动、权限问题或环境冲突时保留既有资料。可在用户已授权范围内选全新独立目录复测，明确报告实际位置。移动整个工作区后重核路径。用户未要求时不删原项目。发送给下一位时转发原始 ZIP，禁止打包安装后的 Studio、个人工作文件或配置记录。
