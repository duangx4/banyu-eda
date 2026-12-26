# M11.6 隔离安装与复跑

Windows 11 x64 10.0.26300、Python 3.12.7。测试进程把 ZIP 放入新建的临时目录，以该目录为运行位置，在含中文和空格的目录解包和安装。服务使用安装所得的虚拟环境和包内文件，临时 `DSH_HOME` 含一段独立的 CRLF 插件配置。未修改真实 Harness 配置或实际工程。

| 工况 | 已观察结果 |
| --- | --- |
| 文件检查 | ZIP 校验通过，清单及对应文件全部匹配。总计 12 个只读工具和 3 个提示词。 |
| 依赖缺失与恢复 | 禁用索引和 pip 缓存后，首次安装在缺 MCP SDK 时退出，测试补丁原字节保留。恢复索引后安装成功，`pip check` 无错误。 |
| 注册及回退 | 同阶段开发 ZIP 首装，候选升级后仅有一个受管段。旧 ZIP 无法移除新版本，重新运行旧 ZIP 可恢复原注册。其他配置保持原字节，备份保留上一版本内容。 |
| 重复、检查与切换 | 同版本同目录重复运行不产生额外备份或配置变化。迁移项目后旧工作区检查失败，指定新位置可恢复。 |
| 冲突和移除 | 手写同名条目、编辑过的受管段均保留原文和既有备份。正常移除后其它插件配置完全相同，安装目录和工程保留，`--check` 报告没有注册。 |
| 从 ZIP 独立读样例 | 安装后的服务识别 7 个工程。正确及错误候选各修改一处走线。保存版规则均无违规，正确与错误支路的标识不同。交付清单分别返回 `consistent` 和 `unverified`。两例均未批准制造，且样例文件摘要不变。 |
| 客户端桥 | 通过 Node.js 24.15.0 加载本机 DSH 的 Cordis 和 MCP 工具注册组件，调用已安装服务。发现 12 工具和 7 工程，绑定合成原版后读到 5 件、11 个焊盘，状态 `available`。 |

```powershell
python -I -B -X utf8 tools/mcp-dsh/build.py
python -I -B -X utf8 tools/mcp-dsh/build.py --candidate
python -I -B -X utf8 tests/packaging/check_candidate.py native-replay/Banyu-MCP-M11-candidate.zip native-replay/Banyu-MCP-M11-dev.zip
```

隔离复跑需安装器要求的联网 Python 环境。可选附 `--runtime` 指向外部 Harness 的 `apps/cli` 或等价运行目录，通过 Cordis 桥调用实际 DSH MCP 工具。原始输出在本机 `native-replay/m11/06-final.log`。桌面 Harness 的交互会话和在线模型选工具需要独立验收。
