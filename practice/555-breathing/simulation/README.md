# 呼吸灯电流仿真

本次验证 SW1 拨到 RUN 时的灯电流与周期。仿真在 25 °C、标称阻容下扫 3.0、3.7、4.2 V 三个电池电压，两版共六个工况。脚本从两版原理图导出的网表读取 R4–R7、C3–C7 的实际标值，并核对灯支路及 SW1 的针脚网络。仿真结果记录了当时导出网表的 SHA-256。为便于跨机器复用，提交仓库中的 XML 网表已将原导出路径规范为相对文件名，因此这些历史哈希对应原始导出文件字节，不能直接用仓库内规范化文件复算。[两版网表与设计](../design/) · [机读结果](results/results.json)

| 电池电压 | 第一版周期，R4 = 1.5 MΩ | 第一版 LED 电流 | 第二版周期，R4 = 3.0 MΩ | 第二版 LED 电流 |
| --- | ---: | ---: | ---: | ---: |
| 3.0 V | 2.079 s | 0.246–3.359 mA | 4.163 s | 0.019–3.584 mA |
| 3.7 V | 2.080 s | 0.301–4.144 mA | 4.160 s | 0.023–4.421 mA |
| 4.2 V | 2.079 s | 0.344–4.704 mA | 4.160 s | 0.027–5.019 mA |

在 3.7 V 下，按各自谷值至峰值间的 10%～90% 计算，第一版的上升和下降分别用时 0.676、0.675 s，第二版分别为 0.854、0.853 s。图中两条曲线均以各自稳定后的时钟上升沿对齐。CSV 每 10 ms 取样一次，数值判定使用仿真器原始步点。[第一版 CSV](results/waveform-v1.csv) · [第二版 CSV](results/waveform-v2.csv)

![3.7 V 下两版定时电容电压和 LED 电流的八秒对照](results/waveforms.png)

## 电路与模型

- TLC555 的输出经 R4 向 C3 充放电，TRIG、THRES 共同检测电容电压。理想阈值为 ⅓ VDD 和 ⅔ VDD，周期约为 `2 × ln(2) × R4 × C3`。R4 是两版唯一的标值变更。[TI TLC555 数据手册，第 3 页](https://www.ti.com/lit/ds/symlink/tlc555.pdf#page=3)
- R5、R6 和 C6 从时钟信号提取缓慢变化的电压，时间常数约为 `(100 kΩ ∥ 22 kΩ) × 22 µF = 0.397 s`。MCP6001 驱动红色 LED，负反馈使 R7 上的电压跟随 ENV，点灯电流可由 `V(SENSE) / 150 Ω` 计算。运放使用 100 dB 开环增益、1 MHz 单极点和 75 Ω 输出电阻的行为模型，LED 使用在 25 °C、20 mA 处拟合约 2.0 V 的二极管模型。低电流时的实际亮度、器件失调、电容直流偏压和整机温升仍需实测。[MCP6001 数据手册](https://ww1.microchip.com/downloads/en/DeviceDoc/MCP6001-1R-1U-2-4-1-MHz-Low-Power-Op-Amp-DS20001733L.pdf) · [Everlight 红色 LED C72037](https://www.lcsc.com/product-detail/led-indication-discrete_everlight-elec-17-21surc-s530-a3-tr8_C72037.html)
- 仿真使用 TI 发布的 TLC555_6 PSpice 模型 Final 1.1。下载时核对原始文件哈希。适配器将三个参数化 VSWITCH 按控制电压在 VOFF 和 VON 之间对数电阻的三次插值展开，以便 ngspice 求解。ngspice 46 忽略原模型三个 Level 3 MOS 上的 LAMBDA 参数。结果代表该模型在 ngspice 中的近似。[TI 模型包](https://www.ti.com/lit/zip/slfj002) · [适配器](ti_model.py) · [仿真电路](breathing.cir.in)
- 充电支路按 MCP73831T-2ACI/OT 数据手册设计。USB-C 的 CC1 和 CC2 各自接 5.1 kΩ 到地。SW1 在 CHARGE 档将带保护单节锂电池接至 U1 的 VBAT，20 kΩ 设定约 50 mA 恒流，芯片标称调节电压为 4.20 V。充电截止电压、终止电流及热性能需要在装配后另测。[MCP73831/2 数据手册](https://ww1.microchip.com/downloads/en/DeviceDoc/20001984G.pdf)

## 复现

从赛项目录执行下列 PowerShell 命令。已验证的本机组合为 Python 3.12.7、NumPy 2.4.2、Matplotlib 3.10.8 和 KiCad 10.0 附带的 ngspice 46。其他环境可使用 PATH 上的 ngspice，或将 `--dll` 指向本机 DLL。首次执行从 TI 下载模型并缓存在本机，离线复跑可以通过 `--model` 指定相同版本的缓存。可用 `--output` 指定独立的结果目录。

```powershell
& "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe" -B -X utf8 practice/555-breathing/simulation/simulate.py
```

每个工况运行 18 s，最大积分步长为 2 ms。脚本跳过起始 4 s，用连续时钟上升沿间隔的中位数计周期，再在最后一个完整周期上检查下列条件。六个工况均通过。[复跑脚本](simulate.py)

- 实测周期在目标 2 s 或 4 s 的 ±10% 范围内。
- LED 峰值至少 2 mA，谷值至多为同周期峰值的 15%。
- LED 电流 10% 至 90% 的上升和 90% 至 10% 的下降均至少 0.3 s。按 2 µA 数值容差检查每个半波的单调性。
- ENV 与 SENSE 之差不超过 5 mV。
