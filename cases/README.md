# 赛事案例目录

三个案例均有输入、命令和验收记录。第三案可从 TOML 和嘉立创器件库重建基线。各案的程序检查、模型调用和实物验证分别记录。

[三案复跑与实测](../evidence/omp/toolchain/case-replay.md) · 在仓库根目录运行 `python -I -B -X utf8 tools/replay_cases.py --build`，使用嘉立创 EDA 专业版与固定测试输入，依次验证三案及反例。每次运行保留独立的 `native-replay/cases-*/index.json`。

| 案例 | 目标 | 当前状态 |
| --- | --- | --- |
| [555 R4 改版](555-r4/README.md) | 在已有原生工程副本上修改 R4，完成电气计算、原理图/PCB/BOM 核对和保存重开 | Astra 和 Sol 各通过 4 秒改版、模糊输入追问和 10 秒拦截三项验证 |
| [J2 接口改版](j2-connector/README.md) | 替换电池连接器，验证逐针极性、封装、线束、安装和外壳包络 | 已保存重开并通过三个测试工况，实际线束和外壳输入待确认 |
| [双路指示板供电改版](boardkit/README.md) | 仅将 AUX 从 0.30 加宽至 0.45 mm，复核非目标网络 | 7 件、15 脚，其他 10 段线和 4 孔不变，原生复验通过。选错网络会停止 |

[B05 记录仪](../evidence/banyu-bench/B05/README.md)作为已有工程的改版基准。[STM32 主控板](boardkit/core.toml)作为通用工具集成验收，二者不重复计入第三案。

另设[终端直用与 Agent 委托对照](../evidence/omp/toolchain/terminal-pilot.md)，用同一组 STM32 需求检查多轮确认、工程交付和电源入口换边。开发者合成试题已通过，真人独立试用待执行。产品试用与以上三项参赛案例分别记录。

正式案例完成后，每个目录应包含输入说明、结构化改版规格、运行命令、预期结果、实际结果和证据索引。历史练习资料保存在 [555 呼吸灯板](../practice/555-breathing/README.md)。
