# M9 焊盘间走线实测

2026-12-26，Windows、Python 3.12.12、MCP 1.27.0。以仓库[公开 555 练习板](../../practice/555-breathing/native-checked/v1/Breathe)的保存版对象为依据，核对供电和地线。PCB SHA-256 为 `e458b4a12ee573cf4d6d6b12c17b22d5f766b7c0a463f4db908daac240d90a54`。本次只做软件回归。

## 一分钟演示

按 [M9 环境步骤](M9.md) 创建虚拟环境、安装依赖。在仓库根目录运行以下命令。

```powershell
$py = ".venv/Scripts/python.exe"
& $py -X utf8 experiments/omp-base/check_m9_paths.py --html
Invoke-Item native-replay/M9-paths.html
```

页面根据本次 SDK 返回的坐标绘制。切换 C5 和 C7 查看相同尺度下的路径和过孔。示例固定在此板，查询接口不依赖本例的位号、网名或答案。也可以在兼容 MCP 的 Agent 中绑定此工程后询问「请比较 U2.8 到 C5.1 和 C7.1 的走线，列出换层位置、最窄线宽，再检查 U2.1 到两颗电容另一脚的证据。不要修改工程。」

| 端点 | 平面走线长 | 换层 | 核对依据 |
|---|---:|---:|---|
| U2.8 → C5.1 | 108.153 mil，2.75 mm | 0 | ie281、ie273、ie270 |
| U2.8 → C7.1 | 736.944 mil，18.72 mm | 2 | ie281、ie274、过孔 ie285、ie287、ie286、过孔 ie283、ie278、ie276、ie280、ie277、ie272 |
| U2.1 → C5.2 | 535.045 mil，13.59 mm | 0 | ie235、ie228、ie248、ie259、ie217 |
| U2.1 → C7.2 | 未知 | 未知 | GND 同网，现有精确端点图没有完整链。需核对实际铜连接。 |

上述三条可追踪路径的直线宽度均为 0.27 mm。平面长度不含孔深。没有推断哪颗电容承担去耦、供电质量或真实回流路径。完整方法及限制见[接口说明](../../MCP接口说明.md)。

## 开发回归

```powershell
& $py -X utf8 -m unittest tools.boardkit.test_m8_extract tools.boardkit.test_m8_query tools.boardkit.test_m9_evidence tools.boardkit.test_m9_paths experiments.omp-base.test_mcp tools/mcp-dsh/test_configure.py
& $py -X utf8 experiments/omp-base/check_mcp_workspace.py
& $py -X utf8 experiments/omp-base/check_mcp_stdio.py
& $py -X utf8 experiments/omp-base/check_mcp_stdio.py --workspace practice/555-breathing/native-checked/v1/Breathe
& $py -X utf8 experiments/omp-base/check_m92_stdio.py
& $py -X utf8 tools/mcp-dsh/build.py
& $py -X utf8 experiments/omp-base/check_m9_paths.py --zip native-replay/Banyu-MCP-M9-DSH-candidate.zip --html
```

- 61 项单测通过，其中 9 项路径用例包含 20 次改名重排、同长路径、分支窄线、分地、内层、过孔变体、间隙、填充孤岛和长度限制。另四组既有 SDK 回归通过。
- 新 SDK 脚本在源码与解包服务分别通过。用 CTRL 网一项对象页同时查七对端点，核对路径顺序、长度、线宽、层、对象 ID 与 schema。J1.SH 返回四个候选，异网返回 different_nets。空数组、超量、缺参和多余字段被拒绝。
- 仅从临时输入副本删除 ie273。旧绑定返回 stale 且不带路径。重新绑定后到 C5.1 仍同网且路径未知，到 C7.1 的路径不变。原板五个文件摘要未变。
- 候选 ZIP 65 项，12 个只读工具，SHA-256 为 `1afb12d96fe759425b652abc4b353ffba4749d2c8dd8483c533648a2556f4830`。未安装到用户环境。未执行原生复验、同模型对照、独立留出或实物测试。
