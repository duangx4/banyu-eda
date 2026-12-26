# M11.4　普通工程副本差异

2026-12-26，使用 [SDK 用例](../../../tests/stdio/check_changes.py)、[并发保存模拟](../../../tests/review/test_changes.py) 和[手工标注规格](../../../tests/fixtures/indicators/expected.json)。运行环境、包摘要和日志位置见[协议检查](04-protocol.md)。

```powershell
python -B -X utf8 -m unittest discover -s tests/review -v
python -I -B -X utf8 tests/stdio/check_changes.py
```

## 结果

| 工况 | 观察 |
|---|---|
| C01 普通目录 | 无参 unavailable，无票据 unverified。传 baseline 后可比较，绑定保持候选。拒绝绝对路径、上级路径、空串和自身 |
| C02 两向正确 | 5V_IN 的 trace-5v-feed、3V3_IN 的 trace-3v3-feed 各自在顶层从 6 变为 10 mil。各命中一段，越界和漏改均为零 |
| C03 越界 | 两个反向错例都为一处越界、一处漏改，按保存的默认下限推算均为 0 违规。另测放宽规则、解除 J1 锁定、换网和增加 BOM.csv，均可定位 |
| C04 错版与未知 | 同名不同 PCB UUID 被拒，重建 ID 标为 unmatched。原理图或拼板改动、额外换行及被删除的历史记录进入文件差异。比较中修改原版、副本或 BOM 均返回 stale，无旧结果。105 项差异保留总数，显示 100 项 |

本机补充读取 M10 的 045137Z 历史文件。mixed 列出 ie273 从 4 加宽至 8 mil 和 TRACK 规则变化，fixed 列出 ie273、ie286 均从 4 至 8 mil。两例的 Breathe.eprj3 与 pcb/Breathe.epcb2 均有未解释的文件差异，读取前后清单不变。没有本轮原生 DRC 结果。

## 适用范围

[比较器](../../../src/banyu/review/changes.py) 对照四项身份、完整工程清单和生效记录，以文档、图元类型和 ID 匹配。对已匹配变更另核对剩余日志，头、历史或未解析内容有变化时列入 unresolvedFiles。原理图、配置和根目录 BOM.csv 仅核对文件变化。两边都无 BOM 时没有独立导出核对，其他附件未覆盖。新旧 BOM 摘要另列，不改变 M10 工程指纹。超过 1024 字节的单条内容以摘要替代。

当 changes 中的图元、网络、层、字段和前后值与指定任务一致且没有其他差异，独立测试才计为命中。MCP 始终返回未评估授权、暂停交付和未批准生产。上述范围验证仅为合成工程与历史文件读回。实际改板、原生两轮 ERC/DRC、逐脚与 BOM 导出核对仍待 M11.5。
