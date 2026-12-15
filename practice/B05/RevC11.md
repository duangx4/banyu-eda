# Banyu X1 Rev C.11 电源支线与反馈线折角工作单

2026-12-15。以 [C.10 冻结评审包](../../evidence/banyu-bench/B05/revC10.md) 为基线。只改顶层 USB_5V 和 VCC_3V3 的局部走线。坐标以板框左上角为原点，向右向下为正，单位 mm。

## 走线方案

- C1.1 至 U3.6 的旁路支线在 (18.25, 4.10) 与 (19.00, 4.10) 各有一个直角，0.16 宽的旧支线与主干局部铜面重叠。删除旧支线，含 C1.1 开口内的短尾线。从 C1.1 中心 (18.80108, 2.70002) 经 (19.05, 2.94894) 接到 (19.05, 4.20)。支线宽 0.30，保留主干位置和宽度，在接点将主干分为两段。复核邻近 EXT_5V 孔环间距及 L2 参考铜。
- U4.6 的 VOS 反馈线仍接 C4.1，保留 0.17 线宽和输出电流路径。由 (11.80, 5.25) 经 (10.75, 5.25) 斜接 (9.35, 6.65)，消除 (9.35, 5.25) 的折角。检查与开关节点走线、C4.2 地焊盘和电源过孔的距离。改动段至 C4.2 选用 0.30 的局部筛查目标。整条线至 C4.2 的最小净距不得低于基线，最近点位于未改的 U4 侧。

## 验收条件

1. 原生几何差异只含计划内走线。按同网同层拆分交点后，钢网开口及过孔中心外的双臂直角降到零。C1.1 开口内的直角和原支路分叉处的锐角也应消失。保留主干的 T 形连接，禁止新增锐角。C1.1 至 U3.6、U4.6 至 C4.1 的顶层中心线均应连续、缩短且无新增过孔。
2. 复核 [C.10 工况](RevC10.md)。107 组外层网络和层组合的中心线及全线宽投影无新增参考铜缺口。时钟线、USB 数据线、降压、晶振、CAN、SDIO、旁路、U5 禁区与双面阻焊通过原检查。原理图、器件、BOM、其它网络、孔位和主干铜不变。
3. 保存后重开核对 99 件、356 脚、73 网、208 孔，ERC 和严格 DRC 八组为零。另从空目录解压重开，复核原生文件、BOM、16 份归一化制造文件及测量数据。保留四层规则、过孔工艺和实板测试待办。

## 交付与复跑

本机 `native-replay/X1-C-11-power-*/BanyuX1-RevC.11.zip` 包含 `BanyuX1-C/BanyuX1-C.eprj3` 和 `review/power-bends-result.json`、BOM、Gerber。[验收记录](../../evidence/banyu-bench/B05/revC11.md) 另附同尺度图。工程与带库归档仅供本机审阅，未放行打样。

在赛项目录使用 [C.7 环境](RevC7.md)、嘉立创 EDA 专业版和 CLI 4.1.128.eafc08c8，以及 C.10 归档与同目录的 `board.json`、`final.json`。用 `edit` 打印的独立目录名作为 `$run`。

```powershell
python -B -X utf8 -m unittest discover -s practice/B05 -p 'test_*.py'
python -B -X utf8 practice/B05/rev_c11.py edit
$run = Read-Host 'Candidate'
python -B -X utf8 practice/B05/rev_c11.py audit $run
python -B -X utf8 practice/B05/rev_c11.py pack $run
python -B -X utf8 practice/B05/rev_c11.py reopen $run
```
