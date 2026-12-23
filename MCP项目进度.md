# 板语 MCP 项目进度

更新时间为 2026-12-23。发布候选分支为 `feature/mcp-release-2026-12-23`，验证以干净检出为准。

## 当前结论

MCP 首个闭环已在公开合成练习板完成。DeepSeek V4.1 Flash 可读取原生报告、提出路由、处理非法层号被拒、改正并重试，随后通过独立保存重开复验。ERC、严格 DRC、BOM 和逐脚网表两轮一致，源输入未变化。

这项结果证明了当前受限练习题的接口闭环，尚不代表任意 EPRO 的自动修复都可靠。旧 GND 失败板仍有未解决的连接和间距问题，用户工程、真人使用和实物验收也未完成。服务没有获准制造标志，`fabricationApproved` 一律为 `false`。

## 模块状态

| 模块 | 状态 | 当前证据 |
|---|---|---|
| stdio MCP 服务 | 已在独立发布树经官方 SDK 往返 | 独立入口 `experiments/omp-base/mcp_service.py`，协议版本 `2025-11-25` |
| 工作区发现、显式绑定和快照 | 已实现 | `banyu_list_projects`、`banyu_open_project`、`banyu_project_status`；固定工作区边界回归通过 |
| 引脚、网络和线段只读读取 | 已实现 | `banyu_pin`、`banyu_net`、`banyu_trace`，公开 555 练习板 `U2.5 → CTRL → C4.1` |
| 旧验证报告读取 | 已实现 | 指纹缺失标为 `unverified`；过期指纹标为 `stale`；CLI 异常不报告通过 |
| 保守局部路由建议 | 已实现，范围有限 | 双层、已有网络端点、已有规则；只返回 `planned` 或 `unroutable`，必须走原生复验 |
| 失败工程隔离修复 | 已实现并有正反例 | 固定 `native-replay/boardkit-*` 范围；源工程摘要不变；修复副本需再次独立复验 |
| BOM/逐脚网表与保存重开核对 | 已实测 | 两轮原生 ERC/严格 DRC、21 个 BOM 位号、60 个逻辑脚的合成板检查 |
| 参数边界和报告夹具 | 已覆盖首轮 | 当前 MCP 单测 18 项；非法层、网名、坐标、规模、指纹、新旧状态及替线分支拒绝 |
| DeepSeek 真实模型联测 | 合成题通过 | [M5 记录](evidence/mcp/M5DeepSeekFlash联测.md)，耗时 112.6 秒，含一次真实 SDK 非法层拒绝后重试 |
| OMP 内置 MCP 入口 | 未集成 | 当前由兼容 MCP stdio 的外部客户端独立启动 |
| 用户 EPRO / 真人 / 实物 | 未验收 | 规划阶段扫描的指定目录未发现 `.eprj3`，本轮只使用公开练习板 |

## 分阶段进度

### M1 工程发现与绑定

- [x] 服务启动时固定工作目录，阻止越界绑定。
- [x] 发现 `.eprj3`，显式绑定工程，返回 PCB/工程指纹。
- [x] SDK 覆盖单工程、多工程、未绑定、越界和编辑副本查询。
- [x] Desktop/7 扫描返回 0 个 `.eprj3`，如该目录之后加入工程，再做本地绑定复测。

### M2 报告读取

- [x] 读取 ERC、严格 DRC 分组、有限违规样例与原始 mil/毫米坐标。
- [x] 报告匹配工程和 PCB 指纹时才能显示 `passed`。
- [x] 缺少指纹显示 `unverified`，文件变化显示 `stale`。
- [x] RuntimeError 与畸形报告夹具不允许冒充通过。

### M3 失败工程接续

- [x] 在新副本运行原生 CLI 接续和复验。
- [x] 拒绝越界任务、未知网络、非法层、越界坐标和超量修复。
- [x] 验证重复操作产出独立副本，源工程文件摘要不变。
- [x] 成功样板验证只有指定网络铜线改变，器件和其他铜不变。
- [ ] 旧 GND 板剩余连接尚未找到安全路径；已尝试候选仍未整体 DRC 通过，不属于服务正向验收样板。

### M4 统一复验

- [x] 先运行 ERC 和严格 DRC，再独立关闭重开并运行第二轮。
- [x] 对照 BOM、原理图/PCB 网表、每个焊盘网络及保存文件指纹。
- [x] 将工具成功、失败阶段、两轮摘要和有限报告样例返回调用方。
- [x] 验证复验副本报告指纹和证据哈希。

### M5 DeepSeek 联测

- [x] 使用公开合成练习板进行真实模型 MCP 工具调用。
- [x] 首次注入 layer 12，由服务拒绝，模型修正后重试。
- [x] 两轮原生复验零 ERC/DRC，BOM 和逐脚网表匹配。
- [ ] 其他硬件工程和用户 EPRO 的模型策略仍未验证。

## 本轮回归

- `test_mcp.py`：18 项通过。
- `check_mcp_stdio.py` 与公开练习板 `--workspace` 回归：在从 `origin/main` 新建的干净 worktree 内通过官方 MCP SDK 初始化、工具枚举、工程绑定、越界路径拒绝、查 U2.5/CTRL 和原文件哈希核对。测试不依赖被 `.gitignore` 排除的 `native-replay/`。
- `check_mcp_board.py`：构造两项 CTRL 断连，在本机 CLI 上修复后两轮 ERC/严格 DRC、保存重开、BOM 与逐脚网表通过。
- `check_mcp_flash.py --retry-test`：真实 DeepSeek Flash 工具联测通过，112.6 秒，源样板不变。
- `pip install --dry-run -r tools/boardkit/requirements-mcp.txt`：MCP 1.27.0 和依赖均可解析。

详细结果和复跑方式见 [MCP 接口说明](MCP接口说明.md)、[M3 原生闭环](evidence/mcp/M3原生复验闭环.md) 与 [M5 DeepSeek 联测](evidence/mcp/M5DeepSeekFlash联测.md)。

## 遗留事项

1. 本机旧 GND 失败工程仍未通过严格 DRC。其工程、坐标和修复提案仅保留在本机，没有随 MCP 发布。
2. 规划阶段扫描的指定目录当时未找到目标 EPRO。要验证用户工程，必须在实际含工程的独立范围内复测。
3. MCP 工具未集成进当前 OMP GUI 会话。安装到任意兼容客户端需要用户配置相应 stdio 启动项。
4. 单测和原生 CLI 不等于真人实际使用、制造数据审查或实物验收。
5. 发布分支仅含 MCP 所需代码、规划和验收文档及证据，不包含主工作树的 OMP/B05/GUI 改动；后续推送也仅限此 MCP 分支。
