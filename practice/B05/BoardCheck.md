# B05 Rev C 自查工作单 | 2026-12-12

交付：本工作单及 [board_check.py](board_check.py)。仅复核冻结的工程与导出物，不改板、不放行。基线：[Rev C 验收记录](../../evidence/banyu-bench/B05/revC.json)、[分版对照](ECO.md)。

## 先改哪里

1. **U3 电源切换区。** USB_5V 上 C1 至 VIN2（U3.6）焊盘中心直距 14.610 mm，EXT_5V 上 C2 至 VIN1（U3.3）4.561 mm。优先重排这两个输入旁路与地孔，同时复查 U3 输出和 U4 输入间共用的 C3；C3 至 U4.2 为 2.247 mm，不宜只为贴近 U3 而拉长降压输入回路。先评估能否移动已有电容，再核 USB 接入浪涌与负载，不直接并加大电容。依据：[TI TPS2116 §10.1](https://www.ti.com/lit/ds/symlink/tps2116.pdf)。
2. **IMU 旁路。** C21 10 nF 对 U5.5；C22 2.2 µF、C23 100 nF 对 U5.8。C22 正端仅距 U5.8 1.485 mm，地端至最近地过孔直距却为 2.417 mm。23 组中只有它的地端至最近地孔直线未完全落在顶层铺铜内；两端在同一铺铜多边形里，不能据此报断路。先试调整方向或就近加地孔，避开传感器本体并保留禁铺。另核同封装 X7R、容差及偏压下有效容量：BOM 为 [Samsung CL10A225KP8NNNC](https://product.samsungsem.com/cn/mlcc/CL10A225KP8NNN.do)（X5R），与 [TDK ICM-42688-P DS-000347 rev 1.7 §4.3 表 11](https://invensense.tdk.com/wp-content/uploads/2022/12/DS-000347-ICM-42688-P-v1.7.pdf#page=22) 的 X7R 推荐不符。这是人工对照料号，不是脚本自动识别介质，也不表示现料一定失效。
3. **IMU 扇出与换层。** B、B.1 的 U5 下 GND、MOSI 孔心和擦边电源孔铜环在 C 已移出。C 仍有 IMU_CS 顶层中心线重叠 0.400 mm（y=25.85，x=39.35 至 39.75 mm，板框左上原点，向右向下），须保留至 R13 的上拉支路；IMU_SCK 在 U5.13 下方折返。比较移动 R13、重选扇出与过孔位置；四条 SPI 线各 2 孔。去重后 CS / SCK 外层参考铜额外缺口 4.916 / 1.443 mm。不要为减孔牺牲参考铜或穿过传感器禁区。
4. **内层和电源。** L2（ID 15）GND 无 LINE，不代表没有避空。L3（ID 16）3.3 V 铺铜上有 18 段线，分属 SWO、SPI_CS、AIN_A、ADC_B、SD_CD、SD_CMD。对比只在外层布信号的候选方案，复核 SD_D2（当前额外缺口 4.377 mm）等底层线的参考铜。206 孔含 75 地孔、55 个供电孔（3.3 V 37、SD 8、USB 4、外部 4、系统 2）、76 个其他孔。优先看 NRST、SD_CD 各 5 孔的原因，不按总数删地孔。EXT_5V、SYS_5V、SD_VCC 线图元宽均为 0.30 mm，USB_5V 为 0.30/0.48 mm 且有局部填铜。按各支路峰值、铜厚、瓶颈、孔和压降预算核算；输入额定 1 A 不等于每段电流，现有数据不能判定过载。

## 保留及待确认

- U1 四个 VDD 已各配一颗 100 nF（C6 至 C9），正端中心距 1.612–1.886 mm。C10/C11 对 VDDA，C12/C13 对 VCAP。不能据数量或距离判旁路合格；继续核 VDD 到电容是否绕过电源层、地回路和器件偏压。并未发现主控完全缺去耦的证据。
- Y1 区已有局部接地铜和地孔。两组晶振核心窗无无关中心线穿越，四个振荡网络外层额外缺口均为 0。没有证明护环闭合，不能替代寄生、起振和温漂检查。USB FS 要通信；D+、D− 均无换层，L2 投影缺口为 0；D− 同网重叠 0.700 mm 不等于差分长度差。仅合并重叠图元时应保持原铜形，不删正反插分支。89.80 Ω 只对应候选主段截面。
- 下一版验收：同版原生重开、网表逐针、严格 DRC、BOM、装配、Gerber 重查；对照前后 U3 旁路、C22 地端与 CS/SCK 缺口，保留 U5 禁区和 USB 参考铜。请复审者指出其余具体电容或电源段，并说明是否要求 L3 完全禁走信号。板厂确认叠层；实板再测压降、温升、纹波、时钟、USB 枚举与外电供电下拔 USB 不停录。

## 同网锐角

2026-12-14。[中心线检查](trace_angles.py)按网络、层分别合并重叠直线并切开交点，再按汇合点向外的两条射线计算小于 90° 的夹角。正常沿前进方向转 45° 时，两条向外射线夹角为 135°。同层三路分支可能在一点形成两对锐角。只查 `LINE` 与同网 `VIA` 中心，不对铜边、腐蚀工艺、模拟噪声或实物可靠性下结论。

X1 C.3、C.4 与 C.6 的原生工程中，L3 的 `ADC_B` 均由同一接点分往 U1.9 和 C34.1，过孔上接顶层 R28.2。C.3 和 C.4 对照了制造文件 `Gerber_InnerLayer2.G2` 和通孔钻孔。以左上为原点、向下为 +Y，(46.90, 29.25) mm 处的两条 0.14 mm 线夹角为 45°，孔环外径 0.52 mm、钻孔 0.30 mm。3.3 V 为本层的铺铜网络。C.6 全板 21 个点共 23 对锐角，其中 L3 仅此一对。

[支路筛选](trim.py)旧逻辑接受过孔减少且总长小于原先 1.2 倍的方案。用 `X1-C/pre-trim.json` 和 `trimmed.json` 还原 `ADC_B` 选线前的其他网络，旧方案过孔由 4 减为 3，总长由 26.348 增至 29.989 mm，L3 由 7.778 增至 25.245 mm。新筛选器跳过新增锐角的减孔候选，同孔数优先少占 L3，再比总长。离线复跑保留原四孔方案。尚未将该候选写入 C.6。

受控改版在保存重开后按网络、层、坐标和射线对比较。新增两臂锐角或过孔锐角会中止打包，普通多臂汇合列入人工检查。[固定 SDIO 方案](sdio.py)的多臂接入位置已知，新增任何锐角都会中止打包。

两次 SDIO 测试均从同一冻结 C.2 建立副本。首次全板从 25 对降至 23 对，但底层 `SD_D3` 在 (33.70, 14.90) mm 新增一个 45° 三路汇合。复核后改用 R20 现有过孔，向下 0.75 mm 接到 (31.60, 14.90) mm 的水平主线。第二次从 25 对降到 22 对，无新增。R20 支路由 5.330 缩至 3.669 mm。两份副本的 D3 主线均为 25.031 mm，主线过孔 2 颗，主线额外参考铜缺口均为 1.824 mm。对照两次导出的 16 份制造文件，按[绘图指令和钻孔复核方法](reopen_eco.py)归一化后仅 `Gerber_BottomLayer.GBL` 不同。原 C.6 及历史归档保留原走法。

```powershell
python -B -X utf8 -m unittest discover -s practice/B05 -p test_trace_angles.py
python -B -X utf8 -m unittest discover -s practice/B05 -p test_sdio.py
python -I -B -X utf8 experiments/omp-base/x1_review.py candidate --from-task native-replay/omp-preview-gXKzU0/custom --angles --text
python -I -B -X utf8 experiments/omp-base/x1_review.py candidate --from-task native-replay/omp-preview-Dsyf16/sdio --angles --text
```

前两条使用公开合成线段及 `revC.json`。后两条需本机已验收的 C.6 和 SDIO 任务。两次 SDIO 记录分别在 `native-replay/omp-preview-TFzyXU/sdio/result.json` 和 `native-replay/omp-preview-Dsyf16/sdio/result.json`。通过 `candidate` 定位同次导出及 `junctions.json`。该检查只比较新增风险，不会自动重排既有接点。

## 复跑与口径

从赛项目录运行，Python 3.12、Shapely 2.1.2 及 [Rev B 依赖](RevB.md)。需本机 `native-replay/X1-B`、`X1-B1`、`X1-C` 及各自原生目录、verification、electrical、final、sch、pcb JSON、BOM.csv 和 Gerber.zip；不依赖编辑器在线。输出 JSON 到标准输出，本表记录关键读数。

```powershell
foreach ($rev in 'B','B1','C') {
    $env:BANYU_X1_REV = $rev
    python -X utf8 practice/B05/board_check.py
    if ($LASTEXITCODE) { throw $rev }
}
```

已跑三版。工程文件及 Gerber 摘要与归档匹配，原理图与 PCB 导出网表各 356 脚吻合，99 件物料编号与布局导出一致。回归预期：B/B.1 的 `imuHoles` 各 3 项，C 为空；C 的 `caps.C22.straight_in_top_pour` 为 false，`inner_lines.15` 为空。ERC、DRC 引用原验收，未重跑编辑器。几何测量只筛查候选问题：地端直线只看铺铜，不含焊盘和其他铜；额外缺口先按同网同层合并中心线，再投影到邻层铺铜并排除同网孔心 0.65 mm 范围，不等于实际电流路径或眼图。仅适用本板的引脚映射及 Gerber 格式。
