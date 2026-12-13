# 板语的 OMP 基座实验

首版使用 Oh My Pi 的 `createAgentSession()` 组装会话。模型只看到 `banyu_preview_555`。板语管理工程副本、本机确认和独立验收。[架构研究](architecture.md) · [交互架构图](../../docs/omp-base.html) · [实测记录](../../evidence/omp/README.md)

## 复跑

在赛项根目录执行。实测 Windows x64、Node.js 24.15.0、Bun 1.4.5、Python 3.12.7。安装依赖需要访问 npm，以下三项离线测试不需要模型账号或 EDA。`npm ci` 只处理本实验的依赖目录。

```powershell
npm.cmd ci --prefix experiments/omp-base --ignore-scripts --no-audit --no-fund
bun --no-env-file --no-install experiments/omp-base/probe.mjs
bun --no-env-file --no-install test ./experiments/omp-base/transport.test.mjs --timeout 18000
python -I -B -X utf8 experiments/omp-base/test_review.py -v
```

如果本机没有全局 Bun，或 Python 未加入 PATH，本机也可以通过以下命令运行。Bun 安装到忽略目录。

```powershell
npm.cmd install --prefix native-replay/omp-runtime --ignore-scripts --no-audit --no-fund --save-exact @oven/bun-windows-x64@1.4.5
$env:BANYU_PYTHON = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
$bun = './native-replay/omp-runtime/node_modules/@oven/bun-windows-x64/bin/bun.exe'
& $bun --no-env-file --no-install experiments/omp-base/probe.mjs
```

五项断言全部通过后退出码为 `0`，标准输出为 JSON，标准错误报告本次 `native-replay/omp-preview-*/result.json` 路径。失败时定位第一条不符合预期的断言。`unavailable` 和 `invalid_arguments` 是试验按错误内容归纳的状态，原始工具错误保存在 `error`。

后续命令中的 `bun` 和 `python` 可分别换成 `& $bun` 和 `& $env:BANYU_PYTHON`。通过 Python 启动 Bun 时可追加 `--bun $bun`。

## 嘉立创副本回放

使用版本匹配的嘉立创EDA专业版桌面端和官方 CLI。启动桌面端，确认 `lceda-pro doctor` 返回 `connected` 和 `versionMatch` 均为真。两条命令分别创建独立任务，不需要模型账号。

```powershell
bun --no-env-file --no-install experiments/omp-base/probe.mjs --fresh
python -I -B -X utf8 experiments/omp-base/exercise.py
```

第一条使用 OMP 模拟模型预置调用，4 秒工况停在 `awaiting_confirmation`。第二条在全新目录执行同样的五项预览，仅对这次运行产生的标准 4 秒样例给出 `fixture` 测试确认。随后用官方 CLI 写入 `v2`、保存重开、独立验收并尝试重复确认。退出码 `0` 和 `PASS: repeated approval refused` 表示验收通过且重复确认已拦截。`exercise.py` 不接受外部工程路径或模型回复。

## 真实模型入口

按[模型工作单](../../evidence/model/README.md)配置当前用户的网关凭据。`live.py` 读取已有的 `BANYU_MODEL_API_KEY` 或该网关的 Windows 凭据，通过标准输入管道交给本机 Bun。模型请求固定发往项目网关的 `/v1/responses`，发送需求、预览指令、工具定义及后续调用和结果。工程目录、完整 BOM、确认摘要和基准文件保留在本机。调用可能计费。

```powershell
python -I -B -X utf8 experiments/omp-base/live.py --model astra --fresh
python -I -B -X utf8 experiments/omp-base/live.py --model sol --fresh
python -I -B -X utf8 experiments/omp-base/live.py --model astra --fresh --request '走线不要动，把呼吸周期延长到 4.2 秒。'
```

前两条分别跑 4 秒、缺参、10 秒三个工况。可用 `--case ready`、`--case clarify` 或 `--case outside` 单独运行。每个工况最多两轮，任何一项失败时本组停止。检查实际响应的 `model`、`status`、用量、调用参数和返回的工具结果。自定义输入的 `passed` 只表示会话及已有工具结果通过程序检查，`reply_only` 表示仅收到文字，工程改版以独立验收文件为准。省略 `--fresh` 只读存档 BOM，不生成可确认方案。

## 本机确认

打开本次 `native-replay/omp-preview-*` 输出目录。模拟模型正例的子目录为 `awaiting_confirmation`，网关正例为 `ready`，自定义需求为 `custom`。检查 `review.json` 的原话、目标秒数、`allowedRefs`、料号、标称周期、误差、基准和导出摘要。确认与拒绝二选一，均使用审阅时的 `sha256`。以下示例由操作者输入路径和摘要。

```powershell
$task = Read-Host '本次待确认的子目录'
Get-Content -Encoding UTF8 (Join-Path $task 'review.json')
$digest = Read-Host '核对后输入方案摘要'
python -I -B -X utf8 experiments/omp-base/review.py $task --confirm $digest
```

拒绝时将 `--confirm` 换成 `--reject`。`decision.json` 独占创建，保留决定、来源、时间和方案摘要。确认后重新检查基准、导出、计划、版本和允许的 R4 变更。保存超时后保留现场，先检查副本和 `result.json`，再次执行需要新预览。此机制用于同一台受信任电脑上的版本核对和防止误操作，不能认证操作者身份。旧版 `revise_timing.py` 仍是直接执行测试的独立入口。

## 工作单

2026-12-13，P0 离线验证。检查 Oh My Pi 的完整 SDK 会话能否将一次工具调用交给板语的 Python 计算程序，把结果送回下一轮模型输入，并将可用工具限于只读预览。使用 OMP 自带的模拟模型预置调用。人工审查点是候选物料与改动范围，试验到此停止。

交付本目录的依赖清单、[只读工具](preview.mjs)、[Python 适配](preview.py)和[会话测试](probe.mjs)。输入来自 [555 需求](../../cases/555-r4/request.json)、[缺参需求](../../cases/555-r4/missing-period.json)、[已导出的基准 BOM](../../practice/555-breathing/native-checked/v1/BOM.csv) 和 [物料表](../../practice/555-breathing/design/parts.json)。10 秒、写入和重布线请求为构造输入。证据放在 [OMP 实验记录](../../evidence/omp/) 下。

| 工况 | 通过条件 |
| --- | --- |
| 目标 4 秒 | 预览将 R4 从 1.5 MΩ 改为 3 MΩ，预测周期约 4.158883 秒，停在待确认 |
| 缺少目标周期 | 返回追问，计算前停止 |
| 目标 10 秒 | 已核验物料无法满足 ±10% 误差要求，停止提案 |
| 请求写入 | 会话中只有预览工具，未注册的写入调用返回错误，预览程序也不执行 |
| 要求重布线 | 调用已注册工具但传 `preserveRouting: false`，参数校验须在执行 Python 前拒绝 |

P0 同时用 `transport.test.mjs` 模拟流式响应，核对两轮输入、返回模型、失败停止和自定义中文需求。真实模型另以 `live.py` 实跑，不能用模拟响应计入模型成绩。

P1 和 P2 用 `probe.mjs --fresh`、`exercise.py` 和 `test_review.py` 验证工程导出、确认和写入。缺参时不得打开项目，10 秒只能生成基准检查，拒绝、重复提交、摘要不匹配、版本变化或超时不得重复写入。正例按 [555 案例](../../cases/555-r4/README.md) 核对 60 个针脚、21 件物料、原理图与 PCB 网表、板框和走线、ERC、严格 DRC、Gerber 与基准哈希。证据在本次目录的 `preview.json`、`review.json`、`decision.json`、`result.json`、`verification.json` 和 `v1/`、`v2/` 中。只发布脱敏摘要。
