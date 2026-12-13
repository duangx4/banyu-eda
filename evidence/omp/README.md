# OMP 19.6.0 只读工具验证

2026-12-13，Windows x64。用 Bun 1.4.5 运行 Oh My Pi SDK，Python 3.12.7 读取 555 V1 存档 BOM，计算 R4 的标称值。依赖由 Node.js 24.15.0 附带的 npm 安装，禁用安装脚本。[工作单与命令](../../experiments/omp-base/README.md) · [架构与源码位置](../../experiments/omp-base/architecture.md) · [实跑 JSON](preview.json)

## 结果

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

[架构图](../../docs/omp-base.html)和[可编辑规格](../../docs/omp-base.architecture.json)由 Archify 2.16 校验。Chrome 对 1440×900、1600×1000、1920×1080、2048×1320 四种桌面尺寸的容纳检查均通过。另在 1440 和 390 像素宽度核对 12 个节点文字和 4 个视图切换，无横向溢出。生成了截图，当前会话缺少图像读取能力，未做目视判断。

```text
diagram_type: architecture
output: docs/omp-base.html
specification_sha256: e5aa2846aec326c1d12f67de45306f5b84fddfa125949c3bbae48297f74256d6
artifact_sha256: cd6c3acbc07c47a0acd9d9d49cc09a021c03e4988048791a4359be73b624700b
validation: 9/9 showcase, 0 errors, 0 warnings
visual_review: skipped (image reader unavailable)
correction_rounds: 1
```
