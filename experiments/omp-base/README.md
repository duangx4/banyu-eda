# 板语的 OMP 基座实验

首版使用 Oh My Pi 的 `createAgentSession()` 组装会话。板语注册硬件工具，保留工程副本、审批和独立验收的控制权。[架构研究与接入顺序](architecture.md) · [交互架构图](../../docs/omp-base.html) · [五项离线实测](../../evidence/omp/README.md)

## 复跑

在赛项根目录执行。实测 Windows x64、Node.js 24.15.0、Bun 1.4.5、Python 3.12.7。安装依赖需要访问 npm，运行试验不需要模型账号或 EDA。`npm ci` 只处理本实验的依赖目录。

```powershell
npm.cmd ci --prefix experiments/omp-base --ignore-scripts --no-audit --no-fund
bun --no-env-file --no-install experiments/omp-base/probe.mjs
```

如果本机没有全局 Bun，或 Python 未加入 PATH，本机也可以通过以下命令运行。Bun 安装到忽略目录。

```powershell
npm.cmd install --prefix native-replay/omp-runtime --ignore-scripts --no-audit --no-fund --save-exact @oven/bun-windows-x64@1.4.5
$env:BANYU_PYTHON = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
& './native-replay/omp-runtime/node_modules/@oven/bun-windows-x64/bin/bun.exe' --no-env-file --no-install experiments/omp-base/probe.mjs
```

五项断言全部通过后退出码为 `0`，标准输出为 JSON，标准错误报告本次 `native-replay/omp-preview-*/result.json` 路径。失败时定位第一条不符合预期的断言。`unavailable` 和 `invalid_arguments` 是试验按错误内容归纳的状态，原始工具错误保存在 `error`。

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

检查第二轮请求中的工具结果和每轮工具清单。无真实模型推理、嘉立创会话或工程改版。后续实跑需另存模型标识、原始需求、确认记录、独立读回和同版导出结果。
