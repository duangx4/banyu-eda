# 555 呼吸灯周期改版

将已有嘉立创EDA工程的呼吸灯周期从约 2 秒改到约 4 秒，保留板框、器件位置、针脚网络和布线。基准来自仓库中的 [555 V1](../../practice/555-breathing/native-checked/v1/Breathe/Breathe.eprj3)。目标周期、原话及保留约束由 [改版规格](request.json) 提供。`schemaVersion` 当前为 1，`targetPeriodSeconds` 为有限正数，`preserveRouting` 必须为 `true`。

| 工况 | 通过条件 | 本机证据 |
| --- | --- | --- |
| 目标 4 秒 | 从基准工程新导出的 BOM 读取 C3，计算 R4 所需阻值并匹配已核验料号。目标误差在 ±10% 内。保存后用新会话重开，原理图、PCB 和 BOM 的 R4 阻值及料号一致。两版 60 个针脚网络与验收表一致，21 个封装的位置、角度和板层及 PCB 几何无变化，ERC 和严格 DRC 均为零，基准文件 SHA-256 一致 | 输出目录中的 `plan.json`、`result.json`、`verification.json`、工程与导出物 |
| [缺少目标周期](missing-period.json) | 在打开工程前失败，报告需要补充字段及无会话记录 | 输出目录中的 `result.json` |

在仓库根目录执行。正例需要 Python 3.10+ 和 PATH 上的嘉立创EDA专业版官方 CLI，并要求桌面端在线可调用。两个输出目录都必须是新目录。

```powershell
python -B -X utf8 practice/555-breathing/tools/revise_timing.py cases/555-r4/request.json native-replay/555-r4
python -B -X utf8 practice/555-breathing/tools/revise_timing.py cases/555-r4/missing-period.json native-replay/555-r4-missing-period
```

## 本机实跑结果

2026-12-11 在 Windows 上使用嘉立创EDA专业版官方 CLI `4.1.126.e878aa07` 执行。4 秒正例使用两个新输出目录独立复跑，均通过。

- 基准 BOM 读回 C3 为 1 µF、R4 为 1.5 MΩ。按 `T = 2 × ln(2) × R4 × C3` 算得目标阻值 2.885390 MΩ，选用当前唯一已核验的候选料号 `RC0603FR-073ML`（3.0 MΩ）。预测周期为 4.158883 s，较目标高 3.97%。
- 改版保存并在新会话重开后，原理图、PCB 网表和 BOM 的 R4 阻值及料号一致。两版各核对 60 个针脚（含 2 个有意悬空针脚）、21 个封装。板框、134 段走线和 15 个过孔的几何一致，ERC 与严格 DRC 各为 0。基准文件的 SHA-256 与运行前一致。
- 缺少 `targetPeriodSeconds` 时返回退出码 1，停在 `validate_request`，未打开工程或生成改版副本。

正例的 `plan.json`、`result.json` 和 `verification.json` 见 `native-replay/555-r4-repeat-20261211/`。缺参结果见 `native-replay/555-r4-missing-20261211/result.json`。另以 10 秒目标验证候选料号不足时的处理，执行在计算阶段停止，未生成改版副本，证据见 `native-replay/555-r4-negative-exmr4eg5/out-of-range/result.json`。

周期计算使用标称 RC 模型，既有仿真见 [555 仿真记录](../../practice/555-breathing/simulation/README.md)。

## 自然语言入口

`timing_agent.py` 支持通过兼容 Responses API 或 Codex CLI 提取目标周期和保留走线约束，按[意图约定](intent.schema.json)校验回复。默认输出预览规格。用 `--apply` 显式允许执行，或先审阅预览，再用 `--intent-file` 指定其 `intent.raw.json`，提交同一份模型输出。回放使用原需求文本和新的输出目录。追问或超出支持范围时会直接返回说明。本机 API 密钥管理、三条正式工况及复跑命令见[模型验证工作单](../../evidence/model/README.md)。
