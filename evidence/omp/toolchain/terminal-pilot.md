# STM32 接单、续答和本机交付

2026-12-16。用相同的合成任务从终端和 JSON 接口各自发起，在嘉立创EDA专业版 `4.1.128.eafc08c8` 上分别完成工程新建、失败修复、解压重开和结果查询。模型为 OpenCode Go 的 `deepseek-v4.1-flash`，OMP 19.6.0。开发者模拟转交答复，使用固定试题的 `fixture` 测试确认。外部 Agent 和机械、电控成员尚未独立试用。

## 工况和结果

“做块 STM32 主控板，接现有电源，能看供电状态。”旧版 `d14ed31` 的开发探测只问了直流输入电压和是否需要低压排针，7.31 秒后以 `clarify` 结束，建板 0 次。保留旧版供独立试用。新版 `task` 另建任务，首次列出 17 个待答字段。电控答复后保留 7 个线束与机械问题。收到机械答复后进入 `ready`，再由 OMP 选模块与布局。两次试建共享的程序清单 SHA-256 为 `f383de972967c02c3fc6ffe1b8c857221b61526a8e1beddc6e9b09cf7de4ad23`。

| 实测项 | 终端 | JSON 委托 |
| --- | --- | --- |
| 规划会话 | 第一次 4.83 s，仅选供电后提前结束。开发者重新发起规划，用时 10.00 s | 首次 11.42 s |
| 确认后的试建会话 | 193.69 s | 194.56 s |
| 板框 | 76 × 48 mm | 82 × 54 mm |
| 走线段、过孔 | 249、41 | 255、40 |
| 交付包 SHA-256 | `ddd29874128f5edc5e9f13795277078239a06cc49de0f4ef5106a6a53b178f6c` | `a6da9055327150070c146ce3f1eea91bd87bd2ac426600ea8489cb5f936fa71e` |

两组规划工具顺序均为 `supply → controller → indicators → layout → trial`。本机确认后另启受限会话，仅暴露 `trial`、`repair`、`clarify`。两组首次均在 PA12 受阻，模型选 `first`，本机搜索布线次序，在新副本完成第二次试建。未改已确认的器件位置、负载、板框或针序。计时只含相应会话，未计人工等待和外部转交。无完整账单，不推算单次费用。

两组均为 28 件、149 个焊盘和 45 网。48 个引出焊盘及丝印、5 处电源端子标记逐一复核。8 组严格 DRC 和 ERC 零错误。28 个封装平面净距通过，开口与孔心外的直角、锐角均为零。解压重开后 4 份原生文件、BOM、针脚表和 12 份归一化制造文件一致。每份通过版的 8 个会话都已关闭。离线评审页在 Chrome 1440 和 390 像素宽度下检查过器件筛选、逐针定位、网络叠图和文件下载。

电流与损耗来自指定负载的标称计算。外设 5 V 110 mA、3.3 V 35 mA，主控 95 mA，两颗 LED 各串 1 kΩ。计入指示灯和下级后，3.3 V 侧 131.3 mA，5 V 侧 244.3 mA，12 V 输入约 127.24 mA。降压级按 80% 效率估计损耗 305.375 mW，线性稳压器 223.21 mW。400 和 300 mW 为题设散热预算。未计静态电流、启动瞬态、实际散热和降额。

## 电源入口换边

两份首版分别追加同一个合成外壳条件。保留顶插线束和极性，允许 J1 从原位置直线移动最多 76 mm，新侧净空 24 mm，插拔需要 19 mm。以插座本体中心为基准，在元件面投影一个 7 × 6 mm 矩形。净距取该矩形到板边、其他封装和其他焊盘的最小距离。此处的直线位移上限由试题给定，实际线束能否绕过障碍物仍需检查。

板语用本机规则搜索右侧候选并预览改动。选择时先比较平面净距，再比较位移，并试算 V12 顶层布线。该阶段没有模型调用。两次测试确认都只允许改独立副本。最终复跑程序清单 SHA-256 为 `1262ac0f6512dc67a11a44f07b3b5e0d63357b6b07f7265ce5f431934c6bf72c`。

| 从元件面看，左上角为原点，单位 mm | 终端，76 × 48 | JSON 委托，82 × 54 |
| --- | --- | --- |
| J1 原位置 → 改版位置 | (5, 10.5) → (71.5, 5.75) | (6, 13.5) → (76.5, 6.75) |
| 直线位移 | 66.6694 | 70.8224 |
| 插拔矩形最小净距 | 0.56 | 2.00 |
| V12 全网线长 | 15.2642 → 65.8673 | 15.2642 → 70.6957 |
| 保留的原线段、过孔 | 247、41 | 253、40 |
| 改版线段总数、过孔 | 251、41 | 257、40 |
| 改版预览耗时 | 2.05 s | 3.17 s |
| 测试确认至复验完成 | 69.09 s | 83.31 s |
| 改版包 SHA-256 | `eee6e3c0d9b13f9667a2eb47e439f32c6498e9202ffb1d17019e47a16161e9bf` | `4a45f28e9e79f0c34da2fb0ddba1e098ec8a7cd27a27a0dcddea7725d284196d` |

两版各移动 J1、位号、正负极和电压文字。V12 拆 2 段、新增 4 段，线宽 0.5 mm，不增加过孔。两面重铺地铜。按原生图元标识逐项核对，原理图、BOM、板框、其他 27 个器件、J2 端子、48 个引出位置与丝印均保留。两版各自的改版、检查和独立解压重开三个会话均已关闭。重开后 ERC、8 组严格 DRC、开口及孔心外的直角和锐角均为零，28 个封装的平面间距均通过。

开发中发现布线计划的线段数与编辑器保存的原生线段数有差异。初次统计少计 1 段和 2 段。修正后从相同原版重做两份副本。按原生线段统计，保留了其他网络的 246 段和 252 段，各另保留 1 段原有 V12 走线。计时分别覆盖发起预览至返回子任务，以及本机执行测试确认至返回复验结果，未计人工等待。

输入走线分别增加约 50.60 和 55.43 mm。新增路径的回流、压降、抗干扰，以及线束弯折和外壳公差均待复核。没有实板验证。

将允许位移缩至 50 mm、净空改成 18 mm，或将插头包络扩大为 16 × 8 mm，三种情况都在写工程前停止。离线回放另模拟移动 J4、改入口丝印或改无关走线，三类变化均被拒绝。接单测试也覆盖了“5 V 输入”与模块要求 12 V 输入冲突的情形。

本机回归通过 OMP Python 155 项、Bun 43 项和 B05 Python 82 项。最终两份改版页和对照页都在 Chrome 的 1440 与 390 像素宽度下断网实测，核对各自的 48 针表、装配图、铜线与文件下载。对照页下载的改版 ZIP 与上表 SHA-256 一致。

## 规划提前结束的处理

首轮终端试跑的 `supply` 选择有效，但模型随后直接结束。本机当时冻结了该轮，开发者重新发起的规划单独计时。现在 `task plan` 和只规划的 `wish` 在最后一次工具回执为 `selected` 或 `ready`、模型正常结束且预算足够时，允许在同一个 OMP 会话中续问一次。沿用题面、已验证的工具选择和回执。续问计入原有 16 轮，至少为下一次工具调用和最终回复保留两轮。`planning.continuedAfter` 记录在哪次工具调用后续问。写入会话、明确追问、终态、传输异常、身份错误和无效调用不触发续问。

离线回放用固定响应在 `supply` 后提前结束，续问后按 `controller → indicators → layout → trial` 完成规划。共 7 轮请求，5 次工具调用，零次建板。第二次提前结束会被 Python 端拦在 `blocked`，不产生待确认方案。另验证终态后不能执行额外工具。

2026-12-16，使用下方固定试题的 `terminal --model deepseek --build --revise` 从头运行。本次 `deepseek-v4.1-flash` 首轮规划直接完成，耗时 43.22 秒，没有触发续问。确认后试建会话耗时 244.09 秒，PA12 首次失败后由模型选择 `first`，第二份副本通过。随后本机换边子任务从 `building` 至 `verified` 用时 71.26 秒。全程使用脚本测试确认，无人工重发。该次只能证明完整流程可运行。提前结束后的恢复路径由固定响应测试覆盖。

| 本次独立运行记录 | 结果 |
| --- | --- |
| 程序清单 SHA-256 | `f5a39fae43b936d8db5715c0cb900285da0a50df84d39e84c3e5f8bfae423202` |
| 首版包 SHA-256 | `6918edcb3056e6c62318812e32140df472263dc9055ccec3ae3fcdfcccc64b01` |
| J1 换边包 SHA-256 | `db939a770d544c2e14870b9e0677ca0797ab9b1b46801de51a81b8bce0309be4` |
| 两版重开 | 82 × 54 mm，28 件、149 焊盘、45 网、48 针，ERC 和严格 DRC 均为零。255 → 257 段线，40 孔不变 |
| 回归 | OMP Python 157 项与 Bun 48 项通过。独立 Git 导出目录中 Python 150 项通过，7 项所需本机归档未随代码发布，按测试定义跳过 |

## 复跑

在赛项目录按 [BoardKit 安装说明](../../../cases/boardkit/README.md) 和 [OMP 运行说明](../../../experiments/omp-base/README.md) 准备依赖。下面两条命令只做离线接单，各用独立目录，预期 `revision=3`、`status=ready`。

```powershell
$python = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
& $python -I -B -X utf8 experiments/omp-base/exercise_task.py terminal
& $python -I -B -X utf8 experiments/omp-base/exercise_task.py agent
& $python -I -B -X utf8 -m unittest discover -s experiments/omp-base -p test_task.py -v
& $python -I -B -X utf8 -m unittest discover -s experiments/omp-base -p test_inlet.py -v
```

给 [固定试题脚本](../../../experiments/omp-base/exercise_task.py) 加 `--model deepseek` 只规划，加 `--model deepseek --build` 还会对本次合成任务做测试确认，尝试新建工程并检查重复确认。模型和库服务需联网，模型调用可能计费。模型会收到由结构化答复生成的设计要求和工程反馈。请仅提供可外发的参数。原始用途和答复来源留在本机。脚本不接受既有任务号和工程路径。

### 人直接使用

```powershell
$t = ./banyu.ps1 task submit '做块 STM32 主控板，接现有电源，能看供电状态。' | ConvertFrom-Json
$t.questions
$t = ./banyu.ps1 task answer $t.id $t.revision mcu=STM32F103C8T6 vin=12 supplyMa=350 outputs=5+3.3-led mcuMa=95 load5Ma=110 load33Ma=35 buckMw=400 ldoMw=300 headers=all48-vbat33 --source '电控试题 v1' | ConvertFrom-Json
$t = ./banyu.ps1 task answer $t.id $t.revision harness=PHR-2-top pin1=positive side=left widthMm=88 heightMm=60 plugMm=19 freeMm=24 --source '机械试题 v1' | ConvertFrom-Json
./banyu.ps1 task status $t.id
./banyu.ps1 task plan $t.id $t.revision --model deepseek
./banyu.ps1 task review $t.id --model deepseek
./banyu.ps1 task result $t.id
```

`plan` 只生成待审方案。`review` 在本机交互终端展示完整方案，输入“确认”后最多试建四次。答复变更后须重新规划并确认。每次 `answer` 或 `plan` 使用最新 `revision`，过期请求会被拒绝。`result` 再核对本机交付物。失败后用 `status` 查询当前状态和原因。保留 `native-replay/task-*/` 中的历次记录和关联的 `wish-*`、`boardkit-*`、`BanyuWish-review-*` 目录。

### 在已复验的首版上改 J1

以下示例接续上面的 `$t`，以左侧入口为原版。`revise` 复核原版并返回新任务编号。只有本机交互确认才会写入改版副本。改版不需要 `--model`。若条件改变，从首版重新发起。旧版本号和已变化的原件会被拒绝。

```powershell
$base = ./banyu.ps1 task result $t.id | ConvertFrom-Json
$next = ./banyu.ps1 task revise $base.id $base.revision side=right reachMm=76 freeMm=24 plugWidthMm=7 plugDepthMm=6 --source '试题外壳 v2' | ConvertFrom-Json
$next.proposal.inlet
./banyu.ps1 task review $next.id
./banyu.ps1 task result $next.id
$diff = ./banyu.ps1 task compare $next.id | ConvertFrom-Json
Invoke-Item -LiteralPath $diff.page
```

`compare` 每次接受 1 到 4 个不同的已复验子任务编号。离线页面引用原版和改版的同级评审目录，需要一起保留。分界线控制装配图，双版 V12 叠图显示两条完整路径。版本按钮可单看任一版。`node tools/boardkit/check-comparison.cjs $diff.page` 使用 Playwright 和本机 Chrome 在 1440、390 像素下断网核对装配图、分界线、焊盘、走线长度、48 行针表、链接和 ZIP 下载摘要。

固定试题可运行 `& $python -I -B -X utf8 experiments/omp-base/exercise_task.py agent --model deepseek --build --revise`，将 `agent` 换成 `terminal` 可走终端路径。脚本为新任务自动提供测试确认，调用模型可能计费。模型选出的方案和首次失败位置可能不同。无本机固定试题交付物时，`test_inlet.py` 的原生回放测试会跳过。

### Agent 委托

每次通过标准输入提交一个 UTF-8 JSON 对象，标准输出为一个 JSON 对象，执行日志走标准错误。除了 PowerShell，也可直接调用 `python -I -B -X utf8 experiments/omp-base/banyu.py task agent`。

```powershell
$t = '{"action":"submit","request":"做块 STM32 主控板，接现有电源，能看供电状态。"}' | ./banyu.ps1 task agent | ConvertFrom-Json
@{action='answer'; id=$t.id; revision=$t.revision; answers=@{vin=12}; source='试题'} | ConvertTo-Json -Compress | ./banyu.ps1 task agent
@{action='status'; id=$t.id} | ConvertTo-Json -Compress | ./banyu.ps1 task agent
```

| `action` | 其他字段与行为 |
| --- | --- |
| `submit` | `request`。返回 `id`、`revision`、待答问题及支持的值 |
| `answer` | `id`、`revision`、`source`、`answers`。可跨轮补充或改值，保留各字段来源 |
| `status` | `id`。可在 `planning` 或 `building` 期间查询任务 |
| `plan` | `id`、`revision`。另需在本机启动指令上加 `--model deepseek`。成功返回接口表、负载和待确认方案 |
| `revise` | `id`、`revision`、`source`、`limits`。`limits` 需要 `side`、`reachMm`、`freeMm`、`plugWidthMm`、`plugDepthMm`。`side` 取与首版相反的 `left` 或 `right`，其余尺寸均为 mm。返回待本机确认的新任务 |
| `result` | `id`。通过复核后返回相对路径、检查摘要和未验证项 |

委托协议无批准、上传任意脚本、写原件或下单操作。本机用户需独立核对任务用途和接口表。范围仅为上表的全引出模块，原始描述只做有限冲突识别，暂不支持任意自然语言参数提取。J1 板端 1 正 2 地，J2 依次为 5 V、GND、3.3 V。VBAT 与 3.3 V 共网，不可另接电池。垂直插拔高度为合成输入，余量 5 mm。尚未验证实际线束、弯折、外壳、带载温升及功能，不放行打样。
