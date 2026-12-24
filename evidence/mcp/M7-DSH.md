# M7 的 DeepSeek Harness 安装与验证

## 交付和判定

目标是在 Windows 工作目录中放一个 ZIP，由用户授权的 Harness Agent 读取说明、直接运行、验证并注册。安装不改源工程，不能依赖用户全局的 Python 包。注册前必须成功运行 stdio 服务，并找到 18 个工具及两个局部改版入口。已安装的其他插件和用户配置须保留。

- 参考 [DSH 官方 MCP 配置指南](https://github.com/deepseek-ai/deepseek-harness/blob/main/docs/user/guide/mcp-memory.zh.md)的 Cordis 用户层和 [MCP 客户端](https://github.com/deepseek-ai/deepseek-harness/tree/main/packages/mcp/mcp-client)的 stdio 配置。用户指定 ZIP 所在目录，也可另选工作区。工具发现需要注册，未观察到目录自动安装 ZIP 的机制。
- [安装说明和可复制的提示词](../../tools/mcp-dsh/README.md)放在包根目录。脚本只解析 YAML 结构，保留现有的 `!!js` 文字，先自检，再备份变更前的文件，并以原子替换更新用户层。脚本拒绝覆盖同名手工配置。
- 源包只包含构建清单列出的运行文件、示例规格及说明。Python 依赖首次在线安装。未打包原生工程、密钥、Python、第三方 wheel 或 Harness 程序。

## 复现

使用 Windows x64 和 Python 3.12。从赛项目录运行以下 PowerShell 命令。示例将 DSH_HOME 限定在一个新临时目录，并在结束时恢复环境变量。请仅在可信源码和测试配置上运行。

```powershell
$py = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
$root = Join-Path $env:TEMP ("banyu-" + [guid]::NewGuid().ToString('N'))
$zip = Join-Path $root '工作区 (1)\Banyu-MCP-M7-DSH.zip'
$before = $env:DSH_HOME
try {
    $env:DSH_HOME = Join-Path $root 'home'
    $profileDir = Join-Path $env:DSH_HOME 'profiles\desktop'
    New-Item -ItemType Directory -Path $profileDir -Force | Out-Null
    & $py -I -B -X utf8 tools/mcp-dsh/build.py --output $zip
    & $py -I -B -X utf8 $zip --install --profile desktop
    & $py -I -B -X utf8 $zip --check --profile desktop
    $id = (Get-FileHash -LiteralPath $zip).Hash.Substring(0,16).ToLowerInvariant()
    $venv = Join-Path $env:DSH_HOME "mcp\banyu-m7\$id\.venv\Scripts\python.exe"
    & $venv -I -B -X utf8 tools/mcp-dsh/test_configure.py
    & $venv -I -B -X utf8 experiments/omp-base/test_mcp.py
    & $venv -I -B -X utf8 experiments/omp-base/check_mcp_m7.py
    & $venv -I -B -X utf8 experiments/omp-base/check_mcp_workspace.py
    # 若本机还装有可解析 DSH 包的 Node 环境，可在此处运行下文的客户端检查。
    & $py -I -B -X utf8 $zip --remove --profile desktop
} finally {
    $env:DSH_HOME = $before
}
```

客户端检查用 Node.js 加载 Harness 安装提供的 `dsh-app-boot`、Cordis、`dsh-tools`、`dsh-system-prompt` 和 `dsh-mcp-client`。将 `$runtime` 指向可解析上述依赖的 DSH 工作区 `apps/cli` 或桌面 profile 目录。该检查只加载测试补丁中板语的条目，不发起模型请求。

```powershell
node tools/mcp-dsh/check_bridge.mjs $runtime "$profileDir\cordis.patch.yml"
```

| 用例 | 预期和实测 |
|---|---|
| 仅含 ZIP 的中文空格目录 | 18 个工具，`mcp__banyu__banyu_list_projects` 返回 0 个工程，状态 `other` |
| 指定已有完整工程的父目录 | 重新执行安装并附加 `--workspace` 传入父目录，客户端检查末尾增加相对工程文件路径。列表返回 1 项，打开后概览与保存指纹相符，状态 `available`，原文件哈希不变 |
| 重复安装和移除 | 同一路径重复安装不改配置。带 BOM、CRLF、中文注释和其他设置的测试配置移除后逐字节恢复 |
| 手工同名、用户改动和异常 | 拒绝重名、注册段被改动、无效 YAML 和模拟的探测失败，原配置不变 |

## 本机记录

2026-12-24 在 Windows、Python 3.12.7、mcp 1.27.0、PyYAML 6.0.3、Node.js 24.15.0 验证。使用本机 DSH 桌面 profile 下的 MCP 客户端 0.2.2-rc.1 和 CLI 客户端 0.1.5-alpha.2，分别在临时 Cordis 上下文完成工具注册与真实 stdio 调用。首次安装测试在全新虚拟环境完成，`pip check` 通过。已固定 pydantic、pydantic-settings 为 2.13.1 以消除启动时的类型警告。安装器 6 项、MCP 单测 27 项、SDK M7 和工作区回归通过。

在该环境重复构建两次，包共 59 个条目，172440 字节，SHA256 为 `d071941b16132d59476f72fdbe1af66933a834ab01e004d7e14931f1ea56b7d6`。记录针对本次源文件，后续版本可能改变摘要。

未改动正在使用的 Harness 配置，未通过桌面聊天触发在线模型安装或调用，未在本轮执行真实 PCB 改版。用户工程与本机日志不公开。
