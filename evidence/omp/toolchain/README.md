# X1 电源直角组合调用与独立复验

2026-12-15，在 Windows x64、Python 3.12、Bun 1.4.5、Oh My Pi 19.6.0 和嘉立创 EDA 专业版及 CLI `4.1.128.eafc08c8` 上运行。目标是让同一句需求在有问题和无问题的板上走不同路径，改版后必须独立重开检查。[入口](../../../experiments/omp-base/banyu.py) · [安装与本机确认](../../../experiments/omp-base/README.md) · [原专项工作单](../../../practice/B05/RevC11.md)

## 运行结果

题面为“检查电源线的直角，给我一个改法”。版本由宿主单独绑定。模型接收题面、工具说明与计数。模型只负责选择检查，改线几何来自已审查的 C.11 固定方案。两次副本运行均在模型会话外使用一次性 `agent-test` 联调确认。测试确认不表示用户正式批准生产。

| 输入 | 选择记录 | 本机结果 |
| --- | --- | --- |
| C.10，`gpt-6.3-astra` | 4 轮。夹角 → 参考铜 → 阻焊 → 结束 | 命中 3 处，预览，测试确认后写新副本，解压重开通过 |
| C.11，`gpt-6.3-astra` | 2 轮。夹角 → 结束 | 0 处，无方案、无写入 |
| C.10，离线规则 | 夹角 → 参考铜 → 阻焊 | 另一份新副本重开通过。另建一次预览，验证按短编号拒绝 |
| 555 Rev B，离线全板检查 | 夹角 → 阻焊 | 87 段线、9 个过孔，目标直角 0 处，锐角 1 对，顶层 GND 孔环与阻焊开口相交 1 处 |

X1 在顶层拆 7 段、加 6 段，仅改 USB_5V 和 VCC_3V3。重新读取 99 件、356 脚、73 网、784 段线和 208 孔。原理图、BOM、孔位及其余网络保持不变。ERC、严格 DRC 八组为零。独立解压重开核对 4 份原生文件、BOM、16 份归一化制造文件和改版测量，4 个重开会话均关闭。

按同层同网的双臂折角统计，排除顶层钢网开口与过孔中心后，目标直角 3 → 0。全板锐角 21 → 20 对，无新增。按 X1 既有工况排除本网络过孔中心 0.65 mm 范围，107 组外层网络与层组合的中心线和全线宽投影均无新增参考铜缺口。USB_5V 顶层缺口长度 0.99658 → 0.28906 mm，面积 0.26880514 → 0.20750509 mm²。基线已有 63 组存在全线宽缺口，不能将增量复核通过解释为全板无缺口。

555 过孔中心 (36.0, 9.0) mm 的孔环至顶层阻焊开口筛查净距约 −0.03589 mm，需复核实际开口形状与工艺。双层板不适用 X1 内层参考铜检查。另在 555 独立副本执行 `check`、`final`、`model`，原理图与 PCB 各 61 脚，BOM 21 件，ERC 和严格 DRC 为零，几何与原复验记录一致。检查结果未用于自动改动 555。两块板均未验证实物性能。

| 文件 | 本次 SHA-256 |
| --- | --- |
| C.10 原始 PCB | `c46e2b174912b6129be36f95ced0a8e213576b8db942287f4d77cc3838927b48` |
| C.11 原始 PCB | `8585e788657631949f265713994bc7de217f1398c625b741ea4bad6c4a3d21ae` |
| Astra 选检查后生成的副本 PCB | `65fb8a40d40ad41d4baef29a6fb6bd22f2f96f43941c39e13dae6dc157bf769f` |
| 该副本 ZIP | `f8547cc597a7b1cc0afd41865ee64514e026f294e049c3380f3e5b2b5ec470cd` |
| 离线副本 ZIP | `32d3681404e0be47d5cc0300613cb7b69e4172771fc95b6ee8599a61fe4647c1` |

## 复跑与反例

在赛项目录运行。公开离线测试使用合成数据，无需模型账号或原生工程。安装 OMP 依赖后可复跑模拟会话，几何测试需要 B05 检查依赖。下列三组本机完整回归分别通过 60、81、33 项，含使用本地归档的集成项。没有归档时部分集成测试会跳过。

```powershell
python -I -B -X utf8 -m unittest discover -s experiments/omp-base -p 'test_*.py'
python -B -X utf8 -m unittest discover -s practice/B05 -p 'test_*.py'
bun --no-env-file --no-install test ./experiments/omp-base/transport.test.mjs --timeout 30000
```

[宿主测试](../../../experiments/omp-base/test_banyu.py)覆盖缺参、范围不符、只读、工具重复、未完成检查、基线切换、重复确认、方案变化和复验证据缺失。向合成报告注入错网、中心线缺口增长或全线宽缺口增长，均阻止交付。[几何测试](../../../practice/B05/test_rev_c9.py)还验证了总量相近但位置改变的新增缺口。这些反例用合成数据完成，未向实际工程注入错误。

完整联调还需要本机 `native-replay/` 下的 C.10 和 C.11 原始评审包及同目录 `board.json`、`final.json`，或 `555-RevB-unpacked` 的 PCB、Gerber 与读回报告。输入摘要见[冻结基线读取](../../../practice/B05/board_tools.py)。带库工程和会话留本机，以下两条模型调用使用独立 GPT 配置，可能计费。

```powershell
python -I -B -X utf8 experiments/omp-base/banyu.py --board C.10 --model astra '检查电源线的直角，给我一个改法'
python -I -B -X utf8 experiments/omp-base/banyu.py --board C.11 --model astra '检查电源线的直角，给我一个改法'
python -I -B -X utf8 experiments/omp-base/banyu.py --board 555-B '全板检查'
```

省略 `--model astra` 即离线执行。按终端给出的编号使用 `--review` 查看并决定，拒绝可用 `--reject`。`preview.json` 记录选择和测量，`result.json` 的 `passed=true` 与 `stage=verified` 表示副本通过。由 `candidate` 定位 `cycle.json` 和评审包，由 `reopened` 定位重开的 `reopen.json`。仅有预览或打包结果不能证明验收通过。
