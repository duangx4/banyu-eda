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

## 复跑

在赛项目录按 [BoardKit 安装说明](../../../cases/boardkit/README.md) 和 [OMP 运行说明](../../../experiments/omp-base/README.md) 准备依赖。下面两条命令只做离线接单，各用独立目录，预期 `revision=3`、`status=ready`。

```powershell
$python = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
& $python -I -B -X utf8 experiments/omp-base/exercise_task.py terminal
& $python -I -B -X utf8 experiments/omp-base/exercise_task.py agent
& $python -I -B -X utf8 -m unittest discover -s experiments/omp-base -p test_task.py -v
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
| `result` | `id`。通过复核后返回相对路径、检查摘要和未验证项 |

委托协议无批准、上传任意脚本、写原件或下单操作。本机用户需独立核对任务用途和接口表。范围仅为上表的全引出模块，原始描述只做有限冲突识别，暂不支持任意自然语言参数提取。J1 板端 1 正 2 地，J2 依次为 5 V、GND、3.3 V。VBAT 与 3.3 V 共网，不可另接电池。垂直插拔高度为合成输入，余量 5 mm。尚未验证实际线束、弯折、外壳、带载温升及功能，不放行打样。
