# M11.1 运行依赖基线

对照 M10 `d4b21dfa7a3b2df335e2727445b3fc18ea4cb0f4` 所附候选 ZIP 和主树 `d3f5f425d2758733fd7aa1883a40e7856e561258` 上的本机未提交实现。主树 stdio 与部分支持模块为未跟踪文件。比较时按当前文件内容读取两者。

## 首次启动与工具调用

Windows AMD64，CPython 3.12.7，无网络请求。两版各起一个服务进程，以 stdio 初始化、列出工具与提示词，绑定 M10 公开 555 练习板的隔离副本。使用现有 Python 3.12 软件包，在实际 `mcp_stdio.main` 外加模块追踪和子进程限制。仅为单次测量，包含解释器、模块探针和 RPC 开销。两个进程与工作区都在本机隔离目录。未安装 DSH、修改客户端配置或启动嘉立创 CLI。

- M10 ZIP 有 12 个只读工具、3 个提示词。导入 1,037.08 ms，新增 1,045 个模块，启动至收到 initialize 1,171.06 ms。
- 主树本机实现有 16 个工具、1 个提示词。导入 1,204.76 ms，新增 1,043 个模块，启动至收到 initialize 1,348.83 ms。
- 另用候选包配置的 Python 参数直接调用两版各自的 mcp_service.py，各启动一轮。M10 ZIP 与主树本机收到 initialize 分别用 1,110.54 ms 与 986.26 ms，均返回 Banyu / MCP 1.27.0。单次测量不用于版本性能排序。
- 核心 12/16 项工具各执行一次。主树建板预览使用空设计并返回 unavailable，创建返回 requires_preview，接续走禁写分支，复验返回 requires_confirmation，路由用越界坐标返回 unroutable。无成功写入或原生复验。两版已绑定普通副本，无旧版会话或票据，故相应调用返回 unavailable/unverified。
- 表列请求发出至收到响应的毫秒数。所列首次调用均未新增模块。清单保留服务端耗时、模块名、协议耗时、注册描述与 schema。

| 工具 | M10 ZIP | 主树本机 |
|---|---:|---:|
| banyu_list_projects | 6.30 | 4.54 |
| banyu_read_reference（TXT） | 6.66 | 5.48 |
| banyu_open_project | 47.15 | 40.00 |
| banyu_project_status | 38.58 | 35.86 |
| banyu_project_overview | 38.37 | 35.57 |
| banyu_pcb_context（U2.8 → C5.1） | 98.35 | 无入口 |
| banyu_inspect_verification（无报告参数） | 36.28 | 39.38 |
| banyu_trace（示例标识 U2.8，返回 unavailable） | 26.32 | 26.62 |
| banyu_pin | 5.12 | 5.49 |
| banyu_net | 4.10 | 4.63 |
| banyu_changes | 1.29 | 1.44 |
| banyu_ticket | 1.43 | 1.35 |
| banyu_preview_board | 无入口 | 1.96 |
| banyu_create_board | 无入口 | 1.29 |
| banyu_plan_route | 无入口 | 27.72 |
| banyu_resume_failed_board | 无入口 | 4.23 |
| banyu_verify_board | 无入口 | 34.99 |

| 资料格式探针 | M10 ZIP | 主树本机 | 观测 |
|---|---:|---:|---|
| XLSX | 149.87 ms | 161.53 ms | available，首次加载 openpyxl 等 180 个模块 |
| 空白 PDF | 94.30 ms | 79.23 ms | no_text，首次加载 pypdf 等 101 个模块 |
| 空白 PNG | 21.81 ms | 15.06 ms | unavailable，Pillow 新增 16 个子模块，OCR 正向结果待核 |
| DOCX | 未实测 | 未实测 | 代码走 zipfile、ElementTree |

## 安装与动态依赖

M10 ZIP 为 198,236 字节，包含 66 项，SHA-256 为 `2eabed9034f4f655e24dd3f3449d1c59680ca82ab33d0d593318ecf76a5cbde3`。对同路径主树内容做 CRLF/LF 归一化后，38 项相同、17 项内容不同、11 项主树无对应路径。逐项处置见 [迁移台账](01-migration.csv)。包由 `tools/mcp-dsh/build.py` 的显式白名单产生并检查 stdio AST 中 12 个工具，包含安装入口、Python 源、提示词、JS 编辑器、HTML 模板、TOML、例板工具和 OCR 脚本。未随包提供练习板工程和说明中调用的 M10 复验脚本。

| 路径 | 已核对依赖与行为 | 处置 |
|---|---|---|
| ZIP `__main__.py` → `configure.py` | Windows 64 位 Python 3.12，安装创建 venv，通过 pip 装 wheel 并运行 pip check。按 ZIP 摘要建安装路径。PyYAML 处理 Cordis 配置，保留注册 ID 与维护段。安装探针以 MCP SDK 检查 12 个只读工具并实际查询工程列表。 | 保留注册、检查和移除语义。M11.6 用独立目录验证升级和恢复。 |
| `banyu.ps1` / `experiments/omp-base/mcp_service.py` | 前者选择本机或 BANYU_PYTHON，并使用 `-I -B -X utf8` 调用 OMP 入口。后者把仓库根加入 `sys.path` 后导入 stdio。 | 迁移公开调用方式，实验入口单独留兼容映射。 |
| `mcp_stdio.py` → `native.py` → `practice/555-native/cli.py` → `tools/verify-cli.py` | 启动经两层 `runpy.run_path` 装入练习板和 CLI 验证模块。后者有官方 EDA 子进程入口。只读 RPC 也会装入这些模块。 | M11.2 将工作区路径、稳定读取、指纹、解析与编辑/练习板层分开。 |
| `desk_workspace.py` → `delivery.py` → OMP 布局支持 | `delivery.py` 把 `experiments/omp-base` 加入 `sys.path`。两版启动均实测导入布局、PIL、NumPy、Numba、Shapely、llvmlite 等。 | 将旧会话、制造和布线依赖按调用路径延迟或隔离，按实测判定最小包。 |
| `mcp_reference.py` → `chat_ocr.ps1` | TXT 用标准库；XLSX 用 openpyxl；PDF 用 pypdf；图片用 Pillow 转 PNG，再用 SystemRoot 下的 Windows PowerShell 和 WinRT OCR。 | 保留按格式可用性；在干净客户端补 PDF 正向和 OCR 成功工况。 |
| 路由、编辑、报告 | M10 包仍含 `mcp_route.py`、worker、`mcp_editor.js`、`editor.js`、`layout_editor.js`、CLI roundtrip、`review.html`、`icons.svg` 与 `library.toml`；主树的编辑/副本复验分支额外依赖这些执行器和嘉立创 CLI。 | 逐项追踪是否只读服务需要，隔离 CLI 编辑执行链。 |

安装清单 `requirements-dsh.txt` 继承 `requirements-mcp.txt`，后者继承 `requirements.txt`。本次使用 mcp 1.27.0、pydantic 2.13.1、pydantic-settings 2.13.1、PyYAML 6.0.3、openpyxl 3.1.5、pypdf 6.11.0、Pillow 12.1.1、numpy 2.4.2、numba 0.65.1、shapely 2.1.2、pdfplumber 0.11.9。现场另有 llvmlite 0.47.0、scipy 1.17.1、pywin32 311。已安装版本及启动导入清单仅供复查；新装环境的传递依赖闭包留待安装用例验证。

回归入口包括 `experiments/omp-base/check_m10_stdio.py`、`check_m10_drc.py`、`check_m9_paths.py`、`tools/mcp-dsh/test_configure.py` 以及主树聊天、桌面和布局测试，具体行列于台账。本轮依赖探针观察到的 unavailable 或 no_text 只作为分支覆盖。

## 本机复查材料

`native-replay/m11/20261226T082325Z-deps/` 包含 `probe.py`、`server.py`、两个版本的工具目录与逐请求结果 JSON、模块事件、`zip.json` 中逐文件摘要、`versions.json`、`native-entry.json` 原入口启动结果和 `dynamic.txt` 检索输出。该目录经 git ignore，保留本机路径和基线副本。主树独有未提交能力的来源著录为当前本机实现，公开复用须核对权利与出处。已提交 M10 文件可回到上述基线，主树未跟踪文件须按本机快照恢复。
