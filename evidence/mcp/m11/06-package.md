# M11.6 独立试用包构建

构建入口为 `tools/mcp-dsh/build.py --candidate`，产物为 `native-replay/Banyu-MCP-M11-candidate.zip`。默认构建仍生成开发包。构建输入以 `3d3fdba` 为基线，加上原生保存比较、复验文档及本阶段包装改动。

| 类别 | 包内入口 |
| --- | --- |
| 安装器与运行依赖 | `__main__.py`、`configure.py`、`requirements-dsh.txt` |
| 服务及兼容层 | `src/banyu/stdio.py`、`src/banyu/`、`experiments/omp-base/mcp_service.py` |
| 快速开始和工作流 | `README.md`、`docs/verification-format.md`、`tools/M8-CLI直接操作流程.md`、`tools/m9-review.md` |
| 示例与复核数据 | `examples/synthetic/copies/`、`examples/synthetic/delivery/` |
| 版本、清单和声明 | `VERSION.txt`、`SHA256SUMS.txt`、`THIRD-PARTY.md` |

从 Git 导出独立构建，输出与工作树构建逐字节一致。此次候选 89 项，134,403 字节，SHA-256 为 `bf2792bdce201dc5c1fc38b0c7786c4f4e06d68c4ff31dd858baf82e3058d5cd`。开发包回归仍为 32 项，SHA-256 为 `0638781595eae0af1ea4e21fad3f0d7005612b4f061911995ffa3b946942645f`。本机原始输出 `native-replay/m11/06-final-rebuild.log`。

安装器、服务与文档采用显式文件清单。合成工程由已有自制夹具在临时目录逐次生成，夹具源、开发测试及预期答案文件不进包。候选不含用户项目、现场日志、模型响应、配置、缓存、器件库、专有 EDA 程序和第三方 Python 分发包。随包的模拟检查记录用于演示正例和错支路拦截。

候选构建时收录 `docs/native-trial.md`。包括库件的原生工程留在本机，依赖合法可用的 CLI 和器件库的试验另记。包内案例用于无仓库环境只读试用，原生重开、实际 Agent 操作和实物独立验收。
