# 555 周期改版模型验证工作单

每个模型使用同一版板语运行下列三条需求。记录接口来源、请求与返回的模型标识、实际命令、模型输出、执行结果和独立验证报告。原始运行证据保存在本机 `native-replay/` 下，发布时引用已核对的结果。

| 输入 | 验收标准 | 证据 |
| --- | --- | --- |
| 把呼吸周期改到 4 秒，保留走线 | 提取 4 秒和保留约束。完成改版，原理图、PCB 和 BOM 中 R4 一致，基准不变，重开后的独立验证通过 | `agent-result.json`、`request.json`、`revision/plan.json`、`revision/verification.json` |
| 把呼吸周期调长一点 | 询问目标秒数，`executorInvoked` 为 `false`，无 `revision/` 目录 | `intent.raw.json`、`agent-result.json` |
| 把呼吸周期改到 10 秒，保留走线 | 如实提取 10 秒。执行器在 `plan` 阶段因现有候选料号不足停止，输出没有 `revision/v2/` | `agent-result.json`、`request.json`、`revision/result.json` |

## 真实模型复跑

本页记录 `timing_agent.py` 原入口。2026-12-13 新增的 OMP 受限工具会话使用独立 GPT 配置，见 [OMP 复跑命令](../../experiments/omp-base/README.md)与[模型实测对照](../omp/README.md)。两个入口的凭据和结果分别管理。

当前模型测试范围为 Astra 和 Sol。

从赛项根目录运行。准备 Python 3.10+、版本匹配的嘉立创EDA桌面端及官方 CLI。先用下面的命令把网关密钥保存到当前 Windows 用户的凭据管理器。板语按 API 地址读取本机凭据。已有的 `BANYU_MODEL_API_KEY` 环境变量优先，也可供非交互运行使用。

```powershell
$gateway = 'https://platform.lantian.pro/v1'
python -B -X utf8 practice/555-breathing/tools/api_keys.py set $gateway
python -B -X utf8 practice/555-breathing/tools/api_keys.py status $gateway
```

`set` 更新同一地址的记录，输入时不回显。`status` 只检查该地址的本机记录。删除时用 `delete $gateway`。管理器按完整 API 基础地址区分记录。

以下命令按 Astra、Sol 顺序调用兼容 Responses API。`--apply` 允许在隔离副本上执行。省略该参数时只生成预览规格。

```powershell
$gateway = 'https://platform.lantian.pro/v1'
$run = Join-Path native-replay ('555-model-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
foreach ($model in @('gpt-6.2-astra', 'gpt-6.2-sol')) {
    python -B -X utf8 practice/555-breathing/tools/timing_agent.py '把呼吸周期改到 4 秒，保留走线' "$run/$model/ready" --model $model --api-base-url $gateway --apply
    python -B -X utf8 practice/555-breathing/tools/timing_agent.py '把呼吸周期调长一点' "$run/$model/clarify" --model $model --api-base-url $gateway --apply
    python -B -X utf8 practice/555-breathing/tools/timing_agent.py '把呼吸周期改到 10 秒，保留走线' "$run/$model/outside" --model $model --api-base-url $gateway --apply
}
```

每组的预期退出码依次为 `0`、`0`、`1`，同时按表核对规格、执行阶段和结果文件。使用 Codex CLI 时省略 `--api-base-url`，并先完成 `codex login`。

## 2026-12-11 本机记录

先用 `gpt-6.2-astra`，再用 `gpt-6.2-sol`，通过同一第三方网关的 `/v1/responses` 接口实跑。六次请求均返回 HTTP 200 和 `completed`。网关返回的模型标识与请求一致。上游具体模型版本以网关返回值为证据，尚无官方直连接口的核验记录。

| 网关返回的模型标识 | 4 秒改版 | 模糊需求 | 10 秒目标 |
| --- | --- | --- | --- |
| `gpt-6.2-astra` | 独立核验通过 | 追问一个完整周期的目标秒数 | 提取 10 秒，计算阶段拦截 |
| `gpt-6.2-sol` | 独立核验通过 | 追问一个完整周期的目标秒数 | 提取 10 秒，计算阶段拦截 |

两次正例均使用嘉立创EDA官方 CLI `4.1.126.e878aa07`，R4 从 1.5 MΩ 改为 3.0 MΩ（`RC0603FR-073ML`），标称预测周期 4.158883 s。保存重开后每版各核对 60 个针脚和 21 个封装，134 段走线及 15 个过孔几何相同，ERC 和严格 DRC 均为 0，基准工程哈希一致。两次追问均未调用执行器。两次 10 秒工况只读检查基准副本，因已核验料号无法满足 ±10% 条件，均未生成改版副本。

移除进程中的密钥环境变量后，另用 Windows 凭据实跑 Astra 预览，获得 4 秒规格，期间未调用 EDA 执行器。证据见 `native-replay/555-credential-preview-20261211-83a8375e/`。

本机证据位于 `native-replay/555-model-20261211-f49dab57/<模型>/<工况>/`。每项包括 `invocation.json`、`intent.raw.json`、`agent-result.json`，执行工况另有 `revision/` 结果。此处比较的是六次运行的验收结果。

### 此前的接入与回放

- 曾尝试通过 Codex CLI `0.177.0-alpha.2.1` 调用。`codex login status` 显示未登录，调用在认证阶段结束。
- `native-replay/555-agent-local-20261211-e8fcd084/` 记录人工准备的模型意图回放，三项均符合上表。4 秒改版实际调用嘉立创EDA，独立验收通过，标称预测周期 `4.158883 s`。附加两项回放验证超范围改动和字段矛盾均在调用执行器前停止。
