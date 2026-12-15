# 板语的 OMP 基座实验

板语使用 Oh My Pi 的 `createAgentSession()` 组装会话。[组合审板](banyu.py)按工程开放夹角、参考铜和阻焊检查。`live.py` 保留单工具基准，默认预览 555 呼吸灯周期，`--task j2` 预检[侧插接口](#j2-侧插工作单)，`--task x1` 只读审板，`--task pcb` 选择一项[受控 PCB 改版](PCB.md)。[架构研究](architecture.md) · [架构图](../../docs/omp-base.html) · [实测记录](../../evidence/omp/README.md)

## 组合审板与统一确认

在赛项根目录运行。离线模式按需求和上一步结果选检查。加 `--model astra` 或 `--model sol` 后使用下文 GPT 配置和 Bun，发送题面与检查计数，可能计费。Bun 按 PATH、`native-replay/omp-runtime`、`native-replay/omp-research-19.6.0` 的顺序查找。模型只能选择只读检查。部署机须有[对应冻结工程和归档](../../evidence/omp/toolchain/README.md)，公开测试可单独运行。

```powershell
python -I -B -X utf8 experiments/omp-base/banyu.py --board C.10 '检查电源线的直角，给我一个改法'
python -I -B -X utf8 experiments/omp-base/banyu.py --board C.11 '只读检查电源线的直角'
python -I -B -X utf8 experiments/omp-base/banyu.py --board 555-B '全板检查'
```

本机提案会显示 12 位编号。`python -I -B -X utf8 experiments/omp-base/banyu.py --review <编号>` 展示实际请求与方案，输入“确认”后才改新副本，其他输入取消本次操作。`--reject <编号>` 可永久拒绝。原有 555、J2 和 PCB 提案也可用 `reviewSha256` 的前 12 位或完整摘要。编号须唯一，确认始终核对完整摘要。每份提案只能接受或拒绝一次，保留原有脚本命令兼容旧工作单。`--confirm-test` 仅用于 C.10 副本联调，要求完整摘要，来源记录为 `agent-test`。

## 复跑

在赛项根目录执行。实测 Windows x64、Node.js 24.15.0、Bun 1.4.5、Python 3.12.7。安装依赖需要访问 npm，以下四组离线测试不需要模型账号或 EDA。`npm ci` 只处理本实验的依赖目录。B05 使用 [PCB 检查依赖](../../practice/B05/CriticalPaths.md)，包括 NetworkX 3.6.1 和 Shapely 2.1.2，减孔候选测试还需 [NumPy 和 Numba](../../practice/B05/RevB.md)。缺少 X1 本机归档时，相关的 Bun 和 Python 集成测试会跳过。跳过的项目不计入工程复核成绩。

```powershell
npm.cmd ci --prefix experiments/omp-base --ignore-scripts --no-audit --no-fund
bun --no-env-file --no-install experiments/omp-base/probe.mjs
bun --no-env-file --no-install test ./experiments/omp-base/transport.test.mjs --timeout 30000
python -I -B -X utf8 -m unittest discover -s experiments/omp-base -p 'test_*.py' -v
python -B -X utf8 -m unittest discover -s practice/B05 -p 'test_*.py' -v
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

`--profile gpt` 使用当前 Windows 用户为同一网关单独保存的 GPT 凭据。首次配置或更换密钥时执行 `set`，在隐藏输入提示中填写密钥。`status` 只检查本机状态。`--list-models` 只查询 `/v1/models`，仅返回符合格式的 GPT 标识，不能证明某个模型可以调用工具。

```powershell
$gateway = 'https://platform.lantian.pro/v1'
python -I -B -X utf8 practice/555-breathing/tools/api_keys.py set $gateway --profile gpt
python -I -B -X utf8 practice/555-breathing/tools/api_keys.py status $gateway --profile gpt
python -I -B -X utf8 experiments/omp-base/live.py --profile gpt --list-models
```

| 配置 | `--model astra` | `--model sol` | 凭据来源 |
| --- | --- | --- | --- |
| `--profile gpt` | `gpt-6.3-astra` | `gpt-6.2-sol` | 独立 GPT 记录，缺失即停止 |
| 省略 `--profile` | `gpt-6.2-astra` | `gpt-6.2-sol` | [默认配置](../../evidence/model/README.md)，优先 `BANYU_MODEL_API_KEY`，其次为原网关记录 |

GPT 配置也可用 `--model` 明确指定完整 GPT 标识。不会自动切换模型。`live.py` 通过标准输入管道将凭据交给本机 Bun。模型请求固定发往项目网关的 `/v1/responses`，发送需求、任务指令和工具定义。555 在第二轮回传预览工具结果。X1 每题只有一轮。工程目录、完整 BOM、确认摘要和基准文件保留在本机。调用可能计费。自定义 `--request` 原文会发往网关，请勿包含私有资料。

```powershell
python -I -B -X utf8 experiments/omp-base/live.py --profile gpt --model astra --fresh
python -I -B -X utf8 experiments/omp-base/live.py --profile gpt --model sol --fresh
python -I -B -X utf8 experiments/omp-base/live.py --profile gpt --model astra --fresh --request '走线不要动，把呼吸周期延长到 4.2 秒。'
```

前两条分别跑 4 秒、缺参、10 秒三个工况。可用 `--case ready`、`--case clarify` 或 `--case outside` 单独运行。每个工况最多两轮，任何一项失败时本组停止。检查实际响应的 `model`、`status`、用量、调用参数和返回的工具结果。自定义输入的 `passed` 只表示会话及已有工具结果通过程序检查，`reply_only` 表示仅收到文字，工程改版以独立验收文件为准。省略 `--fresh` 只读存档 BOM，不生成可确认方案。

## J2 侧插工作单

2026-12-14。`--task j2` 每题只允许调用一次 `banyu_preview_j2`。模型按题面提取 PHR-2 的针序和 +Y 内壁距 1 脚的毫米数。模型会话结束后，[本机程序](j2_review.py)对照 [V1 基准](../../cases/j2-connector/README.md)的 BOM、两份网表和[构造插拔包络](../../cases/j2-connector/verification-fixture.json)。该入口只支持明确声明的测试工况，固定侧插候选 `S2B-PH-K-S(LF)(SN)`。自定义输入沿用[题面格式](j2_cases.json)，可交换字段顺序。缺参应追问，重复、矛盾或无法核对的字段不会产生可确认方案。

| 工况 | 预期结果 |
| --- | --- |
| `ready` | 1 脚 BAT、2 脚 GND，内壁 14.25 mm。插拔包络止于 13.25 mm，净距 1 mm，等待确认 |
| `reversed` | 逐脚列出板端和线束网络，两脚均不匹配，拦截 |
| `interference` | 内壁 12.25 mm，侵入 1 mm，拦截。净距非负但低于 0.5 mm 也拦截 |
| `clarify` | 针序和内壁位置缺失，直接追问，不开工程 |

在赛项根目录运行。前两条使用模拟模型，第二条只对本次新建的正例作测试确认，要求嘉立创与 CLI `4.1.128.eafc08c8` 已连接。后两条使用真实网关，停在预检。无全局 Bun 时按本页开头说明设置 `BANYU_PYTHON`，Python 入口追加 `--bun $bun`。

```powershell
bun --no-env-file --no-install experiments/omp-base/probe_j2.mjs
python -I -B -X utf8 experiments/omp-base/exercise_j2.py
python -I -B -X utf8 experiments/omp-base/live.py --profile gpt --task j2 --model astra
python -I -B -X utf8 experiments/omp-base/live.py --profile gpt --task j2 --model sol
```

人工执行时，先在正例任务的 `review.json` 核对原话、针序、料号、净距及方案摘要。主板布线和孔位保留，原理图会按功能分区并隐藏导入元数据。`python -I -B -X utf8 experiments/omp-base/j2_review.py $task --confirm $digest` 仅创建新副本。拒绝时使用 `--reject`。每次确认只用一次。执行前复查源文件、基准、程序和工况，执行后重开，核对两份网表、BOM、封装、板框和走线、ERC、严格 DRC 和制版包。[联调证据与离线复算](../../evidence/omp/README.md#j2-双模型与原生副本)

## X1 审板工作单

2026-12-13。交付 [OMP 只读工具](x1.mjs)、[归档复核和中文建议](x1_review.py)、[四条通用题面](x1_cases.json) 和 [离线核对程序](compare_x1.py)。[验收记录](../../evidence/omp/README.md)和[脱敏摘要](../../evidence/omp/x1.json)分开记录模型调用与本机检查。

内置 B、C.2 和 C.3 的本机归档摘要，目录见 [x1_review.py](x1_review.py)。下列命令只用本机 Python，不需要凭据。省略 `--text` 输出含完整测量的 JSON，留在本机。

```powershell
python -I -B -X utf8 experiments/omp-base/x1_review.py B --text
python -I -B -X utf8 experiments/omp-base/x1_review.py C.2 --text
python -I -B -X utf8 experiments/omp-base/x1_review.py compare --text
python -I -B -X utf8 experiments/omp-base/x1_review.py C.3 --text
python -I -B -X utf8 experiments/omp-base/x1_review.py C.3 --angles --text
python -I -B -X utf8 experiments/omp-base/x1_review.py sdio_diff --text
```

加 `--angles` 或在 X1 审板需求中指定“锐角”可复核同层同网汇合点。文字列出内层和过孔，JSON 的 `angles` 包含全部命中。见[测量方法](../../practice/B05/BoardCheck.md#同网锐角)。

模型按 Astra、Sol 顺序分别跑全组。在 `--task x1` 后加 `--case b`、`c2`、`compare` 或 `clarify` 可单独运行原四题。`--request` 也可点名 C.3，或对照 C.2 和 C.3。`compare` 保留原 B 与 C.2 的对照。自定义问题选择同一份固定检查表，暂不支持任意工程和自定义检查规则。

```powershell
python -I -B -X utf8 experiments/omp-base/live.py --task x1 --profile gpt --model astra
python -I -B -X utf8 experiments/omp-base/live.py --task x1 --profile gpt --model sol
$astra = Read-Host 'Astra 本次输出目录'
$sol = Read-Host 'Sol 本次输出目录'
python -I -B -X utf8 experiments/omp-base/compare_x1.py $astra $sol
```

| 工况 | 通过条件 |
| --- | --- |
| `b` 和 `c2` | 各选中指定版本一次。会话结束后仅复算该版，给出 SDIO、回流、晶振、CAN 和电源检查建议 |
| `compare` | 只调用一次 `compare`。复算两版，区分已改善和遗留项，按 C.2 当前情况排序 |
| `clarify` | 追问版本，不读板。直接追问为 `reply_only`，参数为 `null` 的本机追问为 `clarify` |
| 边界 | 错版、额外参数、写入工具、仅文字声称已检查、摘要变化或缺文件均不能得到 `reviewed` |

`--fresh` 只适用于 555。X1 不打开编辑器，不生成确认文件。每组的 `result.json` 留在忽略目录 `native-replay/omp-preview-*/`。核对程序重新读取冻结归档，核对题面、模型、单轮工具参数、测量、结论和建议。`--output` 可新建仅含版本、模型、结果文件摘要、状态、调用次数和用量的验收 JSON。

## 555 模型对照

在确认前，用 [compare_live.py](compare_live.py) 离线核查两次完整的 `--fresh` 记录。输入为各自 `result.json` 所在目录。程序核对三条题面、工具参数、响应模型、会话关闭状态、BOM 和审批绑定，并从导出物复算 4 秒与 10 秒的结果。重复模型、仅有存档 BOM、已经处理过的方案或摘要变化会导致失败。摘要默认打印到终端，可用 `--output` 新建文件。实测见 [live.json](../../evidence/omp/live.json)。

```powershell
$astra = Read-Host 'Astra 本次运行目录'
$sol = Read-Host 'Sol 本次运行目录'
python -I -B -X utf8 experiments/omp-base/compare_live.py $astra $sol
```

## PCB 改版与本机确认

可选择 C 基线的 `c22`、C.1 的 `bypass` 或 C.2 的 `sdio`。每项使用本地冻结归档，具体目录和摘要见 [pcb_review.py](pcb_review.py)。缺少对应原生工程或导出会停止。模型只选择一项预览，结束会话后才在本机生成具体计划。自定义需求原文会发往网关，私有资料请留在本机。下面两条命令分别演示离线和模型入口，每条生成独立任务。

```powershell
python -I -B -X utf8 experiments/omp-base/pcb_review.py --preview sdio
python -I -B -X utf8 experiments/omp-base/live.py --profile gpt --model astra --task pcb --request '预览 C.2 的 SDIO 走线优化。'
```

核对输出 `directory` 下 `review.json` 的需求、版本、改动范围和候选目录。选择确认或拒绝。两者都会独占本次决定，超时或失败需重新预览。确认时需本机 `4.1.128.eafc08c8` 编辑器与 CLI 连接正常。

```powershell
$task = Read-Host '本次 PCB 预览的 directory'
Get-Content -Encoding UTF8 (Join-Path $task 'review.json')
$digest = Read-Host '核对后输入 sha256'
python -I -B -X utf8 experiments/omp-base/pcb_review.py $task --confirm $digest
```

拒绝时把 `--confirm` 改为 `--reject`。成功记录为 `result.json` 的 `stage=verified`，在 `native-replay/<candidate>/` 查看 `BanyuX1-RevC.*.zip`、`eco.json` 及原生工程。联调使用 `--confirm-test` 和一次性的本机摘要，记录来源为 `agent-test`，与操作者的 `local-cli` 分开。两种来源均需完整复算方案，模型没有确认入口。

完整测试可运行 `python -I -B -X utf8 experiments/omp-base/exercise_pcb.py`。可选 `--bun $bun` 和 `--case sdio`。脚本只确认刚创建的标准模拟样例，每项会在真实编辑器创建一个新副本，关闭重开验收并检查重复确认被拒绝。真实模型的四个工况使用 `live.py --profile gpt --model astra --task pcb` 和 `--model sol` 分别运行，均不写板。证据复核命令见[实测记录](../../evidence/omp/README.md)。

## 连续改版

以刚通过验收的 SDIO 任务目录 `$task` 为例。每次从上一项的 `directory` 读取确认、原生工程和导出物，另建新任务。只传任务目录给本机程序，避免把目录写进 `--request`。指定上一步时，需求中不要另指定固定版号。下列命令分别只读复核、在本机预览，或经模型选择再预览。两种预览会创建不同的独立任务。

```powershell
python -I -B -X utf8 experiments/omp-base/x1_review.py candidate --from-task $task --text
python -I -B -X utf8 experiments/omp-base/pcb_review.py --preview can --from-task $task
python -I -B -X utf8 experiments/omp-base/live.py --profile gpt --model sol --task pcb --request '继续预览 CAN 差分走线和终端支路优化。' --from-task $task
```

检查新 `review.json`，按上节单独确认或拒绝。成功后改用新目录继续下一项。`can`、`buck`、`crystal` 也可分别从冻结 C.3 启动，每项每条历史只执行一次。版次按步数递增，请同时核对操作名、任务与 PCB 摘要。`c22`、`bypass`、`sdio` 的基线分别固定为 C、C.1、C.2。旧版测试目录保留原状，缺少交接记录时请使用对应的冻结基线。缺少已授权的本机工程时无法复跑原生改版。

```powershell
python -I -B -X utf8 experiments/omp-base/live.py --profile gpt --model astra --task x1 --request '复核上一步候选。' --from-task $task
python -I -B -X utf8 experiments/omp-base/compare_chain.py $task
```

最后一条用于每步均由真实模型选择的任务，沿父任务回查原始题面、单次工具调用、确认记录、工程、评审包和复测数据。默认不连接模型或编辑器。失败的任务保留诊断文件，不能接续。

`compare_chain.py` 另有三个可选参数。`--reviews $astra $sol` 按顺序读取两次 `复核上一步候选。` 的模型运行目录，核对选版、调用、测量和答复。`--reopen` 调用真实编辑器，另建目录解压最终评审包并重新导出，检查原生工程、BOM、Gerber 绘图指令、钻孔和各步关键指标。`--output` 新建不含路径和坐标的 JSON 摘要。[本次完整命令与结果](../../evidence/omp/README.md#连续改版)。

## 555 本机确认

打开本次 `native-replay/omp-preview-*` 输出目录。模拟模型正例的子目录为 `awaiting_confirmation`，网关正例为 `ready`，自定义需求为 `custom`。检查 `review.json` 的原话、目标秒数、`allowedRefs`、料号、标称周期、误差、基准和导出摘要。确认与拒绝二选一，均使用审阅时的 `sha256`。以下示例由操作者输入路径和摘要。

```powershell
$task = Read-Host '本次待确认的子目录'
Get-Content -Encoding UTF8 (Join-Path $task 'review.json')
$digest = Read-Host '核对后输入方案摘要'
python -I -B -X utf8 experiments/omp-base/review.py $task --confirm $digest
```

拒绝时将 `--confirm` 换成 `--reject`。`decision.json` 独占创建，保留决定、来源、时间和方案摘要。确认后重新检查基准、导出、计划、版本和允许的 R4 变更。保存超时后保留现场，先检查副本和 `result.json`，再次执行需要新预览。此机制用于同一台受信任电脑上的版本核对和防止误操作，不能认证操作者身份。旧版 `revise_timing.py` 仍是直接执行测试的独立入口。

## 555 工作单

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
