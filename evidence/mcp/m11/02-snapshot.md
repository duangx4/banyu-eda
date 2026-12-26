# M11.2 普通目录工程只读内核

2026-12-26，Windows x64、CPython 3.12.7、Shapely 2.1.2。基线见 [M11.1](01-baseline.md)，测试冻结点 994af2f、8176952。保留 d4b21df 作为源码与旧包回退点。运行目录为本机 `native-replay/m11/20261226T083245Z-snapshot/`。

## 读取边界

- [工程读取](../../../src/banyu/workspace/project.py)按相对文件名收录 eprj3、epcb2、esch2、ecfg、epan2。检查文件打开前后状态、解析所用字节和第二份清单。板、PCB、原理图、页的索引及其关联必须匹配。PCB 和 SCH_PAGE 文档头核对实际 UUID。有 ecfg 时核对 SCH 头和所属板，缺失时标为 profile_only。单一目录只支持一板一页。拼板计入指纹，未解析。附件不参与 M10 指纹。
- [板与封装](../../../src/banyu/easyeda/board.py)直接读取内存中的保存日志。沿用 M10 支持范围，顶面器件和单个闭合直线板框。具体焊盘几何仍有近似，不能证明实际导通。保留 [M10 文件摘要与单位](../../../src/banyu/core/values.py)和旧 planId 算法。
- [会话](../../../src/banyu/workspace/session.py)独立绑定。切换先解绑，出现版本变化后即使文件恢复也要重绑。查线、查报告和已有交接也检查工程清单。普通工程无需旧编辑会话，只有实际选中服务范围内的旧副本时才加载兼容代码。
- MCP 仍有 12 个只读工具与 3 个提示词。M8 提取、M10 线宽、查线及校验侧切换到新内核，旧编辑路径保持分离。现有 stdio 薄启动脚本仍位于 experiments。完整开发包为旧交接继续携带历史文件，尚未完成部署目录和兼容逻辑迁移。

## 回归结果

以下命令在工作树根运行，Python 3.12 已安装项目声明依赖。

```powershell
python -B -X utf8 -m unittest discover -s tests/core -v
python -B -X utf8 -m unittest discover -s tests/fixtures -v
python -B -X utf8 tests/easyeda/test_m10_read_model.py
python -B -X utf8 tests/contracts/m10/check_contract.py
python -B -X utf8 tests/workspace/check_stdio.py
python -B -X utf8 tests/workspace/check_package.py
```

- 13 项内核测试通过，包含固定指纹、单位与负零、绑定、链接、模拟权限失败及读取中保存。仅复制 src/banyu 到临时目录，以隔离解释器读取自制五器件工程。工程清单未变，未加载 OMP、路由器、MCP 或练习脚本。
- 自制夹具 3 项通过。公开 555、自制原版、两向改版和加拼板文件共 5 例，读取结果及文件清单与 M10 一致。核对了身份、逐脚网络、封装、板框、铜层、图元、排除计数和完整提取摘要。
- Windows 首次测试在 stdio 启动后加载几何库时卡在 NumPy 原生模块初始化，保留 server-stack.log。将 Shapely 提前至启动时导入后，通过源码、完整解包和精简环境的 25 项契约与双客户端隔离回归。两客户端同名工程分别绑定，原理图单独变化触发 6 项 stale，另一个会话仍可查询。模拟旧副本可读取原差异，文件改变后查差异和票据均阻断。
- 开发 ZIP 71 项，SHA-256 为 `93cfc6e5a62a82f7424b85e0e46ce03fd20a9417849c791ed98746e3232cba5a`。解包后复跑 045137Z 历史 TRACK 记录通过。精简环境仅用于普通工程回归，保留启动脚本，无编辑器、练习工程和旧会话模块。
- 迁移过程中复跑 M11.1 各组，聚焦 62、BoardKit 60、安装器 6、B05 两组 82 和 8 通过，OMP 232 通过且相同 7 项跳过。M9 四组 SDK 通过。各组有重叠。

此阶段未运行原生 EDA、真实用户客户端、独立留出、物理测试和正式评测。接续 M11.3 分离分析模块，M11.4 再支持普通副本比较。
