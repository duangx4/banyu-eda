# 板语 555 原生重建工作单

## [Rev B · 2 秒版复审与波形](RevB.md)

2026-12-12，`native-replay/555-RevB/Banyu555-RevB.zip` 解压后在嘉立创专业版 4.1.128 重开，图板 61 脚一致，ERC、严格 DRC 均为零，210 对模型无投影重叠。底层无信号或电源走线。三个电压工况均通过 ngspice 验收。工程、导出物和第三方模型仅保留在本地。

除下方原生环境外，还需 NumPy、Matplotlib、ngspice 46 与[本机 TI 模型缓存](../555-breathing/simulation/README.md)。从赛项目录执行，任一步出错立即停止：

```powershell
$py = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
$out = 'native-replay/555-B-' + (Get-Date -Format yyyyMMdd-HHmmss)
& $py -B -X utf8 practice/555-native/build.py $out revB init place wire format check sync layout model
if ($LASTEXITCODE) { throw '检查原理图或布局' }
& $py -B -X utf8 practice/555-native/build.py $out revB route assembly normalize check final model verify
if ($LASTEXITCODE) { throw '检查图板及制版层' }
& $py -B -X utf8 practice/555-native/release_b.py $out
if ($LASTEXITCODE) { throw '不要交付未通过解压复验的 ZIP' }
```

本次在布局后用 `relabel` 微调 C5、C6 位号，最终位置已写入 `revb.py`。另起的试验构建在 wire 阶段报错，未用于交付；未验证二次全流程的稳定性。`audit_b.py` 参照 B05 的 OBJ 面投影检查，`spice_b.py` 复用原案例阈值，`release_b.py` 对解压副本重跑图板及装配检查。本次验收数据在 `native-replay/555-RevB-unpacked`。

## 初版

独立版本。输入为本项目 555 V1 元件电气规格、嘉立创库精确料号与用户绘图要求，不导入旧板、图纸、封装或走线。目标：原生建板、可读原理图、PCB、BOM、模型绑定、仿真及复核。仅在 `native-replay` 新目录内操作，历史版本的网络名及证据保持原样。

验收：从空工程生成 21 件；新名字跨图板、仿真和逐针检查一致；电源与地用原生符号，直接相连优先，跨模块信号按方向分端，端口不溢出；对照导出的图和制版层。无裸 GND 线，双面铺铜、板框和机构方向受检，重开复查 3D UUID、ERC、DRC、BOM、Gerber。未完成的检查不得视作通过。证据保存在各次运行目录，规范和回归测试随源码保存。

## 2026-12-12 本机实测

工程 `native-replay/Banyu555-native/Banyu555/Banyu555.eprj3`。Windows、嘉立创 EDA 专业版与 CLI 4.1.128.eafc08c8（半离线，需器件库联网），Python 3.12。核对本机 CLI 的 `doc api` 和 `doc format`；原生空白索引首次打开后已有 Board1/P1/PCB1。所有写操作限定到新工程的独立无头会话。继承 V1 `design/parts.json` 的电路意图与制造商料号、仿真电路模板，不读取外部 PCB，不使用 KiCad、外部格式转换或 Freerouting。布局及走线是本例的显式设计，并非通用自动布线器。

- `conventions.py` 集中定义名称和电气角色。USB_5V、BAT_POS、VCC_RUN、BAT_CHG 使用上方电源符号。GND 向下。555_OUT 用一对原生 OUT、IN，名字排在箭头外；同模块 LED_ENV 用导线和普通标签。标签统一水平、字号 7；长端口名保守回退到普通标签，不宣称多页作用域或任意字体自适应已实现。`sheet.py` 管本板的五分区和锚点。`normalize.py` 补齐原生导出缺省显示字段，缩短项目内 SW1 靠近阻焊开窗的丝印线，不改商城库。
- `sch.json`、`pcb.json` 各 61 个逻辑脚，含 2 个明确 NC；63 个物理焊盘。J1 外壳原生编号 1、2 各有两个焊盘，D1.1 是阳极而非旧库的阴极。21 件 BOM 按立创编号、MPN、封装核对。`verification.json` 记录重开后 ERC 0、严格 DRC 8 组全零。`route.json` 刚写入时曾报 6 项连接异常；重新打开后接口与详细报告均为 0，见 `final.json`。不要以同步返回值替代重开检查。
- 40 × 28 mm 双面板，88 段非地线，7 个地过孔及 3 个非地过孔；双面实心地铜无地线。`Gerber.zip` 共 16 项。`preview.py` 复用赛项已有 Gerber 解析器并离散化圆弧，仅适用本例导出格式；最小丝印至阻焊开窗估算从 0.01333 改至 0.05272 mm，尚需板厂 DFM 确认。装配框按焊盘包络生成，不是机械外形。`assembly.obj.zip` 为关闭自动补模后导出的原生零件，21 项模型 UUID 均对应选型。`models.png` 是网格俯视检查，不是客户端截图。实物装配、开关行程、线束及带电测试待确认。
- `simulation.py` 用原生 BOM 数值写出新网名的 `run.cir`，另用理想阈值、0.1 ms 步长计算 RUN 模式 18 s，3.0/3.7/4.2 V 均为 2.0796 s。未执行完整 SPICE；其模型文件 `tlc555-ng.lib` 需单独按授权准备。未将第三方库、模型或工程上传到公开仓库。

## 复跑

从赛项目录运行。`init` 必须用新路径；不要对已编辑的工程执行写入阶段。预览另需 Pillow 12.1.1 与 Shapely 2.1.2。

```powershell
$py = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
$out = 'native-replay/555-native-' + (Get-Date -Format yyyyMMdd-HHmmss)
& $py -B -X utf8 practice/555-native/test_native.py -v
& $py -B -X utf8 practice/555-native/build.py $out init place wire format check sync layout route assembly normalize check final model verify
if ($LASTEXITCODE -eq 0) { & $py -B -X utf8 practice/555-native/preview.py $out }
```

已留存输入和输出时可单独执行 `build.py $out verify`，仅检查磁盘上的导出物并重算理想周期；不重新连接编辑器。四组回归覆盖端口角色、方向、连接器及 LED 极性、旧网名与错脚拦截。
