# PCB 与制版验证

两版电路板共用 40 × 28 mm 双层板框，四角倒角 1 mm。J1 的 USB 插入口和 SW1 的拨杆朝向同一板边。J2 为 JST PH 2.0 mm 电池插座，1 脚接电池正极，2 脚接地。PCB 上的 +、− 标记给出了极性。[V1 工程](v1/Breath555.kicad_pcb) · [V2 工程](v2/Breath555.kicad_pcb)

| 实测工况 | 结果 |
| --- | --- |
| KiCad 10.0.8 加载匹配版本的原理图及 PCB，启用全部布线错误与原理图一致性检查 | 两版均为 0 个板级违规、0 个未连接项、0 个原理图一致性问题 |
| 逐字段对比两份 PCB 源文件 | 只有 R4 的阻值和制造商料号变化。21 个器件、135 段铜线和 15 个过孔的位置一致 |
| 源板铜线和过孔 | 铜线总长 289.928 mm，线宽 0.27 mm，过孔外径 / 孔径 0.70 / 0.35 mm |
| Gerber 与钻孔 | 每版 12 个制版与作业文件。压缩包可解压，双面铜、阻焊、丝印、板框、金属化孔与非金属化孔均已核对 |

[两版完整数据](verification.json) · [V1 DRC](v1/drc.json) · [V2 DRC](v2/drc.json) · [V1 制版包](v1/Gerber.zip) · [V2 制版包](v2/Gerber.zip)

[装配预览](assembly.png)使用 KiCad 自带的元件 STEP 模型。当前库缺少 C&K JS102011SAQN 的模型，SW1 在图上显示封装焊盘和定位孔。开关的封装来源是 KiCad 的 `Button_Switch_SMD:SW_SPDT_CK_JS102011SAQN`。

## 复跑

在本 PCB 目录打开 PowerShell，运行下列命令，重新核对保留的工程并导出两版制版包。本机使用 KiCad 随附的 Python 和 pcbnew 库。

```powershell
& 'C:/Program Files/KiCad/10.0/bin/python.exe' -B check_board.py
```

从元件表重新摆件和布线时，执行下列命令，将两版输出到新目录。脚本按原理图导出网表处理两处有意悬空的引脚，并将实际网络同号的多焊盘（例如 USB 外壳焊脚）纳入布线。Freerouting 的另一次运行可能产生不同的铜线走向，应在新输出上重新执行 DRC。下载使用的 Windows x64 ZIP 的 SHA-256 为 `2a93b1521468a2c8f27dadd2ac891b831448968e1ab8d5d3cf390d73b7fec263`。[Freerouting v2.6.0](https://github.com/freerouting/freerouting/releases/tag/v2.6.0)

```powershell
$env:FREEROUTING_CLI = "$env:LOCALAPPDATA/competition-workbench/freerouting-2.6.0/freerouting-cli.exe"
& 'C:/Program Files/KiCad/10.0/bin/python.exe' -B build_board.py ./rebuild
& 'C:/Program Files/KiCad/10.0/bin/python.exe' -B check_board.py ./rebuild
```

## 导入嘉立创EDA时核对过孔规则

在 4.1.126 实测，转换器导出的 15 个 `VIA` 图元外径与孔径均为 27.55906、13.77953 mil，对应源板的 0.70、0.35 mm。初次转换后，`RULE / RADIUS / viaSize` 的 `minInner=9.85` 会要求孔径至少 0.50038 mm，导入版给出 15 项 Via Size。源 PCB 工程中设置的最小过孔外径为 0.60 mm，最小孔径为 0.30 mm。

4.1.126 的 `RADIUS` 规则记录保存以 mil 为单位的半径。`Radius` 对应铜外径的一半，`Inner` 对应孔径的一半。该记录的 `unit` 表示界面显示单位。`VIA` 图元中的 `viaDiameter` 和 `holeDiameter` 保存以 mil 为单位的直径。对应该源板的最小、默认外半径为 11.81102、13.77953 mil，最小、默认孔半径为 5.90551、6.88976 mil。换算式为 `规则半径 mil = 直径 mm / (2 × 0.0254)`。核验时应对照源板尺寸、原生过孔图元和原生 DRC。
