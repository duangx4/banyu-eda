# OMP 19.6.0 与 555 改版验证

2026-12-13，Windows x64。用 Bun 1.4.5 运行 Oh My Pi SDK，Python 3.12.7 读取 555 V1 存档 BOM，计算 R4 的标称值。依赖由 Node.js 24.15.0 附带的 npm 安装，禁用安装脚本。[工作单与命令](../../experiments/omp-base/README.md) · [架构与源码位置](../../experiments/omp-base/architecture.md) · [实跑 JSON](preview.json)

## 嘉立创副本实测

2026-12-13 在 Windows x64 上使用嘉立创EDA专业版及官方 CLI `4.1.128.eafc08c8`，执行两次 `exercise.py`。两次均使用 OMP 模拟模型和 `source=fixture` 测试确认，工程导出、改版、保存、重开和规则检查均由实际编辑器完成。[脱敏摘要](editor.json) · [复跑命令](../../experiments/omp-base/README.md)

| 工况 | 实际结果 |
| --- | --- |
| 4 秒预览 | 只读导出时尚无 `v2`。C3 为 1 µF，R4 从 1.5 MΩ 调至 3 MΩ，标称预测 4.158883 秒，误差约 3.97% |
| 测试确认 | 仅修改 R4 的阻值和料号。分别用三个独立会话完成基准导出、改副本、重开导出，三个会话均已关闭。再次确认被拒绝 |
| 独立验证 | V1、V2 各核对 60 个针脚和 21 个封装。原理图、PCB 与 BOM 一致，板框、位置、134 段走线和 15 个过孔不变。两版 ERC、严格 DRC 均为 0，Gerber 压缩包 CRC 通过，原始基准哈希不变 |
| 缺参、无法写入、禁止重布线 | 三项均未创建工程任务目录。缺参追问，写入工具未注册，重布线参数被拒绝 |
| 目标 10 秒 | 每次只导出一次基准副本，已核验候选无法满足 ±10% 误差要求。无 `review.json`、`plan.json` 或 `v2` |

两次记录位于本机 `native-replay/omp-preview-Vs7r3N/`、`native-replay/omp-preview-Lxh9v1/`。各自的 `awaiting_confirmation/` 保留审批、工程和验收文件，`blocked/` 留存 10 秒工况。`verification.json` 的 SHA-256 分别为 `88811a4daa1f06ad41a8b43945cc348e52f2d0fd6f8b7bf1ccee029d38049d5f` 和 `be610cc57ea91e5b8c1f7065dcb8318405b5e0352d9ecb30ae66ccee181e956f`。两个目录的板框和走线几何摘要相同。此次未打样或测量实物周期。

原有 `revise_timing.py` 正例复跑也通过，缺参在 `validate_request` 停止且会话数为零。记录在 `native-replay/omp-legacy-ready-20261213-1711/` 和 `native-replay/omp-legacy-missing-20261213-1709/`。

## 网关实测

2026-12-13，先请求 `gpt-6.2-astra`，再请求 `gpt-6.2-sol`。两组的 4 秒工况首轮均返回 HTTP 403，未取得返回模型标识、用量或工具调用。该轮没有打开工程，后续缺参及 10 秒工况未向网关发送。旧版 `timing_agent.py` 用同一网关请求 Astra 也返回 403。

初次记录在 `native-replay/omp-preview-MgXaJE/`、`native-replay/omp-preview-trwMwn/`，对照为 `native-replay/omp-legacy-control-20261213-1706/`。增加脱敏分类后按同样顺序用 `--case ready --fresh` 分别复测一次，记录在 `native-replay/omp-preview-tNl5tf/`、`native-replay/omp-preview-JHUAUU/`。两次返回均触发本地 `group-access` 分类。该分类依据错误信息中的分组关键词，具体拒绝原因待网关确认。2026-12-11 [原入口的成功记录](../model/README.md)与本次 OMP 试验分开统计。

## 本机程序测试

`transport.test.mjs` 9 项通过，使用构造的 SSE 响应，覆盖自定义输入、两轮工具返回、直接追问、候选不足、只有文字的成功声明、两轮分别发生模型替换、HTTP 错误和重复调用。`test_review.py` 9 项通过，覆盖缺参、候选不足、错误摘要和拒绝、跨任务复用、基准变化、需求或导出变化、编辑器版本变化、保存超时和 BOM 缺失。超时由测试构造。

## 存档 BOM 回放

两次运行均退出 `0`，每次新建五个内存会话。每个会话有两轮模拟请求，首轮返回预置工具调用，第二轮收到与 `tool_execution_end` 事件 ID 匹配的结果。每轮只提供 `banyu_preview_555`。两轮之间没有真实模型推理。

| 输入 | 程序判定 | Python 执行次数 | 第二轮可见的结果 |
| --- | --- | ---: | --- |
| 周期 4 秒，保留走线 | `awaiting_confirmation` | 1 | C3 为 1 µF，R4 原值 1.5 MΩ，候选 3 MΩ（RC0603FR-073ML）。标称预测 4.158883 秒，误差约 3.97% |
| 未指定目标周期 | `clarify` | 1 | 返回询问完整周期秒数的文字，无改版参数 |
| 周期 10 秒 | `blocked` | 1 | 当前候选无法满足 ±10% 要求，无提案 |
| 调用 `banyu_apply_555` | `unavailable` | 0 | OMP 报告工具不存在 |
| `preserveRouting: false` | `invalid_arguments` | 0 | OMP 指出该字段必须为 `true` |

第一次的 `native-replay/omp-preview-aurTzJ/result.json` 与按锁文件执行 `npm ci` 后的 `native-replay/omp-preview-bSWQF9/result.json` 字节一致。两次运行均在同一台机器上完成。报告 SHA-256 为 `17d9a7a89fd664169a9950b84c6fd060a4619c5e76778d8f9d12d1d669efedb3`（UTF-8、LF）。

测试只证明受限会话、参数校验、Python 调用和结果回传。本轮使用已有的候选清单及公式，未调用付费网关、未打开工程、未进行板级修改或实物测试。[旧入口的模型实测](../model/README.md)单独计数。

## 图形交付记录

[架构图](../../docs/omp-base.html)和[可编辑规格](../../docs/omp-base.architecture.json)由 Archify 2.16 校验。Chrome 对 1440×900、1600×1000、1920×1080、2048×1320 四种桌面尺寸的容纳检查均通过。另在 1440 和 390 像素宽度核对 12 个节点文字和 4 个视图切换，无横向溢出。目视检查 1440×900 浅色和 2048×1320 深色截图，节点文字、连线及结论均可见。

```text
diagram_type: architecture
output: docs/omp-base.html
specification_sha256: f658a1949153bac417d789c8b3ece2510eb0fc9371f21a0477ec2fb785ee0214
artifact_sha256: bee5cd3e19ba339afdab431375aaa12a6ce27ca6e7a1e87821f7760d279033a6
validation: 9/9 showcase, 0 errors, 0 warnings
visual_review: passed
correction_rounds: 0
```
