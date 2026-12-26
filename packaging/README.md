# 板语 MCP M11 中文快速开始

适合想用自己的 Agent 查板、审查改版和复核交付的硬件创作者。板语通过 MCP 读取工作区里的嘉立创EDA工程副本。获授权的 Agent 可以直接使用官方 CLI 新建工程或修改隔离副本。

准备 Windows x64、Python 3.12、一个支持 stdio MCP 的客户端和本 ZIP。首次安装依赖需要联网访问 Python 包索引。试用随包合成案例只需这些软件。可选 OCR 使用 Windows OCR，原生操作另需兼容的嘉立创EDA、官方 CLI 和相应器件库。本包的版本、文件摘要和依赖见 [VERSION.txt](VERSION.txt)、[SHA256SUMS.txt](SHA256SUMS.txt)、[requirements-dsh.txt](requirements-dsh.txt) 和[第三方说明](THIRD-PARTY.md)。

## DeepSeek Harness 安装与自检

启动一次目标 Harness profile。把 ZIP 放在一个专用试用目录，打开 PowerShell 并切换到该目录。示例使用桌面 profile，可换成已经启动过的 `web` 或 `headless`。

```powershell
$zip = (Resolve-Path -LiteralPath '.\Banyu-MCP-M11-candidate.zip').Path
$py = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
# Python 装在其他位置时，将 $py 改为该 python.exe 的绝对路径。
& $py -I -B -X utf8 $zip --install --profile desktop
if ($LASTEXITCODE -ne 0) { throw '安装失败，请检查上方输出' }
& $py -I -B -X utf8 $zip --check --profile desktop
```

安装器先准备独立虚拟环境并执行 stdio 自检，通过后才注册。预期看到 12 个只读工具。刚建工作区没有工程时，工程数为 0。将 ZIP 解压到单独目录，例如 `M11 Trial`，把其中的 `examples/synthetic` 作为试用工作区。

```powershell
$workspace = (Resolve-Path -LiteralPath '.\M11 Trial\examples\synthetic').Path
& $py -I -B -X utf8 $zip --install --profile desktop --workspace $workspace
& $py -I -B -X utf8 $zip --check --profile desktop --workspace $workspace
```

重新打开对应 Harness 后发送下面这句话，并查看调用记录是否出现 `mcp__banyu__banyu_list_projects` 和 `mcp__banyu__banyu_open_project`。

> 列出板语工作区的工程，绑定 copies/baseline，告诉我指示板的器件数量、供电网络和 J1 各针连接。只读检查。

## 其他 stdio 客户端

解压 ZIP 后在解压目录创建虚拟环境并安装明确列出的依赖。下例中的 `$py` 是上文选定的 Python 3.12。

```powershell
& $py -m venv .venv
& .\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-dsh.txt
& .\.venv\Scripts\python.exe -m pip check
```

按客户端的 stdio 配置方式设置 `command` 为解压目录的 `.venv\Scripts\python.exe` 绝对路径。设置 `args` 为 `["-I","-B","-X","utf8","<解压目录绝对路径>/src/banyu/stdio.py","--workspace","<工作区绝对路径>"]`，如有 `cwd` 则填解压目录绝对路径。首次试用使用解压目录下的 `examples/synthetic` 作为工作区。重启服务后，在客户端实际执行 `banyu_list_projects`。

## 三个随包案例

案例都是自制合成保存数据，供只读查询和复核。案例通过不代表嘉立创EDA可打开，也不代表真实 ERC、DRC 或制造通过。每个案例可从新会话独立执行。记录客户端、日期、耗时、工具参数和结果。修改实验用另存的副本。

| 案例 | 请求或工具调用 | 核对结果 |
| --- | --- | --- |
| 1. 查板 | 绑定 `copies/baseline`，调用 `banyu_project_overview`，再查 J1 各引脚。 | 5 件器件，J1.1 为 `5V_IN`，J1.2 为 `3V3_IN`，J1.3 为 `GND`。找不到工程时先检查服务工作区。 |
| 2. 比较改版 | 规格只允许把顶层 5 V 电源进线由 6 mil 加宽到 10 mil。分别绑定 `copies/widen-5v` 和 `copies/wrong-5v`，每次调用 `banyu_changes({"baseline":"copies/baseline"})`。 | 正例只涉及 `trace-5v-feed`。错例改了 `trace-3v3-feed`，同时漏改 5 V。分别用 `banyu_inspect_verification({"track_baseline":"copies/baseline"})` 可查看原下限和现下限，线宽本身合规的错支路仍应拒绝。 |
| 3. 交付复核 | 绑定 `delivery/valid/project`，调用 `banyu_inspect_verification({"manifest":"delivery/valid/manifest.json"})`。再用同样方法核对 `delivery/wrong-branch/project` 和同目录交付清单。 | 正例应返回 `consistent`，错支路应拦截，即使随包合成 DRC 记录为零。核对 `fabricationApproved`，两例均为 false。 |

## 接手你自己的工程

把获授权的完整文件夹工程复制进单独的工作区，保留 `.eprj3` 与所有配套目录。改版时另存原版和候选，先确认身份、尺寸单位、规则、改动目标、保护对象与允许的动作。新建时先确认供电、连接器针脚、安装尺寸、器件来源和验收工况。可从以下要求起步。

> 在空的试用工作区规划一块 5 V 供电的 LED 指示板。先向我确认输入接口、极性、板尺寸和限制，确认后再调用官方 CLI 另存可编辑工程并复验。

> 将原版复制到隔离目录，只将我指定的顶层 5 V 支路从 6 mil 改成 10 mil，保留 3.3 V、规则和其它几何。请先读回对象并核对授权，再执行改动。

查看[原生 CLI 操作流程](tools/M8-CLI直接操作流程.md)及[交付清单格式](docs/verification-format.md)。按[原生复验说明](docs/native-trial.md)准备环境。使用自己的授权输入及现场导出进行两轮 ERC、严格 DRC、网表、BOM 和范围检查。保存、关闭、重开并复核，交付原理图、PCB、BOM 及报告。每次工程落盘变化后重新绑定。原生线宽历史记录的高级交叉校验需要外部源码中的 `experiments/omp-base/check_m10_drc.py` 及其依赖，如需运行请从对应板语源码版本取得。随包的保存版线宽比较可单独运行。

## 切换、升级与移除

- 切换工作区时用同一个 ZIP 重新运行 `--install --workspace <绝对路径>`。重复安装同版本和同目录会沿用现有注册。随后执行 `--check`，重启客户端并实际查工程。
- 工作区丢失时先恢复目录，或指定新的已存在目录重新安装。依赖安装报错时保留原配置，恢复网络并重跑相同命令。工具未出现时先核对 profile、`DSH_HOME` 和客户端诊断，再重启客户端。未检测到 CLI 或缺少库时仍可查随包合成数据，等待原生环境补齐后再做工程改动。
- DSH 受管注册标识沿用 `mcp-banyu-m7`，安装在 `DSH_HOME/mcp/banyu-m8/<ZIP 摘要前缀>`。升级时用新 ZIP 安装并保留旧 ZIP，回退时用旧 ZIP 重跑安装，指定原 profile 和工作区。脚本遇到手工同名条目或编辑过的受管段会停下。请在本机核对，再处理冲突。
- 用当前已注册版本的 ZIP 执行 `--remove --profile desktop`，只移除受管注册段。配置修改前会建立同目录 `.bak`。安装文件、试用目录、工程和备份保留在原处。需要恢复历史配置时先对比备份与当前补丁，保留其他插件的后续修改。
