# X1 Rev C.10 顶层 IMU_SCK 直角修正工作单

2026-12-15。由 [C.9 验收包](../../evidence/banyu-bench/B05/revC9.md)建立独立副本。在板框左上角为原点、向右向下为正的坐标系中，顶层 IMU_SCK 两段斜线在 (40.10, 26.90) 相交成直角。既有锐角检查只统计小于 90° 的夹角。本次增加独立的同层双臂直角检查。

## 改动与验收

- 保留 U5.13 至 (40.60, 26.00) 的直引线。拆除该点经 (40.75, 26.15)、(40.75, 26.25)、(40.10, 26.90) 到 (39.55, 26.35) 过孔的四段线。改经 (40.25, 26.35) 接原孔，沿走线方向两次转 45°。单位 mm。线宽保持 0.14，保留全部器件、过孔、底层走线和其它网络。
- 保存后核对原生走线。时钟线在同一层内无直角或锐角，顶层 U5.13 至过孔的线长应缩短，至异网走线的最小线边距不得减小。另列全板两臂直角点，分开统计支路和过孔。比较 107 组外层中心线与全线宽参考铜，禁止新增缺口。复核 U5 禁区、双面阻焊、钢网、USB、SDIO、降压、CAN、晶振和旁路。
- 用嘉立创 EDA 专业版打开保存后的副本，核对 99 件、356 脚、73 网、208 孔，ERC 和严格 DRC 八组应为零。打包后解压至独立空目录，重新打开，复核四份原生文件、BOM、16 份归一化制造文件与改版记录。

## 交付和复跑

解压 `BanyuX1-RevC.10.zip`，保留目录结构。打开 `BanyuX1-C/BanyuX1-C.eprj3`。`review/bend-result.json` 保存改版记录，BOM 和 Gerber 在同一目录。原生工程、归档及会话记录仅供本机审阅。沿用 [C.9 制造复核项](RevC9.md)，尚未放行制板。详见[验收记录](../../evidence/banyu-bench/B05/revC10.md)。

在赛项目录执行，依赖沿用 [C.7 环境](RevC7.md)。原生编辑需要本机 C.9 评审包、同目录下的 `board.json` 和 `final.json`，以及匹配的 4.1.128.eafc08c8 客户端及 CLI。首次运行从已核对 SHA-256 的 ZIP 提取四份原生文件和评审数据到独立目录，并核对两个导出文件中的器件表及其摘要。复用时重新校验，保留编辑器中的 C.9 工作目录。使用每轮 `edit` 输出的新候选目录名。

```powershell
python -B -X utf8 -m unittest discover -s practice/B05 -p 'test_*.py'
python -B -X utf8 practice/B05/rev_c10.py edit
$run = Read-Host 'Candidate'
python -B -X utf8 practice/B05/rev_c10.py audit $run
python -B -X utf8 practice/B05/rev_c10.py pack $run
python -B -X utf8 practice/B05/rev_c10.py reopen $run
```
