# 555 呼吸灯板

USB-C 接受 5 V 输入，J2 接带保护的单节 4.20 V 锂离子电池。SW1 拨到 CHG 时，MCP73831 以 50 mA 标称电流给电池充电。拨到 RUN 时，电池给 TLC555 和 LED 驱动供电。板框为 40 × 28 mm，双层板，共 21 个器件。电池接口为 JST PH 2.0 mm，1 脚正极、2 脚负极。

| 版本 | 可编辑嘉立创EDA工程 | 图纸和生产文件 | 3.7 V 下的仿真结果 |
| --- | --- | --- | --- |
| V1 | [打开约 2 秒版](native-checked/v1/Breathe/Breathe.eprj3) | [原理图 PDF](design/v1/schematic.pdf) · [BOM](native-checked/v1/BOM.csv) · [Gerber 与钻孔](native-checked/v1/Gerber.zip) | R4 为 1.5 MΩ。周期 2.080 s，LED 电流 0.301–4.144 mA |
| V2 | [打开约 4 秒版](native-checked/v2/Breathe/Breathe.eprj3) | [原理图 PDF](design/v2/schematic.pdf) · [BOM](native-checked/v2/BOM.csv) · [Gerber 与钻孔](native-checked/v2/Gerber.zip) | R4 为 3.0 MΩ。周期 4.160 s，LED 电流 0.023–4.421 mA |

在嘉立创EDA专业版中打开对应的 `.eprj3`。迁移工程时复制它所在的整个 `Breathe` 文件夹，其中包含原理图和 PCB 源文件。PDF 是对应版本的 KiCad 源图导出，BOM 和本表的制版包由嘉立创EDA导出。

## 两次许愿与验收

第一版从空白 KiCad 工程绘制原理图和 PCB，经嘉立创EDA桌面端自带的转换器和官方 CLI 导入本地 `.eprj3`。第二版复制第一版原生工程，直接通过官方 CLI 把 R4 从 1.5 MΩ 换成 3 MΩ，更新制造商料号，随后同步 PCB、保存并在新会话重开。名义定时关系为 `T ≈ 2 × ln(2) × R4 × C3`。C3 为 1 µF，LED 电流由独立的 RC 滤波和运放反馈控制。[器件与针脚表](design/parts.json) · [官方 CLI 运行记录](native-checked/cli-run.json)

| 工况 | 通过条件和实测 | 证据 |
| --- | --- | --- |
| 两版在嘉立创EDA 4.1.126 中重开 | 每版严格原理图 ERC 为 0，PCB DRC 通过且违规为 0 | [V1 编辑器结果](native-checked/v1/editor-checks.json) · [V2 编辑器结果](native-checked/v2/editor-checks.json) |
| 原理图、PCB、BOM 交叉核对 | 每版 21 个实装位号、物料号与封装匹配。两份网表各有 58 个连网引脚和 2 个设计悬空引脚，逐个对上设计表 | [机器验收报告](native-checked/verification.json) |
| 增量改版 | BOM 只有 R4 的阻值和料号变化。原生 PCB 的 21 个封装位置、旋转和板层一致，板框、铜线和 15 个过孔几何一致。每版 17 个制版包文件通过完整性检查 | [原生验收脚本](tools/verify_native.py) · [KiCad 源板独立检查](pcb/verification.json) |
| 点灯仿真 | 25 °C、标称阻容，扫描电池 3.0、3.7、4.2 V。两版共 6 个 ngspice 瞬态工况通过。3.7 V 下实测仿真曲线的 10%–90% 上升时间分别为 0.676 s 和 0.854 s | [波形](simulation/results/waveforms.png) · [模型、数值与复跑方法](simulation/README.md) |

首次转换时，KiCad 的三个 ERC 电源驱动标记被解释为同一全局网络。转换脚本只在送入转换器的数据中移除这三个标记，原始 KiCad ERC 仍保留它们。脚本按源板约束换算过孔半径，将两个有意悬空焊盘恢复为空网，再用嘉立创EDA的导入更新命令从原理图同步 PCB。最终按实际导出的针脚网络和原生 DRC 验收。[转换与修正脚本](tools/build_native.py) · [过孔尺寸与原板条件](pcb/README.md)

## 复跑与实物检查

在本练习目录运行以下 PowerShell 命令。第一条可离线检查已有交付物。第二条需要嘉立创EDA专业版、Node.js 和工作区现有的 CLI 检测样板，会创建新的输出目录。绘图、布线和仿真的依赖及脚本分别保存在 `design/`、`pcb/` 和 `simulation/`。

```powershell
$pythonExe = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
& $pythonExe -B tools/verify_native.py native-checked
& $pythonExe -B tools/build_native.py native-replay
```

实板待验证。首板在 CHG 档核对电池极性、恒流段充电电流、终止电压与芯片温升；在 RUN 档用示波器测 R7 两端的电压，按 `I_LED = V_R7 / 150 Ω` 换算灯电流，复核周期和渐亮渐暗。当前装配渲染中，SW1 只显示封装焊盘和定位孔，所用 KiCad 库缺少该拨动开关的 STEP 模型。[装配预览](pcb/assembly.png)
