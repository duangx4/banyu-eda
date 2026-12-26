# 板语 MCP · 嘉立创 EDA 工程审查助手

#嘉立创EDA AI生态热身赛

**电源线加宽了，另一条支路也被改了吗？** 板语让你的 Agent 读取嘉立创 EDA 工程，对照改版前后的焊盘、网络、走线和铺铜，核对检查报告，找出超出授权范围的改动。

## 用 DeepSeek Harness 试一次

M11 候选版提供 **12 个只读工具和 3 个提示词**，兼容 MCP stdio。首次试用可以只用随包合成工程，无需提供自己的设计。客户端可能将工具结果发给所选模型，请先确认数据设置。

已有 `Banyu-MCP-M11-candidate.zip` 可直接按[包内中文指南](packaging/README.md)操作，指南中的文件路径以解压目录为准。使用源码时，请在 `feature/mcp-m11` 分支根目录打开 PowerShell。准备 Windows x64 和 Python 3.12，先启动一次 DeepSeek Harness 桌面版。首次安装需要联网下载 Python 依赖。

```powershell
$py = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"  # 按实际安装位置调整
& $py -I -B -X utf8 tools/mcp-dsh/build.py --candidate
if ($LASTEXITCODE -ne 0) { throw '构建失败' }
$zip = (Resolve-Path '.\native-replay\Banyu-MCP-M11-candidate.zip').Path
$trial = Join-Path $env:TEMP ('Banyu-' + [guid]::NewGuid())
Expand-Archive -LiteralPath $zip -DestinationPath $trial
$workspace = Join-Path $trial 'examples\synthetic'
& $py -I -B -X utf8 $zip --install --profile desktop --workspace $workspace
if ($LASTEXITCODE -ne 0) { throw '安装失败' }
& $py -I -B -X utf8 $zip --check --profile desktop --workspace $workspace
```

安装会注册到 `desktop` 配置。重新打开对应的 Harness，发送下面的请求。

> 用板语列出工作区工程，打开 copies/baseline。告诉我指示板有几个器件、几个焊盘，J1 各针接到哪些网络。只读检查。

检查调用记录中的 `banyu_list_projects` 和 `banyu_open_project`。合成工作区应列出 **7 个工程**，其中 `copies/baseline` 有 **5 个器件、11 个焊盘**。试用目录位于系统临时目录，长期使用请按[指南](packaging/README.md)切换到持久工作区或卸载。其他客户端见 [stdio 接口说明](MCP接口说明.md)。

## M11 验证到哪一步了？

| 场景 | 已核实的结果 |
| --- | --- |
| [独立打包](evidence/mcp/m11/06-package.md)与[隔离安装](evidence/mcp/m11/06-install.md) | 验证了安装、升级、回退和移除。本机 Harness 的 Cordis 桥已调用服务并读回合成工程。 |
| [RailCheck 原生改版](evidence/mcp/m11/05-native.md) | 在隔离副本把 HIGH 从 7.0866 加宽到 10 mil，LOW 保持不变，并核对两层重铺铜。保存、重开和换目录复验通过，ERC 和返回的八组严格 DRC 均为零。 |
| [改版范围核验](docs/verification-format.md) | 将授权支路改成 LOW 后，同一份原生结果被判为范围不符。仅凭 DRC 为零无法确认改对了支路。 |

MCP 只读取已保存的文件。新建工程、修改副本和重新运行 ERC/DRC 需由获授权的 Agent 另行调用[嘉立创官方 CLI](docs/native-trial.md)。原生案例使用本机自制板，试用包只含合成样例。桌面 Harness 中由模型从空目录独立完成设计仍待验证，以上结果不代表实板测试或打样放行。

[项目进度](MCP项目进度.md) · [保存版分析与限制](evidence/mcp/m11/03-analysis.md) · [普通副本比较](evidence/mcp/m11/04-ordinary-copy.md)

## 历史案例与复跑记录

### DRC 清零了，走线修好了吗？

同一块 555 练习板上，三份改版都得到原生 DRC 0。把线宽下限恢复到 5 mil，真正加宽的版本仍为 0，仅放宽规则的版本有 2 段违规，混合改版还有 1 段违规。点开[离线演示](evidence/mcp/M10-track.html)切换五种改版，查看具体线段、铜层和实测结果。网页端请先下载 HTML 再打开。

用 `banyu_open_project` 绑定改后工程，调用 `banyu_inspect_verification` 并传入 `{"track_baseline":"before/Breathe"}`，即可按原下限和新下限分别列出改后违规段。默认按保存版推算。若要核对原生检查，按[复现说明](evidence/mcp/M10-track.md)生成并指定本机记录。仅覆盖双层板单一默认规则下的直线最小线宽。

### 模型能按要求改对一条支路吗？

[M10 首轮实测](evidence/mcp/M10-rail.md)中，DeepSeek 自选查询并提出线宽修改，受限执行器用官方 CLI 改副本并重开。两组都完成了 5 V 改版，也都把 3.3 V 认成另一支路。范围检查拦下了错误提案。实验脚本独立于 M9 只读服务。

### 同网两颗电容，哪条供电线更短？

**路径追不全，先查哪里？** 向 `banyu_pcb_context` 传入 `{"path_pairs":[{"start":"U2.1","end":"C7.2"}]}`，查看 `pathEvidence[0].endpointComparison`。公开 555 板上这两个地线分支的最近线端相距约 0.0028 mil，原生严格 DRC 为零。最近点只供定位，不能据此判定断路。[同板故障与反例](evidence/mcp/M9-endpoints.md)

[原生 CLI 断线与恢复实测](evidence/mcp/M9-roundtrip.md)在 555 隔离副本删掉一段线，核对两处断连，再在新副本恢复并重开。路径标记为 `rounded_line_candidate` 时，表示端点可能因保存精度而有微小差异，须核对原生检查。

只看路径摘要时，将 `{"paths_only":true,"path_pairs":[{"start":"U2.8","end":"C5.1"},{"start":"U2.8","end":"C7.1"}]}` 传给 `banyu_pcb_context`。去掉 paths_only 可查逐段坐标和过孔。[DeepSeek 合成题对照](evidence/mcp/M9-path-ab.md)记录了原始对象、仅路径 ID、摘要和详情四种输入的准确率与消耗。

在公开 555 练习板上，U2.8 到 C5.1 的走线长 2.75 mm，全在顶层。到 C7.1 的走线长 18.72 mm，经过两个过孔。两条路径最窄处都是 0.27 mm。用 `banyu_pcb_context` 的 `path_pairs` 可以按线段和过孔 ID 复核这些结果。地线要单独追踪，电容用途和去耦效果还需结合手册与实测判断。

[12 个只读工具同时可见的试验](evidence/mcp/M9-path-catalog.md)中，DeepSeek 在新旧说明下均主动查全 3/4 块合成板，答对 12/16 对。另 6 道非路径题均答对且未误用路径查询。第四块板上两组都漏传了焊盘对。[三工具对照](evidence/mcp/M9-path-description.md)中观察到的说明差异没有重现。另见[自主选工具初测](evidence/mcp/M9-path-choice.md)。完整客户端尚未验证。

按[开发记录](evidence/mcp/M9-paths.md)安装测试依赖后，运行以下命令，打开生成的 `native-replay/M9-paths.html` 切换查看两条路径。

```powershell
& .venv/Scripts/python.exe -X utf8 experiments/omp-base/check_m9_paths.py --html
```

## 早期工程实验与背景

以下记录涵盖早期独立工具和原型。M6、M7 的写入能力不在当前 MCP 接口中。

[STM32 主控板试用与复跑](evidence/omp/toolchain/terminal-pilot.md) · 终端和 JSON 委托已用同一合成题完成跨轮接单、原生工程交付、电源口换边和重开复验。真人独立试用和实板验证待做。

板语面向已经用开发板或模块跑通原型、准备制作第一块定制 PCB 或修改现有板子的嵌入式开发者、竞赛队电控成员和创客。用户提供嘉立创EDA工程与自然语言改版需求，板语负责澄清关键约束、计算电气参数、提出适用规则，并在工程副本中完成可追溯的局部改版与结果核验。

项目申报定位为 AI Agent 赛道的“许愿式硬件开发”。首版先做已有工程改版，再逐步扩展到从设计意图生成完整硬件工程，并吸收 AI 辅助 DFM 检查能力。

## 早期原型验证结果

- **组合审板已在 X1 跑通。** 输入“检查电源线的直角，给我一个改法”，Astra 在 C.10 上依次选择夹角、参考铜和阻焊检查。本机测试确认后执行固定方案，副本解压重开后目标直角从 3 处降到 0 处。C.11 同题只查夹角就停止。555 Rev B 复用了两项检查。[复跑与验收记录](evidence/omp/toolchain/README.md) · [项目进度](docs/项目规划.html)
- [B05 Rev C.11](evidence/banyu-bench/B05/revC11.md) 已解压重开复验。C.7 到 C.11 使用本机专项脚本，钢网开口与孔心外的双臂直角已降至零。107 组参考铜无新增缺口，ERC 和严格 DRC 均为零。四层制造规则与过孔工艺待复核，尚未放行打样。
- [B05 Rev C.6 连续改版](practice/B05/CriticalResults.md)从冻结 C.2 依次完成 SDIO、CAN、降压和晶振调整。评审包已解压重开，99 个器件与模型、356 个逻辑脚、73 个网络，ERC 和严格 DRC 为零。SDIO 回流、板厂阻抗与实板性能待核，尚未放行打样。
- [B05 Rev C.3 SDIO 改版](practice/B05/SDIO.md)已通过原生副本验收。四根数据主线各两孔，组内长度差从 6.174 mm 降到 3.668 mm，各数据线与时钟的最大差为 9.149 mm。单端阻抗和实板写卡待测。
- [B05 Rev C.1 过孔纠错](practice/B05/C22.md)：解压重开后复核 326 个钢网开口与 206 个过孔，C22 从交叠 0.180 mm 改为净距 0.320 mm，ERC、严格 DRC 均为零。[改版对照](evidence/banyu-bench/B05/c22-result.json) · 未打样。
- [B05 Rev C.2 TPS2116 输入旁路布局](practice/B05/PowerBypass.md)：从冻结 C.1 副本改版并重开复核；99 件、356 个逻辑脚、BOM 不变，ERC/严格 DRC 为 0，Gerber 钢网过孔重叠为 0。[结果摘要](evidence/banyu-bench/B05/power-bypass-result.json) · 未打样，性能仍待台架验证。
- 已完成嘉立创EDA官方 CLI 的工程打开、修改、保存、重开、BOM 和 Gerber 验证。
- [B05 机器人记录仪改版对照](https://duangx4.github.io/banyu-eda/b05.html)可查看 C.2 到 C.6 的四次局部改版、四版参考平面与 C.7 到 C.11 的专项复验记录。
- 已完成 555 呼吸灯板 V1、V2 的工程和仿真。[原生 2 秒版 Rev B](practice/555-native/RevB.md) 已解压重开，非地过孔从 3 个减至 0 个，检查了 210 对模型和三个电压下的 LED 波形，尚未打样。
- [原生 555 重建](practice/555-native/README.md)从空工程开始，用嘉立创器件库和官方 CLI 完成已知电路，重开后核对 21 件、61 个逻辑脚、63 个物理焊盘和 21 个模型绑定。[验收摘要](evidence/555-native/verification.json)记录了编辑器检查和理想 RC 计算，未作实物验证。
- 已建立项目规划、验收表、J2 连接器改版工作单和 PCB 布局布线 Skill。
- [555 R4 改版案例](cases/555-r4/README.md) 已通过结构化规格驱动的周期计算、工程副本改版和缺参拦截验证。
- 555 案例已通过 Astra 和 Sol 网关模型的三工况实跑。
- [J2 电池接口改版](experiments/omp-base/README.md#j2-侧插工作单)已接入 OMP。Astra 和 Sol 各通过四项预检，独立测试副本已重开并核对 60 个引脚。[测试记录](evidence/omp/j2.json)包含反极性和外壳干涉拦截，实际线束和外壳仍待验证。
- [X1 同网锐角复核](practice/B05/BoardCheck.md#同网锐角)可定位到层、网络、坐标和过孔。新候选会检查新增的折返和分支，C.6 保留为原始对照。

历史资料中曾使用“硬件许愿机”作为工作名。当前公开项目名称统一为“板语”。日期存档中的原称保留，用于还原真实开发过程。

## 设计流程与项目规划

[研发支线 RQ01 · 全局布线质量评估与改版回归检查](experiments/banyu-bench/RQ01/README.md)从三版双层板对照出发，追踪重铺铜后目标线、邻线和整组信号的得失。[对照结论与复跑记录](evidence/banyu-bench/RQ01/README.md)附公开合成用例。通用审板与自动拦截尚在规划中。

**[B05 机器人多传感器数据记录仪 Rev C](practice/B05/ECO.md)** 已完成嘉立创原生工程，99 件、四层、356 个逻辑脚，重开后 ERC 和严格 DRC 均为零。[工程验收](evidence/banyu-bench/B05/revC.json) · [器件级检查](evidence/banyu-bench/B05/component-audit-C.json) · [回流图](docs/b05-c.png)。沿用 [Rev B](practice/B05/RevB.md) 的 3313 候选叠构与 USB 主段，官网反算 89.80 Ω 不代表实测。原生工程不是 [Astra 无工具首答](evidence/banyu-bench/B05/README.md)，未完成固件和台架测试。

[Rev A 电气、阻抗与回流复审](evidence/banyu-bench/B05/电气复审.md)：暂不送板。R8 标注与物料冲突，USB 及 SDIO 参考铜有缺口，待按板厂确认的四层叠层改版复核。

从[板语在线手册](https://duangx4.github.io/banyu-eda/)进入，按 13 步查看 B04 桌面温湿度仪的设计方案，每章对照 B05 的工程记录和 555 的验收数据。B04 仍是待测题。离线对照页在 [docs/b05.html](docs/b05.html)。

[工作流程图](https://duangx4.github.io/banyu-eda/项目工作流程.html)展示原生设计、独立验证与异常处理。[项目规划图](https://duangx4.github.io/banyu-eda/项目规划.html)区分已有实证、后续开发和参赛交付。[板语工具箱](https://duangx4.github.io/banyu-eda/banyu-tools.html)列出 4 个单项入口与 3 种组合检查。[OMP 架构图](https://duangx4.github.io/banyu-eda/omp-base.html)展示模型权限、本机确认与工程复验。同名 `.workflow.json` 和 `.architecture.json` 是可编辑来源。

GitHub Pages 从 `main` 分支的 `docs/` 发布。只在该目录放置可公开的静态文件。离线可直接打开 `docs/index.html`。四张交互图使用 Archify 生成，查看器的 [MIT 许可与版权声明](docs/Archify-LICENSE.txt)随附。

## 仓库内容

| 路径 | 内容 |
| --- | --- |
| `开发规划框架.md` | 产品目标、分阶段架构、执行顺序和验收门槛 |
| `立项文案与目标验收表.md` | 立项口径与 A01–A14 验收表 |
| `立项提交前核对单.md` | 参赛资料核对项 |
| `practice/555-breathing/` | 555 呼吸灯板的 KiCad 源设计、嘉立创EDA原生工程、验证、制版包和仿真 |
| `practice/555-native/` | 不依赖 KiCad 或外部布线器的嘉立创原生重建脚本与回归测试 |
| `practice/B05/` | 记录仪原生脚本、冻结走线、阻抗估算、模型投影和器件级检查 |
| `evidence/banyu-bench/B05/` | 首测、分版工程验收、回流定位图与改版记录 |
| `experiments/astra-pcb/` | 独立的布局对照实验，使用外部布线器；不属于原生重建流程 |
| `evidence/` | CLI、课程资料和开源资料的运行证据，包括[硬件设计 15 集审板索引与 X1 反例](evidence/2026-12-16-硬件设计干货/README.md) |
| `tools/` | 官方 CLI 复跑脚本 |
| `.agents/skills/easyeda-pcb-layout/` | 本项目使用的嘉立创EDA布局布线 Skill |
| `cases/README.md` | 面向赛事提交的三案例规划与状态 |

## 首个已验证样例

555 呼吸灯板以 USB-C 接受 5 V 输入，J2 接带保护的单节锂离子电池。V1 与 V2 通过 R4 阻值改版验证了原生工程副本、原理图与 PCB 同步、保存重开、BOM 对照、ERC/DRC 和 Gerber 导出。3.7 V 仿真周期分别为 2.080 s 与 4.160 s。

入口见 [555 呼吸灯板说明](practice/555-breathing/README.md)。当前实物装配和电池充电台架测量仍待完成，文档中的仿真与编辑器结果不代替实物验证。

## 快速复跑

复跑官方 CLI 需要 Windows、嘉立创EDA专业版桌面客户端、匹配版本的 CLI 和 Python。桌面客户端保持运行后，在仓库根目录执行：

```powershell
& "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe" -X utf8 tools/verify-cli.py
```

555 工程的离线检查和仿真命令见 [练习说明](practice/555-breathing/README.md)。命令会根据本机安装位置和工具版本执行，结果写入新的本地证据目录。

## OMP 基座实验

[板语工具箱与原生 Codex 对照图](docs/banyu-tools.html) · [OMP 交互架构图](https://duangx4.github.io/banyu-eda/omp-base.html) · [源码研究与接入方案](experiments/omp-base/architecture.md) · [安装与复跑](experiments/omp-base/README.md) · [实验记录](evidence/omp/README.md)

Oh My Pi 19.6.0 支持[组合审板与统一确认](experiments/omp-base/banyu.py)。原有 `live.py` 单项入口默认预览 555 周期，`--task j2` 预检侧插接口，`--task x1` 只读审板，`--task pcb` 从[六项 PCB 局部改版](experiments/omp-base/PCB.md)中选一项。Astra 和 Sol 交替选择四项改版，本机逐次给出测试确认，实际编辑器在上一份验收通过的副本上继续生成新版本。两款模型各通过一次最终候选选版，板语在本机复测。[连续改版与交付包复验](evidence/omp/chain.json) · [早期分段测试](evidence/omp/pcb.json)

2026-12-13，网关返回的 `gpt-6.3-astra` 和 `gpt-6.2-sol` 各通过三条 555 需求。两者都能在目标明确时调用工具，在缺少周期时追问。板语从嘉立创副本导出 BOM，核算候选并检查误差。4 秒方案停在待确认，10 秒方案因候选不足停止。[两组实测对照](evidence/omp/live.json)

本机确认后，板语才会另建副本修改 R4，重开后独立验收。写入环节另用模拟调用和测试确认跑通真实编辑器，ERC 和严格 DRC 均为零。

## 赛事案例

[三案复跑与实测](evidence/omp/toolchain/case-replay.md) · 准备好依赖和嘉立创 EDA 后，运行 `python -I -B -X utf8 tools/replay_cases.py --build`。程序只改独立副本，分别验证正例和拒绝条件。

1. [555 R4 改版](cases/555-r4/README.md)，验证结构化变更、电气计算、工程读回和同版 BOM。
2. [J2 接口改版](cases/j2-connector/README.md)，验证逐针极性、封装、线束、安装和外壳包络。
3. [双路指示板供电改版](cases/boardkit/README.md)，验证指定网络加宽、错误范围拦截和独立重开复验。

每个正式案例都需要保存真实输入、结构化规格、模型版本、运行命令、日志、工程、导出物和验证报告。J2 正常替换、反极性和外壳干涉三项已用构造工况验证，实物线束与外壳适配仍需确认。

## 参赛约束

项目按当届规则保留中文 README、目标验收表、可运行案例、模型验证记录和演示材料。提交前以 [赛事规则摘要](rules/赛事规则.md) 和 [提交前核对单](立项提交前核对单.md) 为准。

模型验证的运行命令、预期结果和当前认证状态见[模型验证工作单](evidence/model/README.md)。

## 许可与第三方资料

本仓库当前以项目源码、工程文件和验证资料为主，暂不为未核清授权边界的全部设计资料声明统一开源许可证。复用第三方项目时，按 [EasyBoard 竞品吸收记录](竞品吸收记录-easyboard.md)、[PCB 开源资料复现笔记](references/pcb/README.md) 和引用资料中的许可信息逐项记录。
