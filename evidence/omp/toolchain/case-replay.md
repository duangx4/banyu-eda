# 三项参赛案例复跑

2026-12-16。在本机 Windows x64 的独立 Git 导出目录运行，Python 3.12.7、嘉立创 EDA 专业版和 CLI `4.1.128.eafc08c8`。三项分别覆盖已有工程改参数、换连接器和限定网络加宽。复跑脚本使用固定结构化输入，不调用模型。模型决策另见 [STM32 合成试题](terminal-pilot.md)。

## 运行

先打开嘉立创 EDA 专业版，确认匹配版本的 `lceda-pro` 或 `easyeda-pro` 在 PATH 里，并能通过编辑器取得指示板的器件与模型。在仓库根目录使用 PowerShell。以下命令把独立 Python 环境和运行记录放在本机忽略目录内。

```powershell
python -m venv native-replay/cases-env
$py = './native-replay/cases-env/Scripts/python.exe'
& $py -m pip install --only-binary=:all: -r tools/boardkit/requirements.txt
& $py -m pip check
& $py -I -B -X utf8 tools/replay_cases.py --build
```

`--build` 允许创建独立的本机工程和测试副本。复跑过程中请保留编辑器自动会话。脚本首先打印本次 `index.json` 的完整路径。只有进程返回 0、`passed=true`、`current=complete` 且 `cases` 包含 R4、J2、AUX，才表示本轮三案通过。遇到失败，以索引中的 `current`、`error` 和子目录内的原生结果定位。再次运行会创建新目录。

## 工况与结果

| 案例 | 通过标准与实际结果 | 反例 | 本机耗时 |
| --- | --- | --- | --- |
| [555 定时电阻 R4](../../../cases/555-r4/README.md) | 4 秒目标允许误差 10%。R4 改为 3 MΩ，标称周期 4.158883 秒，误差 3.97%。两版原理图和 PCB 各核对 60 脚，21 个器件、板框、134 段线和 15 个过孔的几何一致 | 缺少周期时在校验阶段停止，编辑会话为 0 | 44.97 秒 |
| [J2 侧插接口](../../../cases/j2-connector/README.md) | 改为 `S2B-PH-K-S(LF)(SN)`。BOM 与原生封装读回一致，板端 1 为 BAT、2 为 GND。构造内壁净距 1.00 mm，高于题设 0.50 mm | 反接时原理图与 PCB 均检出两针相反。内壁侵入插拔包络 1.00 mm 时拒绝 | 66.06 秒 |
| [双路指示板 AUX](../../../cases/boardkit/README.md#案例-03--加宽供电走线) | 从 TOML 和编辑器器件库新建基准。仅把 AUX 的 4 段线从 0.30 mm 加宽到 0.45 mm，其余 10 段线和 4 个过孔逐项比对相同，BOM 一致 | 变更要求加宽 AUX，指定重布 LOGIC 时在创建改版工程前拒绝 | 200.36 秒 |

计时含对应案例的测试准备、正反例和复验，不包含依赖安装、启动编辑器和人工操作。R4 和 J2 的基准工程哈希保持一致。正例均在编辑器重开后复查，ERC 和严格 DRC 均为零。周期为标称 RC 计算值，J2 使用合成线序和外壳尺寸。线束、外壳、温升、载流能力及实物功能待验证。

## 证据目录

本次索引所在的目录内，`missing/result.json` 是 R4 缺参记录，`r4/plan.json` 和 `r4/verification.json` 是电气计算和几何对照。`j2/result.json`、`j2/Schematic.png` 与 `fit/result.json` 对应接口改版、原理图预览和三个装配工况。`fit` 下每个工况都保留工程、逐针表和判定。

指示板的 `original`、`modified` 和 `review` 相对仓库的 `native-replay/` 解析。两次构建分别保留 `run.json`、归档、解压重开的副本、BOM 和制造文件。改版包 SHA-256 为 `bc7bbd9fc0223f072c67416c04dddc5aa822cd899a6f46698e8eb01301696a96`。新建工程标识、时间及包摘要可能变化。复跑以本轮生成的原生文件和检查结果为准。

## Windows 换行复现

首次从 Git 导出时，`core.autocrlf=true` 将 `Breathe.eprj3` 的 71 个行尾转成 CRLF。编辑器首次打开副本又将它们写为 LF。原件未改，R4 在写入前因副本哈希不符停止。忽略行尾差异后，两份文件内容相同。现由仓库的 `.gitattributes` 对该基准工程的文本保持 LF。新导出的工程和首次打开后的副本摘要一致，原有逐字节检查保持启用。已有目录仍为 CRLF 时，可在新目录检出已修正的版本复跑。
