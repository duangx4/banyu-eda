# 板语实验工作单：模型摆件能否进入原生工程？

2026-12-12，独立探索，非正式参赛案例。数据取自 `practice/555-breathing` V1 的原理图元件表、封装库、板框、固定接口与项目规则；不向模型提供旧 PCB、可移动器件旧位置、参考走线或模板答案。不是从自然语言生成电路，也不测试模型逐段布线。

1. 原布局重布、Astra 6.3、Astra 6.2 同题。固定 J1/J2/SW1，18 个顶层器件自由布局；必须全量、不重复、方向合法、不越界、不重叠。故意构造遗漏、改动锁件、碰撞、越界，必须拦截。只向模型提供几何和电路任务，保存输入、输出、版本与计时。只做少量调用，不将渠道返回值当作上游身份证明。
2. 同版 Freerouting、相同参数与规则。分别记录首答、反馈或本地优化后的结果，不用修复结果冒充首答。通过条件：KiCad 全严重度违规、未连接、原理图一致性均为零。比较线长、过孔、关键引脚距离；不按单一指标判断电气质量。
3. 至少一个 6.3 合格解转为独立嘉立创工程，重开复验 ERC、DRC、逐针网络与 BOM。记录任何失败；不修改源板，不覆盖旧运行。仅编辑器/离线检查，不代表实物、EMC、量产或手工计时对照。

证据：`evidence/astra-pcb/` 放盲题、应答和摘要，`native-replay/astra-pcb-1212/` 放本机导出和大文件。不发布第三方工具、凭据或未核清授权的工程。

## 2026-12-12 本机结论

建议把板语做成可复查的布局候选生成器。**本次 6.3 选位置和方向，Python 负责封装、约束及小范围搜索，Freerouting 负责每一段铜线，KiCad 与嘉立创分别验收。** 合格方案不是模型裸输出。没有更换网表、器件、板框、机械接口或放宽设计规则。

| 方案（运行目录名） | 实际线长 mm | 过孔 | KiCad 结果 |
| --- | ---: | ---: | --- |
| 既有布局重新布线 `base` | 289.928 | 15 | 通过，亦与原脚本 `control` 相符 |
| 既有布局局部优化 `base-local` | 276.288 | 12 | J1 丝印压 R1 焊盘，1 警告 |
| 上项只手调 J1 字段 `base-silk` | 276.288 | 12 | 与 R1 位号冲突，1 警告 |
| 从 `base-local` 自动排 J1 字段 `base-auto` | 276.288 | 12 | 通过，逐段复核铜不变 |
| 6.3 首答 `a63` | 257.838 | 5 | 2 段 VLED 为 0.135 mm，低于 0.20 mm 下限 |
| 首答只恢复线宽 `a63-width` | 257.838 | 5 | 两处距 C5.2 仅 0.1606 mm，要求 0.22 mm |
| 6.3 加局部优化 `a63-local` | **248.949** | **7** | 通过，嘉立创重开通过 |
| 同一应答复跑 `a63-repeat` | 248.949 | 7 | 通过，几何相同，不是第二次采样 |

以上均无未连接和图板一致性差异。失败行保留线长用于定位，不参与合格方案排序。所有首答均自动排可动位号丝印。第二次从同一应答按位号依次搜索 ±0.5、±0.5、±0.25 mm 的邻域，不改变旋转，候选保留 0.25 mm 包络间隔。目标为各网半周长总和 + 2 倍四组关键焊盘距离之和 + 3 倍其中最大值。四组为 U1.4/C1.1、U1.3/C2.1、U2.8/C5.1、U3.5/C7.1，距离均为中心直线距离，不代表电流回路长度。6.3 仅 C7、D1 各移动 0.25 mm，R1、R2 各移动 0.5 mm，然后整板重新布线。不能归因于某一器件的移动。

相对 `base`，6.3 合格版线长缩短 14.13%，少 8 个过孔。与更强的 `base-auto` 相比缩短 9.90%，少 5 个过孔，但关键焊盘最大距离 2.4125 vs 2.4095 mm，几乎相同。CLK 从 10.9566 降到 4.6340 mm、SENSE 从 12.3982 降到 6.7346 mm；GND 从 104.7952 增至 108.8754 mm、CHG_BAT 从 15.6078 增至 16.9876 mm。未铺地平面，不以短线推断回流、噪声或温升更好。渲染中 U3 标注靠近 D1，SW1 缺少实体模型，丝印归属和装配仍需人工审查。

### 实验边界与证据

- [盲题生成器](task.py) 由本机 KiCad 10.0.8 实际库的零角包络和焊盘生成 `evidence/astra-pcb/task.json`。40 × 28 mm 双层板，1 mm 倒角，锁定 J1、J2、SW1。模型看到了电路和几何提示，未获得原板自由件坐标。请求有明确的去耦、标记区与布线要求，非无提示测试。封装包络取庭院外接矩形，不含外壳与插拔空间。
- [坐标回放样本](../../evidence/astra-pcb/a63/answer.json)：第三方网关返回 `gpt-6.3-astra`，HTTP 200，118.844 秒，报告输入 6925 / 输出 4468 token。含网关附加开销。仅一块板一次采样，模型身份依据网关返回，不能推断专项训练或普遍胜率。同网关 6.2 同题 HTTP 404，不能作为能力比较。原始请求、调用回执与本机封装数据不随仓库发布。
- [汇总](../../evidence/astra-pcb/summary.json) 记录逐网实测、板文件 SHA-256、错误类型、原生验收与几何复核。嘉立创 CLI 4.1.126.e878aa07，转换器 4.1.86.fc46583f。新建工程，保存与重开分会话，三次会话均已关闭。21 封装及 BOM 一致；两侧各 60 个逻辑针脚（58 连网、2 NC）无差异；8 组 DRC、ERC 均零；17 个制版包条目。原生 `epcb2` 换算为整数纳米对比 113 条线的网络、层、端点、宽度和 7 个过孔的网络、中心、孔径及外径，完全相符。旧 V1 PCB 和原生入口文件运行前后 SHA-256 未变。
- 本机可编辑工程：`native-replay/astra-pcb-1212/native63/v1/Breathe/Breathe.eprj3`，同级工程子目录须保留。原生报告 `native63/verification.json`、`native63/cli-run.json`，每个布线目录有 `result.json`、`v1/drc.json` 和 PCB。`v2` 是既有构建函数的副产物，未作为本实验交付。未发布 GitHub，未做手工计时、实板、独立板卡或正式评测。

### 产品取舍

1. 保留现有局部改版路径，默认冻结非目标布线。只有用户允许整板重排时启动本实验路径。建立独立的候选目录，不在活动工程上试错。
2. 把生成、布线和验收拆开。先检位号、角度、实际封装和锁定件，再生成原布局与模型布局各自的邻域候选；布线前纳入固定丝印，布线后以完整 DRC 过滤，不能只信布线器完成状态或局部错误消失。均失败则保持原板并出具冲突位置。
3. 当多个候选通过时，给出关键网络、旁路回路、过孔和变更范围对照，避免只按总长选板。下一轮换有晶振和显示总线的独立板，分离模型采样与布线重复次数；同源模型和相同提示优先，异网关标注混杂因素。嘉立创原生导入是本轮验证的落点，不是原生编辑器内直接摆件能力的证明。

## 从赛项目录复跑

Windows，本机安装的 KiCad 10.0.8 含 Python 和标准封装库、Freerouting CLI 2.6.0（环境变量 `FREEROUTING_CLI` 或原练习默认目录；`-mp 30 -mt 1`）、Python 3.12、Node.js 和版本匹配的在线嘉立创桌面客户端。路由器安装记录见[原练习](../../practice/555-breathing/pcb/README.md)。复跑不需要模型密钥。使用新目录，若布线器产生不同结果，以新 DRC 为准；预期失败的命令不要串成遇错即停的流水线。

```powershell
$k = 'C:/Program Files/KiCad/10.0/bin/python.exe'
$py = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
$e = 'experiments/astra-pcb'
$r = 'native-replay/astra-pcb-' + (Get-Date -Format yyyyMMdd-HHmmss)
$a = 'evidence/astra-pcb/a63/answer.json'
if (-not (Test-Path -LiteralPath 'evidence/astra-pcb/task.json')) { & $k -B "$e/task.py" }
& $k -B "$e/test_layout.py" -v
& $k -B "$e/run.py" "$r/base"
& $k -B "$e/run.py" "$r/base-local" --refine  # 本次未通过，下两条从此目录分支
& $k -B "$e/repair.py" "$r/base-local" "$r/base-silk" silk  # 本次未通过
& $k -B "$e/repair.py" "$r/base-local" "$r/base-auto" silk-auto
& $k -B "$e/run.py" "$r/a63" --answer $a  # 本次未通过
& $k -B "$e/repair.py" "$r/a63" "$r/a63-width" width  # 本次未通过
& $k -B "$e/run.py" "$r/a63-local" --answer $a --refine
& $k -B "$e/run.py" "$r/a63-repeat" --answer $a --refine
& $py -B -X utf8 "$e/native.py" "$r/a63-local" "$r/native63"
& $k -B "$e/audit.py" $r "$r/summary.json"
```

独立在线采样会向选定网关发送盲题，可能计费。原调用为 `& $py -B -X utf8 "$e/ask.py" gpt-6.3-astra "$r/new63"`，改模型名与输出目录即可同源复跑。BotCF 可选的同题入口如下，密钥通过本机隐藏输入，不作为命令行参数；先确认账户支持的确切模型名和 Responses 接口，禁止自动降级。

```powershell
$gateway = 'https://botcf.com/v1'
& $py -B -X utf8 practice/555-breathing/tools/api_keys.py set $gateway
& $py -B -X utf8 "$e/ask.py" gpt-6.2-astra "$r/new62" --gateway $gateway
& $k -B "$e/run.py" "$r/a62" --answer "$r/new62/answer.json"
& $k -B "$e/run.py" "$r/a62-local" --answer "$r/new62/answer.json" --refine
```
