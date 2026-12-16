# 三项参赛案例复跑

2026-12-16。在本机 Windows x64 的独立 Git 导出目录运行，Python 3.12.7、嘉立创 EDA 专业版和 CLI `4.1.128.eafc08c8`。三项分别覆盖已有工程改参数、换连接器和限定网络加宽。复跑脚本使用固定结构化输入，不调用模型。模型决策另见 [STM32 合成试题](terminal-pilot.md)。

## 运行

先打开嘉立创 EDA 专业版，确认匹配版本的 `lceda-pro` 或 `easyeda-pro` 在 PATH 里，并能通过编辑器取得指示板的器件与模型。在仓库根目录使用 PowerShell。以下命令按板语启动器的顺序查找 Python，将独立环境和运行记录放在本机忽略目录内。安装路径不同时，可先把 `BANYU_PYTHON` 设为 Python 3.12 解释器的完整路径。

```powershell
$base = $env:BANYU_PYTHON
if (-not $base) {
    $base = Join-Path $env:LOCALAPPDATA 'Programs/Python/Python312/python.exe'
    if (-not (Test-Path -LiteralPath $base)) { $base = (Get-Command python -CommandType Application -ErrorAction Stop).Source }
}
& $base -m venv native-replay/cases-env
if ($LASTEXITCODE) { throw '创建 Python 环境失败' }
$py = './native-replay/cases-env/Scripts/python.exe'
& $py -m pip install --only-binary=:all: -r tools/boardkit/requirements.txt
if ($LASTEXITCODE) { throw '安装依赖失败' }
& $py -m pip check
if ($LASTEXITCODE) { throw '依赖检查失败' }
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

## 公开源码复验

2026-12-16，从 GitHub 下载 [b16542d 的源码包](https://github.com/duangx4/banyu-eda/archive/b16542df20c41f6918e28710d6f99b89338e4a5c.zip)，解压到空目录。压缩包 CRC 通过，397 个文件的 Git 对象摘要逐一匹配该提交。三案结束后再读这 397 个文件，内容仍与提交一致。另从相同提交在本机克隆了一个启用 `core.autocrlf=true` 的工作目录，复跑结束后 `git status --short` 为空。

两次复验共用新建的 Python 3.12.7 虚拟环境，`include-system-site-packages=false`。安装 [6 项固定依赖](../../../tools/boardkit/requirements.txt)及 7 项间接依赖，`pip check` 通过。两次都使用本机已装的嘉立创 EDA、CLI 和器件库，尚未覆盖另一台电脑的全新安装。另在无 `python` 命令的 PowerShell 中按上方步骤新建环境、安装、检查依赖并执行 `--help`，能正确找到当前用户的 Python 3.12。

| 代码来源 | R4 秒 | J2 秒 | AUX 秒 | 三项合计秒 | 结果 |
| --- | ---: | ---: | ---: | ---: | --- |
| 修正行尾后导出，沿用原有依赖 | 44.97 | 66.06 | 200.36 | 311.39 | 通过 |
| 本机克隆 `b16542d`，独立依赖 | 40.33 | 65.08 | 197.51 | 302.92 | 通过 |
| GitHub 源码 ZIP `b16542d`，独立依赖 | 43.38 | 62.92 | 207.86 | 314.16 | 通过 |

下载版 R4、J2、装配工况及两次指示板构建共关闭 24 个会话。每案重开后 ERC 和 8 组严格 DRC 均为零。四个反例均按预期停止或被检出。三轮共 6 个指示板归档的 SHA-256 均匹配各自的 `run.json`。将基准板和改版板分开，按[制造文件归一化规则](../../../tools/boardkit/fabrication.py)跨轮比较，每版 12 份 Gerber 和钻孔文件的摘要均一致。核对了三份改版评审页在离线 Chrome 的 1440 与 390 像素宽度下的器件定位、网络筛选和下载。

| 本次下载与交付物 | SHA-256 |
| --- | --- |
| GitHub 源码 ZIP，5,695,458 字节 | `31809bb52db1cea7b2b1f0bd9e827ed6c325481c22a46697976f0fb065abfa82` |
| 下载版指示板基准包 | `bc5864facbdd264ebd6fcf200e00594a2b108a7358152d5464ce29d28ff92121` |
| 下载版指示板改版包 | `6a30d75a2a3e3b1848d0ee5174de792effd285087b0f33b7641354594920e0e4` |

上述时间只衡量固定输入的自动复跑。机械、电控独立试用和同题手工用时另按[空白记录表](independent-trial.md)采集。

## 证据目录

本次索引所在的目录内，`missing/result.json` 是 R4 缺参记录，`r4/plan.json` 和 `r4/verification.json` 是电气计算和几何对照。`j2/result.json`、`j2/Schematic.png` 与 `fit/result.json` 对应接口改版、原理图预览和三个装配工况。`fit` 下每个工况都保留工程、逐针表和判定。

后续加入 [A05 规则建议](rule-advice.md) 后，索引中的 `cases.AUX.ruleReports` 指向同目录的 `aux-before-rules.json` 和 `aux-after-rules.json`。分别记录基准板 4 段低于项目要求，以及加宽后的同条件复查。上述 `b16542d` 的历史运行未生成这两份报告。

指示板的 `original`、`modified` 和 `review` 相对仓库的 `native-replay/` 解析。两次构建分别保留 `run.json`、归档、解压重开的副本、BOM 和制造文件。首轮通过的改版包 SHA-256 为 `bc7bbd9fc0223f072c67416c04dddc5aa822cd899a6f46698e8eb01301696a96`。新建工程标识、时间及包摘要可能变化。复跑以本轮生成的原生文件和检查结果为准。

## Windows 换行复现

首次从 Git 导出时，`core.autocrlf=true` 将 `Breathe.eprj3` 的 71 个行尾转成 CRLF。编辑器首次打开副本又将它们写为 LF。原件未改，R4 在写入前因副本哈希不符停止。忽略行尾差异后，两份文件内容相同。现由仓库的 `.gitattributes` 对该基准工程的文本保持 LF。新导出的工程和首次打开后的副本摘要一致，原有逐字节检查保持启用。已有目录仍为 CRLF 时，可在新目录检出已修正的版本复跑。
