# 板语 MCP M16 · 只读公测 Beta 3

[安装与自检](#开始试用) · [同版布局与布线比较](#同版布局与布线比较) · [移除注册](#移除注册) · [其他 stdio 客户端](#其他-stdio-客户端)

本版可绑定单板多页工程，对照多个布局布线方案，并用历史版本复查返修结果。新增按位号查选装说明、按实际端点比较分叉余段，以及结合同版原生导出检查参考铜、孔槽、钢网与丝印。

首次操作原生工程时，板语会提示有本机终端权限的助手核对嘉立创EDA专业版、官方 `lceda-pro` 和编辑器连接。可调用 `banyu_design_guide(stage="cli")` 查看步骤。离线审查可跳过。

使用本次更新的 ZIP 和同一发布页的 SHA256SUMS-cli.txt，不使用 GitHub 自动生成的 Source code 包。升级前保留旧 ZIP 和工作区路径。旧版 v1 预览记录缺少工程摘要，须重新导出；入 BOM 不代表已贴装，几何审查不代表可制造。

## 原理图排版与进板前复核

先在图纸外框内留出标题栏，按实际功能安排电源、主控、接口等区域。各区画可编辑细线矩形，在左上角单独放置编号中文标题，例如「01 电源输入」。位号、参数、网络名和引脚文字各自留白，导线避开文字与标题栏。按本机官方 CLI 文档核实 sch_PrimitiveRectangle 与 sch_PrimitiveText，禁止用电气导线充当框线。

进 PCB 前用 banyu_design_review 的 sheet 参数读取保存版 .esch2 相对路径。默认检查分框，用户明确免除这一要求时可传 chinese_frames=false。若 layoutBlocked 为 true，先整改 drawing.layout.issues 并保存复查。绑定工程看 knowledge.checks 的 07 项。layoutBlocked 为 false 只表示未发现明确违规。按 visualCandidates、pending 核同版整页和局部图，确认实际功能归属、字形和遮挡。纯排版复核逐脚网表与 ERC。

## 单板多页与批量预演

单板、单 PCB、同一原理图下 1 至 32 页。多页绑定核对每页目录、标题、归属、UUID 和摘要，返回 sheets；defaultSheetUnresolved 为真时不采信默认页。整板 design_review 只给 partial、sheetReviews 与保存几何，按 sheet 相对路径查详情。跨页电气、整板知识库及单页交付校验不推断通过。任一页变化需重新绑定。

comparison 每案最多 512 条折线（每条 2 至 64 点）、128 个普通通孔，合计线段加孔不超过 2048，仍受几何运算预算限制。整案检查异网净距，不能把跨批未比较的对象当成无冲突。旧顶层 routes 仍各限 16 项。新增铜按叠加计算，不代表撤销原铜；多网整批替换不支持。

普通 PCB 查询的 viaSizeScreen 检查保存的普通过孔。候选在 routing.viaSizeScreen，旧预演在 routePreview.viaSizeScreen。只筛已核对格式的双层 4.1.128 单一默认 RADIUS/viaSize，保存值为 mil 半径，按直径比较；内径 hole_diameter 未给计入 unchecked。无规则、覆盖或编码不明返回 unknown；flaggedCount 以过孔计，最多列 16 例。未判环宽、钻孔能力、有效规则优先级、覆铜导通或原生 DRC。用 tools/test_trial_repair.py 回归。

`banyu_pcb_context` 的 `npthTrackScreen` 独立计算全板非金属圆孔到各铜层直线的标称边缘净距，普通筛选不裁剪该统计。普通查询、单案预演按需在顶层传 `npth_track_mil`；有 routes 时读 routePreview，否则移位读 placementPreview。多案仅在 comparison 内传，对照 savedNpthTrackScreen 和每案 npthTrackScreen。只在已核对对应原生孔距后给筛线，非异网 screen_mil。未给时 belowScreenCount 为 null。详见[审查指南](tools/m9-review.md)。

## 同版布局与布线比较

在已绑定保存版上单传 `banyu_pcb_context(comparison=...)`。示例针对包内 `examples/synthetic/copies/baseline`；把 open_project 返回的 projectSha256 和 pcbSha256 填入对应位置。各方案独立，顺序不代表优劣；可全部否决。不要同时传顶层预演、筛选、路径、图或审查参数。

```json
{
  "comparison": {
    "project_sha256": "<projectSha256>",
    "pcb_sha256": "<pcbSha256>",
    "path_pairs": [{"start": "J1.1", "end": "R1.1"}],
    "screen_mil": 6,
    "candidates": [
      {"label":"move", "moves":[{"ref":"R1", "dx":3, "dy":0}]},
      {"label":"joint", "moves":[{"ref":"R1", "dx":3, "dy":0}],
       "routes":{"replace_trace_ids":["trace-5v-feed"], "lines":[
         {"net":"5V_IN", "layer":1, "width":6, "points":[[80,80],[100,100],[160,100],[180,80]]}
       ]}}
    ]
  }
}
```

- 每批 1 至 6 案，label 去首尾空格后唯一。每案可传 moves（同 placement.moves）和/或 routes（只含 lines、through、replace_trace_ids）。相对移动、线宽、孔径和坐标用 mil。仅支持替换一条同网开放直线链，原端点与层必须恢复。新增普通过孔可传 hole_diameter，未给时只计外径和候选换层意图，不据此建立线链。screen_mil 是共用的布线筛距，不是 DRC 规则。
- 整组返回 partial；逐案看 geometry_only 或 unavailable。版本、批结构、重复标签错误拒绝整批；保护、错网、端点不符等语义错误仅拒本案。savedPositions 按位号对照 positions，savedPaths 按输入顺序对照每案 paths（至多 8 对）。deltaCenterMil 为直距变化；两边均为中心线链才给端到端 deltaPlanarMil、换层及瓶颈差。偏心、取整或未找到线链不可推断电气通断。
- routing.deltaPlanarMil 是新增线段总长减撤下长度；replacement.planarDeltaMil 只计替换网。比较 oldNearest、newNearest 和 deltaGapMil 时看具体对象及包围盒标志。outsideBoard 核走线圆端和过孔外径。warningCount 只统计各提案图元的最近异网障碍和提案之间异网对，列前 6 例。replacement.contactChanges 独立于 otherContactChanges（移位焊盘与保留对象、新增非替换网与保留对象的名义关系），各列前 8 个非保留例子，不按数量推算飞线。复查未覆盖的铺铜、区域、孔槽、丝印及真实回流。此接口不写板、不决定方案、不批准制造。

在解压目录用已安装依赖的 Python 执行 `python -I -B -X utf8 tools/test_comparison.py`，测试仅使用合成数据和临时副本。

## PCB 视觉预览

绑定合成工程后调用 banyu_pcb_preview。默认图像由保存版对象几何绘制，可看整板、局部区域和底面。它帮助定位丝印与焊盘的相对关系，不代表实际字符笔画或嘉立创制造图层。

若要核对原生 Gerber，请先把获准工程副本放入工作区，在工作区中选一个尚不存在的 JSON 输出文件，再用随包独立脚本调用官方 CLI。脚本会复制项目文件到临时目录，在临时副本读取同版 Gerber，并核对源文件摘要。示例命令如下。

~~~powershell
$py = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
& $py -I -B -X utf8 .\tools\export_preview.py `
  'C:\approved-copy\Board.eprj3' `
  'C:\approved-copy\workspace\native-preview.json'
~~~

然后将工程绑定到 MCP 工作区，调用 banyu_pcb_preview，并传 native-preview.json 的工作区相对路径。检查返回图片和 PCB / Gerber 摘要是否对应当前保存版。脚本需要已安装的嘉立创EDA官方 CLI。导出会临时读取独立副本，不能用于替代 ERC、DRC 或人工审图。

适用于 Windows x64、64 位 Python 3.12 和 DeepSeek Harness 桌面版。先启动一次 Harness，关掉后再安装。首次需联网安装 Python 依赖。随包合成工程无需嘉立创 EDA。公开测试期间请使用随包合成示例。

**本次只测工程理解、差异审查和布局布线预演。** 不提供自动改板、自动布线或投产批准。客户端可能把工具结果发给模型，请只绑定合成示例。请勿授权其他工具写入工程。安装会修改所选 Harness 配置并保留备份，已有板语用户请保留原 ZIP 和原工作区路径以便回退。

## 开始试用

把原始 ZIP 和同版 SHA256SUMS-cli.txt 放在新建的空目录。在该目录打开 PowerShell，执行以下命令。若 Python 安装在其他位置，请修改第一行。
~~~powershell
$py = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
$zip = (Resolve-Path '.\Banyu-MCP-M16-public-beta3-cli.zip').Path
$expected = ((Get-Content -LiteralPath '.\SHA256SUMS-cli.txt' -ErrorAction Stop -Raw).Trim() -split '\s+')[0]
if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $expected) { throw '校验失败，请重新下载' }
Expand-Archive -LiteralPath $zip -DestinationPath '.\trial'
$ws = (Resolve-Path '.\trial\examples\synthetic').Path
& $py -I -B -X utf8 $zip --install --profile desktop --workspace $ws
if ($LASTEXITCODE -ne 0) { throw '安装失败，请保留错误信息' }
& $py -I -B -X utf8 $zip --check --profile desktop --workspace $ws
~~~

自检应列出 15 个工具。重启 Harness 后，分别发送以下两条消息。

> 只使用板语只读工具，列出工程，打开 copies/baseline。告诉我 J1 每个引脚连接的网络并列出依据。

> 分别对比 copies/widen-5v 和 copies/wrong-5v 与 copies/baseline 的差异。要求只加宽 5V，指出哪个版本改错了支路，给出网络和线宽证据。

请反馈是否安装成功、能否查到工程、有没有识别出错误支路、哪一步最难理解。仅提供脱敏错误摘要和版本信息，勿附密钥、完整日志或真实工程。

## 移除注册

在同一 PowerShell 窗口执行下行，然后重启 Harness。保留安装文件和示例。恢复旧版请用旧 ZIP 重新安装并指定原工作区。
~~~powershell
& $py -I -B -X utf8 $zip --remove --profile desktop
~~~

## 参考资料

以下为只读接口说明。涉及原生操作的说明不属于本次试用任务。

准备 Windows x64、Python 3.12、一个支持 stdio MCP 的客户端和本 ZIP。首次安装依赖需要联网访问 Python 包索引。试用随包合成案例只需这些软件。可选 OCR 使用 Windows OCR，原生操作另需兼容的嘉立创EDA、官方 CLI 和相应器件库。本包的版本、文件摘要和依赖见 [VERSION.txt](VERSION.txt)、[SHA256SUMS.txt](SHA256SUMS.txt)、[requirements-dsh.txt](requirements-dsh.txt) 和[第三方说明](THIRD-PARTY.md)。

## 继承的 M12.5 功能

精确核对 TLV75533PDRVR 的 DRV 封装与 TLV75533PDBVR 的 DBV 封装，参考 TI SBVS320D 第 3–6 页。直通或串联保护的受电路径都需给出工况。热阻仅供估算，500 mA 压差不代替其他负载的保证值。

精简运行目录：在开发树 mcp 目录使用已安装 requirements-dsh.txt 的 Python 3.12 执行 `python -I -B -X utf8 tools/runtime_snapshot.py 新目录`。仅创建不存在的目录，带 src、CLI 与审查指南、独立导出脚本及依赖清单，不装环境或改配置。加 `--verify` 对照当前开发树和摘要清单复核，实调 15 工具只读声明、七阶段指南、CLI 资源和两项提示。核验失败的目录不可使用。

双面审查返回 `partial`，按 `sheetReview`、`layoutBlocked` 与 `uncheckedRequests` 分项处理；不读未支持的资料、交付或工况路径。保存首份响应，使用 `nextArguments` 仅续查几何到 `nextOffset` 为空，核对工程、板和图页三个摘要，变化则整组重查。盘内/孔内汇接单列，近邻端点按 0.001 mm 网格单列，不合并为连通证据。用 `banyu_pcb_context(include_review=true)` 查同层共端分支、窄段与孔数；用 path_pairs 分别核对模型指定的去耦供电与回地脚，偏心估计不计算精确绕行比。

绑定当前版后，调用 `banyu_design_review(history=["rev1", "rev2"])` 可选传入一至两个同板历史目录（工作区相对路径，旧到新，仅首屏）。看 `progress.summary`、`nextAction` 和四类分项。`comparison` 只比较保存几何，不推断电气通过。无历史不统计轮次，不保存会话。换对象标识会影响匹配；字形计算截断、单版超过 20,000 个不同命中或历史不可信时保留当前审查，比较不可用。详见[续修说明](tools/m9-review.md)。

在获准的隔离副本运行 `python -I -B -X utf8 tools/export_preview.py 工程.eprj3 新文件.json`，旧 v1 缺工程摘要须重导。预览和审查共用 v2。例：`banyu_design_review(native="cam.json", reference_net="GND", signal_nets=["SIG_A","SIG_B"])`。只使用实际网名，不猜参考网。manufacturingEvidence 核工程、PCB、ZIP、板框及两面走线块；仅支持指定格式的正极性双层 Gerber 和显式公制孔表。核对同面丝印净距、精确型号的顶面接口定位孔和固定槽、双面钢网压孔与信号对另一面参考铜的投影（最多 16 网）。可指定 decoupling_pairs 对照供地线链及扣孔铜拓扑，参数见[硬件审查](tools/m9-review.md)。未匹配、未指定或缺层不作为通过。摘要不能认证来源；不能证明走线阻抗、实际回流、额定负载或实物配合。

核对选装时，给已绑定工程的 `banyu_design_review` 传 `assembly_refs`（1 至 16 个互异位号）。`assemblyEvidence` 并列图页独立标注、入 BOM 等属性、PCB 同网脚；不代替导出 BOM、贴装表或实装检查。整网参考铜按面同时列中心线及名义线宽投影缺口。

传同版 `native`、`reference_net` 和从同一起点到不同选配入口的 `signal_paths`，可在 `referenceCopper.paths.branchPairs` 对照分叉后的平面长度和换层。断开后端器件不等于消除了前面的铜线。另查 `referenceCopper.postDrillGroups` 中仅含过孔的组，避免把孤岛当成接回目标地脚的参考面。

检查信号回流时，向 `banyu_design_review` 提供同版 `native`、`reference_net` 和 `signal_paths`（1 至 16 个含 `start`、`end`、`net` 的同网贴片脚分段）。在 `manufacturingEvidence.referenceCopper.paths` 查指定链的分面缺口、线宽投影外面积和换层。串阻两侧、不同接入和支路分列。示例与限制见[硬件审查](tools/m9-review.md)。

同版 `native` 可选 `silk_limits`，按工艺依据分别指定 `window_mm` 和 `exposed_pad_mm`（毫米，无默认筛线）。逐面查看丝印压开窗、相切、正净距、开窗内焊盘铜及板外丝印。多页接口须能唯一定位到一页；机械推荐图差异不等于实物干涉。详见[审查口径](tools/m9-review.md)。

单独传 ldo_scenario 可做线性稳压条件试算。ref 为已绑定位号；vin_max_v、vout_min_v 是芯片脚输入上界与输出下界；external_ma、onboard_output_ma 和 ground_ma 分别是外载、板载输出和静态地电流，单位 mA；ambient_c、theta_ja_c_w、screen_c 必须分别明确给出环境温度、热阻假设和工程筛线。thermalScenario 只核位号并计算功耗和余量，不替代工况文件审查、型号适用性、供电许可或实测。

无 PCB 板框可用 banyu_design_review 的 sheet 参数单读 .esch2。绑定后请检查 knowledge.powerInput 的缺项。
交付审查优先读取 verification/final_verification_summary.json。索引存在但失效时请重新导出。没有索引时，在交付目录根部放 SHA256SUMS.txt 和唯一工程 ZIP，清单记录工程 ZIP 的 SHA-256 和文件名。包内 project/ 须与绑定工程文件集合和摘要一致，deliverables/ 内七项文件须与交付目录下同路径散件逐字节一致。缺包或摘要时只列发现的文件。PDF 仅核文件头与摘要。

七项包括 BOM 和完整位置表各一份 CSV、XLSX，原理图 PNG、PDF 和 Gerber 钻孔 ZIP。支持最多三层子目录。改名后按嘉立创导出表头、原理图文件名中的 Schematic、原理图或电路图、制造包内 GTL、GBL、GKO 识别。SMT 专用表不能代替完整位置表。跳过 evidence、verification、project 和隐藏目录。查看 knowledge.delivery 的 resolved、candidates 和 diagnostics，遇到同类多份请核实后重新打包。

DRILL 比对制造 ZIP 内 Drill_PTH_Through.DRL、Drill_NPTH_Through.DRL 和可选的 Drill_PTH_Through_Via.DRL 的孔中心，槽孔仅比较中点。PASTE 对已匹配的 TLV75533PDRVR 顶面裸露焊盘计算 GTP 连通开口数和覆盖率。TI DRV0006A 的 0.125 mm 钢网和 88% 覆盖率仅为示例。请与贴装厂确认工艺，另行核对混装、图纸与实际投产孔表。

选型前可用 `banyu_design_guide({"stage":"schematic","mpn":"AMS1117-3.3"})`。绑定后用 `banyu_design_review({"power_case":"load.json","delivery":"exports"})`。未导出时省略 delivery。以下是假设工况，保存为工作区相对路径 load.json。没有外部约定时省略 pinout 和 indicators。

~~~json
{
  "rail5_mA": 300,
  "rail3_mA": 50,
  "internalMax_mA": 36.9,
  "sourceMin_mA": 500,
  "vinMin_V": 4.75,
  "vinMax_V": 5.25,
  "ambientMax_C": 65,
  "simultaneous": true,
  "regulator": {
    "ref": "U1",
    "seriesOhm": 0.85,
    "outputAux_mA": 18.5,
    "ground_mA": 11,
    "tjMin_C": -40,
    "tjMax_C": 125,
    "thetaJA_C_W": 65,
    "thetaSource": "datasheet"
  },
  "pinout": {
    "J2": {
      "1": "5V",
      "2": "3V3",
      "3": "GND"
    }
  },
  "indicators": {
    "D1": "5V",
    "D2": "3V3"
  }
}
~~~

- 03 和 04 共用下方八个基础字段。internalMax_mA 已含板上输出负载 outputAux_mA、地电流 ground_mA 和其余板内支路，外载另计。seriesOhm 为板端到稳压器的串联路径假设，不重复扣线损。也可用 pathDrop_V 直接指定路径压降，两项互斥。可将 outputMin_V、outputMax_V 填入 regulator，分别按输出下沿评估耗散、上沿评估稳压余量，默认均取 3.3 V。支持已识别的 USB-C 直通与串联保护路径。按精确版本、负载与结温查压差，热损耗用最高输入，thetaSource 可取 scenario、evaluation、datasheet。铜面积与示例热阻不能证明实板连续能力。
- 05 逐端核回路与极性。AMS1117-3.3 和 TLV755P 的判据分开。TI 只核已收录的 DBV 和 DRV，EN 接 IN，DRV 裸露焊盘接地。可附 `"capacitors":{"C1":{"mpn":"CL21A106KAYNNNE","bias_V":5.25,"tempMin_C":-40,"tempMax_C":85,"biasRetention":0.6,"tempRetention":0.9}}`。各保留率在 0 到 1 之间，另扣初始容差。只试算指定温区覆盖最高环境温度时的单件值。须另查实际器件温度、偏压曲线、老化与 ESR。
- 06 按完整脚号和网络名核外部约定。顶层邻近文字仅供比对。LED 限已核型号和独立高侧串阻，按固定 VF 范围试算。接线符合也要复核实物极性、曲线和功耗。资料冲突或工况改变后重新检查。

## M12.2 已有能力

- 摆件前用 layout 查板边，布线后用 routing 查地孔，导出后用 delivery 查 BOM。确认屏蔽要求时传 `banyu_design_review({"delivery":"exports","shield_stitching":true})`，未知时省略该参数。不会批准删孔。
- 09 限同版双层正极性铜、直线板框与公制绝对坐标 PTH。坐标为保存版原点，右下为正，单位 mm。仅在固定铜面试断层间连接。地脚中心 3 mm 内优先保留，距边不超过 2 mm 且距最近地脚至少 4 mm 才列精简复核候选。这是筛选参数，须再核阻抗、回流和屏蔽。
- MECH 限顶面 HRO TYPE-C-31-M-12 指定封装与矩形板，比较沿插拔方向的双孔距边与厂图推荐值。未传 delivery 时限保存版。插合须实测。
- TABLE 回读清单内 bom/BOM.csv、bom/BOM.xlsx、bom/BOM_utf8.csv、manufacturing/pick_and_place.csv 和同名 xlsx。原生 CSV 限 UTF-16 制表符，UTF-8 版用逗号。位置表按原生 Y 向上、mm 与角度核对。混装需另核钢网和贴片过滤。缺件或不同版的证据不沿用。

保留 15 个只读工具及 M11 的调用方式。知识结果在 `knowledge`，不计入原几何 `total`。先看 `conflicts` 与 `unresolved`。风险等级表示该类问题潜在影响，判定状态另列。相符只覆盖列出的事实。不会认证资料来源、批准制造或自动执行 CLI。

- 选型前用 `banyu_design_guide({"stage":"schematic","task":"USB-C","role":"sink","mpn":"TYPE-C-31-M-12"})`。可选 footprint 为完整封装名，最多给三个问题。无匹配时查原厂页表，不借近似型号。
- 仅有图页时用 `banyu_design_review({"sheet":"sch/P1.esch2","chinese_frames":true})`。sheet 单独读取，不绑定工程。缺整页渲染时只能列图元和离线符号疑点。
- 绑定保存版后，示例 `banyu_design_review({"delivery":"exports","usb_role":"sink-discrete-no-detect","chinese_frames":true,"power_case":"load.json"})`。只传用户指定的工作区相对路径和已确认条件。可省略任何字段。分立受电仅支持已核型号和无电流识别方案，控制器用 sink-ic，供电端用 source。只读取保存的 PCB 焊盘网络及对应原理图属性，未证明实物导通。
- delivery 内 verification/final_verification_summary.json 的 filesSha256 应逐一匹配工程文件相对路径及 SHA-256。deliverables 下 manufacturing/gerber.zip、schematic/schematic.png 用 bytes 及 sha256 关联。存在该索引时按旧版格式核验，未提供的项目保留缺证。缺少索引时按上文工程 ZIP 流程核验。清单一致不证明来源，忽略其中自述的 ERC、DRC 或通过结论。正极性同侧 Gerber 名义求交，位置单位 mm，命中及近邻各最多展示 12 项，标注为位置候选。独立空层待核，不保证制造间隙。改版后重绑、重导、重查。
- power_case 仅作双路同时供电的条件演算。示例 `{"rail5_mA":110,"rail3_mA":125,"internalMax_mA":15,"sourceMin_mA":300,"ambientMax_C":40,"vinMin_V":4.75,"vinMax_V":5.25,"simultaneous":true}`。预算余量 50 mA，持续能力仍未核实。不能传入审批、通过或实测结论。

## 新建与审查

- 制定方案前调用 `banyu_design_guide`，无需已有工程。按需要指定 `stage` 为 `plan`、`schematic`、`layout`、`routing`、`delivery` 或 `cli`；最后一项可在没有 Prompt 面板的客户端直接获取 CLI 指引。指导不是检查结果。
- 设计值、引脚或 CLI 参数不明时调用 `banyu_design_guide({"stage":"uncertain"})`。先列依据、条件和缺口，暂停依赖未知值的操作。服务还提供两个静态资源 `banyu://design/cli` 和 `banyu://design/workflow`，客户端不支持资源时直接用工具。
- 布局或布线保存后，以 `banyu_open_project` 重新绑定指定版本，确认返回 `bound`，再调用 `banyu_design_review`。可用随包 `copies/baseline` 复现一个独立直角。返回定位使用 EPCB2 原始 mil 坐标。每次改动后重新绑定，不复用旧结果。
- 几何检查覆盖普通顶面直角矩形和直边多边形贴片焊盘与过孔钻孔、邻件顶丝印直线笔画的相交，以及同网同层恰好两条共享端点的直角。查看 `coverage` 和 `unchecked`；不能替代 Gerber、文字碰撞、原生检查和实物验证。
- `schematicDrawing` 只统计原理图页上的独立图形线索。`no_separate_graphics` 表示没找到独立图形，不能把模板内图框、标题文字或电气导线当作功能框。仍须查看导出图，逐区检查符号与文字。
- `reference` 仅传用户指定资料在工作区中的相对路径。支持整行“尺寸不超过 35×25 mm”“最大板宽 10 mm”“R1 = 5.1 kΩ”等。按 `page`、`start` 读最多 40 行，按 `parameterEvidence.source.nextStart` 翻页。阻值只与原理图唯一位号的 Value 比对，不能推断实际电阻、器件额定值或工况。
- `available` 只是读取成功。`parameterEvidence` 的 `conflict` 须先解决，`partial` 仍有未核实项或未覆盖页行，`compared` 也仅指当前可解析项目。资料真伪、OCR、电压等不得自证。未提供资料时为 `not_provided`，不能用自己编的资料或自报通过字段补证。两个新工具拒绝未知参数。

## 其他 stdio 客户端

解压 ZIP 后在解压目录创建虚拟环境并安装明确列出的依赖。下例中的 `$py` 是上文选定的 Python 3.12。

```powershell
& $py -m venv .venv
& .\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-dsh.txt
& .\.venv\Scripts\python.exe -m pip check
```

按客户端的 stdio 配置方式设置 `command` 为解压目录的 `.venv\Scripts\python.exe` 绝对路径。设置 `args` 为 `["-I","-B","-X","utf8","<解压目录绝对路径>/src/banyu/stdio.py","--workspace","<工作区绝对路径>"]`，如有 `cwd` 则填解压目录绝对路径。首次试用使用解压目录下的 `examples/synthetic` 作为工作区。重启服务后，在客户端实际执行 `banyu_list_projects`。

## 三个随包案例

案例都是自制合成保存数据，供只读查询和复核。案例通过不代表嘉立创EDA可打开，也不代表真实 ERC、DRC 或制造通过。每个案例可从新会话独立执行。记录客户端、日期、耗时、工具参数和结果。修改实验用另存的副本。

| 案例 | 请求或工具调用 | 核对结果 |
| --- | --- | --- |
| 1. 查板 | 绑定 `copies/baseline`，调用 `banyu_project_overview`，再查 J1 各引脚。 | 5 件器件，J1.1 为 `5V_IN`，J1.2 为 `3V3_IN`，J1.3 为 `GND`。找不到工程时先检查服务工作区。 |
| 2. 比较改版 | 规格只允许把顶层 5 V 电源进线由 6 mil 加宽到 10 mil。分别绑定 `copies/widen-5v` 和 `copies/wrong-5v`，每次调用 `banyu_changes({"baseline":"copies/baseline"})`。 | 正例只涉及 `trace-5v-feed`。错例改了 `trace-3v3-feed`，同时漏改 5 V。分别用 `banyu_inspect_verification({"track_baseline":"copies/baseline"})` 可查看原下限和现下限，线宽本身合规的错支路仍应拒绝。 |
| 3. 交付复核 | 绑定 `delivery/valid/project`，调用 `banyu_inspect_verification({"manifest":"delivery/valid/manifest.json"})`。再用同样方法核对 `delivery/wrong-branch/project` 和同目录交付清单。 | 正例应返回 `consistent`，错支路应拦截，即使随包合成 DRC 记录为零。核对 `fabricationApproved`，两例均为 false。 |

## 接手你自己的工程

把获授权的完整文件夹工程复制进单独的工作区，保留 `.eprj3` 与所有配套目录。改版时另存原版和候选，先确认身份、尺寸单位、规则、改动目标、保护对象与允许的动作。新建时先确认供电、连接器针脚、安装尺寸、器件来源和验收工况。可从以下要求起步。

> 在空的试用工作区规划一块 5 V 供电的 LED 指示板。先向我确认输入接口、极性、板尺寸和限制，确认后再调用官方 CLI 另存可编辑工程并复验。

> 将原版复制到隔离目录，只将我指定的顶层 5 V 支路从 6 mil 改成 10 mil，保留 3.3 V、规则和其它几何。请先读回对象并核对授权，再执行改动。

查看[原生 CLI 操作流程](tools/M8-CLI直接操作流程.md)及[交付清单格式](docs/verification-format.md)。按[原生复验说明](docs/native-trial.md)准备环境。使用自己的授权输入及现场导出进行两轮 ERC、严格 DRC、网表、BOM 和范围检查。保存、关闭、重开并复核，交付原理图、PCB、BOM 及报告。每次工程落盘变化后重新绑定。原生线宽历史记录的高级交叉校验需要外部源码中的 `experiments/omp-base/check_m10_drc.py` 及其依赖，如需运行请从对应板语源码版本取得。随包的保存版线宽比较可单独运行。

## 切换、升级与移除

- 切换工作区时用同一个 ZIP 重新运行 `--install --workspace <绝对路径>`。重复安装同版本和同目录会沿用现有注册。随后执行 `--check`，重启客户端并实际查工程。
- 工作区丢失时先恢复目录，或指定新的已存在目录重新安装。依赖安装报错时保留原配置，恢复网络并重跑相同命令。工具未出现时先核对 profile、`DSH_HOME` 和客户端诊断，再重启客户端。未检测到 CLI 或缺少库时仍可查随包合成数据，等待原生环境补齐后再做工程改动。
- DSH 受管注册标识沿用 `mcp-banyu-m7`，安装在 `DSH_HOME/mcp/banyu-m8/<ZIP 摘要前缀>`。升级时用新 ZIP 安装并保留旧 ZIP，回退时用旧 ZIP 重跑安装，指定原 profile 和工作区。脚本遇到手工同名条目或编辑过的受管段会停下。请在本机核对，再处理冲突。
- 用当前已注册版本的 ZIP 执行 `--remove --profile desktop`，只移除受管注册段。配置修改前会建立同目录 `.bak`。安装文件、试用目录、工程和备份保留在原处。需要恢复历史配置时先对比备份与当前补丁，保留其他插件的后续修改。
