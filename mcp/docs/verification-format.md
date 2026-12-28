# 普通 CLI 交付清单 banyu.delivery.v1

适用于单板、单页、可独立复制的目录工程。读取器核对保存版与给定记录的一致性。它无法认证记录是否由官方程序生成、用户是否真的批准或交付件能否在 EDA 中继续编辑。请在另一份验收副本中重开并独立验证。实物、电源极性和机械间距另行核实。

## M11 普通工程写入前核对

将本轮运行号、需求原文及确认记录、来源、允许变化、其余保护对象、失败恢复路径和下表实测值记入本机 plan.json。缺少任何适用项时保持只读，先重查或请用户明确。不得用同名对象、网络名或之前会话猜测本轮目标。

| 时点 | 必须核对的内容 | 停止条件 |
|---|---|---|
| 选定输入 | 改版标明源工程和新副本的独立绝对路径，记录完整文件相对路径、长度与 SHA-256，另记工程和 PCB 指纹。新建记录已确认的电源、接口针序、器件、极性、安装、板框和布线限制 | 源件变动、已有重名目标、输出位于源目录内、新建目录非空或设计规格缺失 |
| 复制前后 | 再读源清单，复制到新目录后逐文件比对两端。每次新尝试独立编号，失败副本不再复用 | 仅复制 PCB、附件遗漏、路径经过链接或任一摘要不符 |
| 调用前 | 记录 CLI 路径与版本、客户端版本和模式。根据当前版本文档和已知焊盘校准 mil、mm、Y 方向、层号和角度。核对新会话 ID、活动路径、板、PCB、原理图和页 UUID | 版本或单位未确认、会话已切换、当前文档与预定路径或身份不符 |
| 小批写入前 | 重查源件和当前副本的预期指纹。以器件 ID、位号、脚号、逐脚网表、网络、层、图元 ID、两端坐标和原宽共同定位目标。逐项记明原值、期望值、单位及保护范围 | 脚号不符、选中另一供电支路、对象不唯一、锁定、未知约束或需要额外改动 |
| 保存和恢复 | 对象回读、实际落盘、会话关闭后再独立重开。每轮均执行 ERC、严格 DRC 八组、网表和 BOM 导出。记录每次调用、错误、漏跑和耗时 | 保存成功但内容未更新、超时、意外重开、证据不全或超范围。停止后先只读检查现场，保留版本及日志，禁止盲目重试 |

仅关闭本任务创建的会话。文档和检查结果均不能代替用户对本次改动的授权。

## 整理和复核

1. 获得授权后先固定需求、原版或新建设计、允许修改的对象及保护范围。改版在隔离副本完成。使用官方 CLI 保存并读回，再关闭首轮会话，另起会话打开同一副本。保留每轮的实际记录。失败或超时先检查磁盘，保留失败目录，在新目录恢复。禁止补造缺失的报告。
2. 在下列目录放置实际证据。每个证据文件非空、上限 32 MiB。基线有再分发权限时可随包附带，否则接收者按约定目录放入原版。路径用正斜线，禁止盘符、上级目录、链接和绝对路径。
3. 从解压后的包根运行 `python -I -B -X utf8 tools/make_delivery_manifest.py D:/work/delivery`。使用已装声明依赖的 Python 3.12。只创建新清单，已存在则停止。整理工具仅计算摘要和摘录首轮标识，不能检查合格性。外层 ZIP 整包摘要应独立交付。
4. 将服务工作区指向 `D:/work`，调用 `banyu_open_project` 绑定 `delivery/project`。向 `banyu_inspect_verification` 单独传 `{"manifest":"delivery/manifest.json"}`。无参沿用历史 verify.json、run.json 与 banyu.verify.v1。TRACK 模式仍单独传 track_baseline、可选 track_report 和 approved_min_mil。混用返回 choose_manifest_or_track。

```text
delivery/
  project/                          当前可编辑 .eprj3 目录工程
  original/                         改版时的原版，目录名由 spec.baseline 约定
  manifest.json                     摘要清单，不包含自己的摘要
  spec.json                         已确认的规格和允许变化
  changes.json                      保存版差异
  README.md                         如何打开、复核、恢复，适用限制
  checks/first/                     session.json report.json sch.json pcb.json BOM.csv
  checks/reopen/                    同上，须独立导出
  reports/review.md                 结果、未解决项、回退
  reports/BOM.csv                   与重开导出逐字节相同
  reports/width.track-cross.json          可选，只核摘要，另做 TRACK 专项复核
```

## 数据字段

JSON 使用 UTF-8，字段名区分大小写，不可重复。摘要为小写 SHA-256。运行号、会话标识和 CLI 版本均为非空字符串，最长 128 字符。时间为 Unix 毫秒整数。

- 清单只包含 `schema`、下述六个公共字段、`evidence`。schema 固定为 `banyu.delivery.v1`。evidence 从交付根目录的相对文件名映射到文件摘要，恰含上表 15 个固定证据文件，存在专项文件时共 16 个。工程由工程指纹单列。附加日志不在清单覆盖范围。
- 两份 session.json 与清单共享 `runId`、`cliVersion`、`operation`（revise 或 create）、`projectSha256`、`pcbSha256`、`identity`。后者为 boardId、pcbId、schematicId、sheetId 的映射，从原生文档核实。工程指纹与绑定返回值相同，以 .eprj3、.epcb2、.esch2、.ecfg 和 .epan2 相对路径到摘要的映射按键排序，用 Python json.dumps 默认 ASCII 转义和紧凑分隔符编码后取 SHA-256。两轮与交付必须一致。
- 会话另含 `phase`（first 或 reopen）、`sessionId`、`startedAt`、`closedAt`、`action`（分别为 save_readback、open_readback）、`outcome`（成功为 completed）、`errors` 和 `skipped` 两个列表。首轮关闭时间须早于重开开始时间，标识不同。超时、中断或漏跑要保留真实失败信息。
- report.json 在诊断报告中记录 runId、phase、sessionId、projectSha256、pcbSha256。保留 `erc`、`errors` 两个数组及 `detailed` 下的 state、checkedAt、totalCount、groups、violations、failedItems、skippedItems。检查时间在相应会话内。无错误时 state 为 passed，总数为整数零，失败项为空列表或整数零，漏检及违规列表为空。groups 含八个唯一的 name、count 对，所有 count 为整数零。
- 八组依次为 Clearance Error、Clearance Error in the same footprint、Physical Error、Differential Pair Error、Connection Error、Netlist Error、Panel Interference、Creepage Error，顺序不限。
- report.json 的 `all` 按位号列出 id、x、y、a、footprint、code、pads。坐标使用原生 mil，角度用度，每个焊盘为 [脚号, 网络, x, y]。sch.json 与 pcb.json 使用原生 components 对象，每件含 props 和 pinInfoMap。props 中读取 Designator、FootprintName、Manufacturer Part 和 Supplier Part，有 Value 或 Manufacturer 时也与 BOM 比较。逐脚核对 pinInfoMap 下各脚的 net 和保存版焊盘。物理焊盘中心容差 0.002 mm。
- BOM 采用逗号或制表符分隔，UTF-8 或含字节序标记的 UTF-16。Designator 中逗号分隔的多个位号须与 Quantity 吻合。每个位号须唯一，使用 Manufacturer、Manufacturer Part、Supplier Part、Footprint、Value 五列与规格逐件比对。缺失料号不能得出一致结论。
- spec.json 含 `request`、`confirmed`（须为 true）、`parts`、`baseline`、`baseProjectSha256`、`allowed`。parts 按位号列出 pins（脚号字符串到网络）和 bom（上述五列字符串）。改版的 baseline 为交付目录内原版相对目录，缺原版填 null 并保留原版指纹。allowed 为事先确认的允许变化数组，其他对象全部保护。必须与实际重算的 banyu_changes.changes 逐项相同，包括 before、after 和字段类型。不得从已改错的工程反推授权。
- changes.json 含 `projectSha256`、`baseProjectSha256`、`changes`、`unresolvedFiles`，取自实际保存版差异。改版不接受未落盘、截断或未解释变化。新建时两文件的原版指纹和 baseline 置 null，allowed、changes 和 unresolvedFiles 为空数组。新建只能核对导出与规格，外形、安装和未结构化要求仍需另验。

## 如何解读结果

`consistent` 表示上述证据一致。改版范围为 matched_saved_changes，新建为 design_exports_only。缺原版为 unverified 和 missing_baseline。stale 表示摘要或工程版本变化，unavailable 表示输入缺失或无法读取，unverified 表示验证不完整或存在冲突。查看 stage、message、rounds 和 mismatches 定位。单轮诊断通过不能代替总判定。原理图源文件的语义、文字报告的准确性、历史记录来源和极性均未独立认证。fabricationApproved 始终为 false。

源码开发者可以在空目录运行 `python -B tests/fixtures/verification/sample.py 临时目录` 生成 valid、wrong-branch、missing-reopen 三组样例。全部使用合成记录，仅用于测试解析器，不随开发包分发。

## 4.1.128 原生保存差异

当线宽改变、工程 profile 与 PCB 文档头的版本和时间严格配对时，banyu_changes 可将限定的保存元数据、末记录终止符、线宽追加历史及铜区随机填充 ID 列入 saveEffects。工程与 PCB 原始文件摘要仍会变动。未解释的历史、附件或文档变化需要另查。

源 POUR 定义保持不变时，实际填充轮廓变化仍计入 changes 的 copper 组。before 和 after 使用有序 pourFill 数组，逐项仅移除随机 id 后按 Python json.dumps(sort_keys=True, ensure_ascii=False, allow_nan=False) 编为 UTF-8，再取 SHA-256。路径、精度、线宽及填充标记均参与。该项必须和预先批准的规格一致。客户端未返回逐子项跳过列表时应明确披露，单列八组执行情况，切勿将缺组或未知执行状态记为通过。
