# M10 stdio 契约

基线是 `d4b21df` 的 M10 源码服务，以及 SHA-256 为 `2eabed9034f4f655e24dd3f3449d1c59680ca82ab33d0d593318ecf76a5cbde3` 的同版候选 ZIP。已用 Windows、Python 3.12.7、MCP SDK 1.27.0、Pydantic 2.13.1 和 jsonschema 实际回放两种入口。运行期间通过 SDK 启动隔离的 stdio 子进程。

从工作树根运行：

```powershell
$python = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
& $python -B -X utf8 tests/contracts/m10/check_contract.py
& $python -B -X utf8 tests/contracts/m10/check_contract.py --server <候选ZIP的解包根目录>
```

- `interface.json` 保存 SDK 返回的 12 个工具完整输入、输出 schema 和注解，以及 3 个提示词的发现信息和实际内容。
- `behavior.json` 首次从 M10 SDK 捕获。输入为仓库自带的公开 555 v1 工程及临时生成的文本资料。保存 25 个用例的参数和结构化结果或 SDK 工具错误。覆盖成功、未绑定、失败后解绑、修改后失效、非法类型和越界、普通项目缺少报告或旧票据等。脚本核对工程文件哈希，失效用例只改临时副本。
- 临时工作区路径、提示词文档中两种绝对示例路径以及 `observedAt` 已分别替换为固定占位符。业务数值、图元 ID、错误层级以及 PCB 与完整工程的摘要和关联保留原值。
- `--capture` 用于明确要求重新采集时。先核对采集来源仍是指定 M10 基线，再审阅差异。日常复跑只读取黄金数据。

若本机另有 M10 原生 TRACK 历史记录和候选 ZIP，可继续通过原有 SDK 脚本复跑真实记录匹配、过期及篡改等情况。历史目录由操作者提供：

```powershell
& $python -B -X utf8 experiments/omp-base/check_m10_stdio.py $demo --zip $archive
```

历史输入缺失时，仅有历史记录的专项回放待补。公开契约照常执行。上述结果为离线 stdio 回放，既有原生记录由本次 SDK 读取。

M11 仅为 banyu_changes 增加可选 baseline。脚本先严格断言该字段和新版描述，再按原无参接口对照 M10 快照。原两份 JSON 保持不变，禁止用 M11 服务执行捕获。新增调用由 tests/stdio/check_changes.py 独立测试。
