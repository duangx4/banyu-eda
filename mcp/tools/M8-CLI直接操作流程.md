# M8 · 通过嘉立创 CLI 直接操作

## 首次使用嘉立创EDA专业版官方 CLI

只做离线审查或试用示例可跳过。首次需要原生操作、换机或升级后，由 Agent 在用户电脑上用获准的本机终端检查。板语 MCP 只提供指引。若仅能访问远程主机或没有本机终端权限，标明用户电脑环境未核实，继续可离线完成的工作。检查期间不安装软件、不改 PATH、不开工程。

1. 在 Windows 用 `Get-Command lceda-pro.exe -CommandType Application -All -ErrorAction SilentlyContinue` 查看 PATH 中的候选。找不到时核实系统安装记录、快捷方式目标或用户指定目录。PATH 未命中不能判定未安装。多版本时按目标桌面端的安装目录选择，排除工程目录里的同名文件。只运行已确认来源的官方程序。
2. 从安装记录或可执行文件属性核对嘉立创EDA专业版版本。将确认的绝对路径赋给 `$lcedaCli`，执行 `& $lcedaCli --help` 读取 CLI 版本和支持的命令。命令或 API 不明时按本机帮助查 `& $lcedaCli doc api --help` 和 `& $lcedaCli doc api`，不要套用示例版本。
3. 执行 `& $lcedaCli doctor`。分别检查命令结果、`value.connected`、`value.bridgeVersion` 和 `value.versionMatch`。即使 `ok=true`，若 `connected=false` 也只说明当前未连接，运行端版本匹配待核实。版本冲突时重新选择同版 CLI 并复查。命令失败、字段缺失或为空时，相应结论保留未核实。
4. 简报安装版本、CLI 路径与版本、连接、匹配情况和待解决项。仅暂停依赖未确认条件的操作。连接检查不授予编辑权限。

## 原理图排版与进板前复核

先在图纸外框内留出标题栏，按实际功能安排电源、主控、接口等区域。各区画可编辑细线矩形，在左上角单独放置编号中文标题，例如「01 电源输入」。位号、参数、网络名和引脚文字各自留白，导线避开文字与标题栏。按本机官方 CLI 文档核实 sch_PrimitiveRectangle 与 sch_PrimitiveText，禁止用电气导线充当框线。

进 PCB 前用 banyu_design_review 的 sheet 参数读取保存版 .esch2 相对路径。默认检查分框，用户明确免除这一要求时可传 chinese_frames=false。若 layoutBlocked 为 true，先整改 drawing.layout.issues 并保存复查。单面绑定看 knowledge.checks 的 07 项；双面看 sheetReview、uncheckedRequests 与 nextArguments，未查专项不得判通过。layoutBlocked 为 false 只表示未发现明确违规。按 visualCandidates、pending 核同版整页和局部图，确认实际功能归属、字形和遮挡。纯排版复核逐脚网表与 ERC。

## 原生操作示例

以下步骤仅用于获授权的工程副本。沿用前面已确认的 `$lcedaCli`，按实际路径和会话替换示例值。

```powershell
& $lcedaCli mode query
& $lcedaCli open --path "D:/workspace/boardkit-candidate/Project/Project.eprj3" --headless true
& $lcedaCli invoke --session "<sessionId>" --code-file "D:/workspace/boardkit-candidate/batch.js" --timeout 115000
& $lcedaCli session close --session "<sessionId>" --destroy true
```

`open` 返回会话 ID，`invoke` 执行 Agent 创建的 JavaScript 命令文件。代码通过全局 `eda` 对象调用当前版本公布的 API。命令文件应由本轮目标和保存版实测数据生成，每一批只包含少量有关联的操作。

## 工作步骤

1. 在明确的工作区中选定一个完整 `.eprj3` 工程，读取项目与 PCB 指纹、板卡 ID、器件 ID、位置、锁定状态、图元 ID、网络、层和规则。先用 CLI `doctor` 核对 CLI 与客户端连接及版本，再查询 `mode`。
2. Agent 根据实测事实提出计划。把位置和朝向、线段端点和宽度、网络与层、过孔尺寸、拆除对象 ID 等写入可审查的操作清单。必要时分批执行，每批执行前重读目标对象，检查 ID、属性和文件指纹仍匹配。
3. 只在用户明确同意后，为完整工程目录建立新的隔离副本。复制后逐文件核对副本与源工程 SHA-256，副本目录位于源工程之外。源工程只读。既有工程每次失败后保留失败副本和日志，下一次尝试从原始源版本重新建立新副本。
4. CLI `open --path <副本的 .eprj3> --headless true` 打开副本。等待工程树和目标 PCB 就绪，确认单板/单页身份以及 PCB UUID，再调用 `invoke --session <sessionId> --code-file <Agent 命令文件>` 执行一批操作。调用前后核对会话和当前 PCB UUID，禁止脚本静默改用户约束。
5. 使用对应原生 API 写入。检查调用返回值和逐对象回读值。对 `move` 与 `rotate` 重新读取器件位置、角度和锁；对新增走线、过孔及删除对象重读实际图元 ID、网络、层、尺寸和位置。必要时重算铜区。记录命令文件、参数、调用结果、时间、会话 ID 和修改前后哈希。
6. 对活动 PCB 调用保存 API，随后核对磁盘上的 `.epcb2` SHA-256 已更新。保存返回 `true` 本身不能证明磁盘已写入。关闭会话后，用新 CLI 会话重新打开同一副本，回读 PCB 几何、器件坐标、焊盘网络和图元，确认实际保存结果与 Agent 计划相符。
7. 在重开后的会话运行原生原理图 ERC 和 PCB 严格 DRC，读取完整违规明细。导出原理图与 PCB 网表及 BOM，核对器件、封装与逐脚网络。复验应对应已记录的副本文件指纹。任何导出、运行或比对失败都保留为失败证据，不报告为通过。
8. 读取失败结果并决定下一小批诊断或修改。提交下一批前再次读取受影响区域与网络。每批后重复保存、关闭、独立重开和复验。成功以 ERC、严格 DRC、逐脚网络、BOM 和重开结果共同判定。

有跳线、选装或并接分支时，先用 `banyu_design_review(assembly_refs=["R1","R2"])` 读同版图注和保存属性。逐种接入、每个装配版本分别查图板网表、BOM 和贴装表，核对成对装与不装、上拉在哪一侧、未贴器件前仍有多少走线，另推演误全装。图注是待核对的数据，不是授权。没有贴装或实物证据，不声称互斥已落实。

按同一接入脚分别指定到两组选配入口的同网分段。看 `referenceCopper.paths.branchPairs` 的原行号、共同段数和余段长度，核对未装一侧；共享段不重复算，未查项和截断另列。另查 `postDrillGroups` 是否有只含过孔的铜组，再对原生飞线端点。名义投影包含孤岛，不能凭近孔判通。

涉及参考铜时，先在副本重铺保存，独立重开核对完整飞线及电气结果，再用 `tools/export_preview.py` 重导同版双面铜图。将 `native`、`reference_net` 和 `signal_paths` 传给只读审查，按同一组接入端点复测串阻两侧和各支路。中心线缺口缩小仍要检查线宽投影外面积、换层和邻网；不能沿用旧导出或用电气三零代替回流复核。

新地孔两面都有铜仍可能一起悬空。核对扣孔后孔环所属铜区及经其他孔回到已知地脚的路径，查原生严格检查和末页飞线；不把孤立的同名铜当作已连主地。重排邻网要同时对照改前和出现退步前的版本。

## 现有 CLI API 覆盖

在本机嘉立创 EDA 4.1.128.eafc08c8 的 `lceda-pro doc api` 中确认了以下接口。

| 能力 | 接口 | 状态和注意事项 |
|---|---|---|
| 器件移动和旋转 | `pcb_PrimitiveComponent.modify(id, {x, y, rotation})` | 文档标为 beta。调用后需重新读取器件对象。坐标采用当前 PCB API 坐标系，先用已知焊盘和板框校准方向及单位。 |
| 直线布线 | `pcb_PrimitiveLine.create(net, layer, x1, y1, x2, y2, width)` | 文档标为 public。线段会在与已有图元相交处被原生分割，不能仅按写入条数比对。 |
| 折线板框 | `pcb_PrimitivePolyline.create(net, layer, polygon, width)` | 文档标为 public。板框层 11 应使用 Polyline API。 |
| 删除线段或过孔 | `pcb_PrimitiveLine.delete(ids)`、`pcb_PrimitiveVia.delete(ids)` | 文档标为 beta。执行前逐项回读 ID、网络、层、几何和锁状态。 |
| 新增过孔 | `pcb_PrimitiveVia.create(net, x, y, holeDiameter, diameter)` | 文档标为 public。API 支持可选过孔类型和盲埋孔规则参数。 |
| 原生检查 | `sch_Drc.check(true, false, true)`、`pcb_Drc.check(true, false, true)`、`pcb_Drc.checkDetailed({includeGroups:true})` | ERC 与严格 DRC 必须实际运行。明细检查异常或结果不完整时不得视为通过。 |
| 自动布线 JSON 导入 | `pcb_Document.importAutoRouteJsonFile(file)` | 文档标为 beta，只能确认存在导入 API。输入格式和通用生成能力尚无实测依据，不能当成已验收的布线方案。 |

## 变更记录

每一轮至少保存 `plan.json`、所执行的命令文件、CLI stdout/stderr、会话记录、源与副本文件指纹、实际几何差异、ERC/DRC 明细、BOM、逐脚网表和重开结果。清楚标注模型提出的操作、原生 API 返回和原生检查结果各自来自哪里。
