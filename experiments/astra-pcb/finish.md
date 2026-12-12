# 555 原生工程整理工作单

基准 `native-replay/astra-pcb-1212/native63/v1/Breathe`；输出到新的 `native-replay/<运行名>`。仅处理该板，原工程不写入。嘉立创官方 CLI 使用本机已连接且版本匹配的桌面客户端。

- U1 电源脚使用大写 ASCII 名称 VDD、VSS、VBAT，无导入标记，保留脚号与网络。查看原理图导出。
- 顶丝印保留位号、极性、接口与功能标志，顶装配层保留居中的位号和轮廓，不显示库名。分别复查导出的 GTO 与 GTA。
- 根据实际板框建顶底实心 GND，关闭孤岛，不留 GND 线、弧、折线；保留非地线、过孔、板框和器件位置，必要时补地过孔。重开实测各铜区填充和严格 DRC，交叉验证原理图、PCB、BOM 与制版包。证据为各运行目录的 JSON、原生工程和导出物。

## 2026-12-12 实测

新工程 `native-replay/555-GND-128/Breathe/Breathe.eprj3`。原生工程使用 CLI 4.1.128.eafc08c8，独立打开基准、写入、重开、导出和原理图预览，5 次会话均关闭，原件三个工程文件哈希不变。以此版的 `finish.json`、`reopen.json` 和 `Gerber.zip` 为准，不沿用旧版制版文件。

- `U1.png`：电源脚按功能名横排，大写、无下标控制字符，不把管脚功能名替换成电路网名。保留极性和低有效信号语义。这里只改 U1 已识别的三种名称，未全库替换。
- `silk.png`、`assembly.png`、`layers.png`：按导出的 GTO、GTA、GTS 分层检查。21 个丝印位号水平摆放，字高 0.75 mm、线宽 0.13 mm；顶装配层关闭库名，保留位号和本体轮廓。丝印至阻焊开窗最近约 0.165 mm；装配轮廓与丝印轮廓在不同层有重合，轮廓重合不代表文字冲突。预览脚本只支持本例的 Gerber 子集。
- `baseline.json`、`apply.json`、`reopen.json`：移除顶面 50 段、底面 2 段地线。按实际倒角板框内缩约 0.527 mm，顶底 GND 实心铺铜均关闭保留孤岛。无地过孔版 `finish-02` 也能通过连接检查，最终版在芯片附近增加 5 个 0.70/0.35 mm 地过孔提供就近换层。重开后两面填充条目数分别为 71、21，GND 直线、圆弧、折线均为 0。非地 61 段铜线、7 个原有过孔、板框和 21 个器件位置不变。总过孔 12。
- ERC 0，严格 DRC 8 组全为 0；原理图与 PCB 分别核对 60 针，58 连网、2 NC；BOM 21 件无差异。编辑器和导出检查不代表实物装配、电气性能或 EMC 实测。

## 复跑

从赛项目录执行，保留上述原始输入和它的 `verification.json`。Python 3.12，Shapely 2.1.2，Pillow 12.1.1。每次写新目录。固定丝印坐标和缝合孔仅适配该布局，脚本会检查源板几何摘要。

```powershell
$py = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
$out = 'native-replay/555-GND-' + (Get-Date -Format yyyyMMdd-HHmmss)
& $py -B -X utf8 experiments/astra-pcb/finish.py $out
if ($LASTEXITCODE -eq 0) {
    & $py -B -X utf8 experiments/astra-pcb/inspect_artwork.py $out
}
```
