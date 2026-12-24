# 板语 MCP M7 · DeepSeek Harness 安装包

把 `Banyu-MCP-M7-DSH.zip` 放进你想让板语访问的工作文件夹，在原生 Harness 桌面版打开该目录，发送下面这句话。

> 读取当前目录 Banyu-MCP-M7-DSH.zip 内的 README.md，按说明用 Python 3.12 直接运行这个 ZIP 安装到 desktop，工作区用 ZIP 所在目录。保留其它配置。安装后实际调用 mcp__banyu__banyu_list_projects 并报告结果，不改工程。

## 给 Harness 的步骤

适用 Windows x64、Python 3.12 和支持 `@deepseek-ai/dsh-mcp-client` 的 DeepSeek Harness。首次安装需要联网从 Python 包索引安装依赖。仅使用用户指定的可信 ZIP。用户只要求阅读时不要执行安装。

1. 取得指定 ZIP 的绝对路径，核对目标是桌面版的 `desktop`。在 ZIP 所在目录用 PowerShell 运行下面的命令，首次安装可给命令预留 5 分钟。默认使用 ZIP 所在目录作为板语工作区。无需解压、全局 pip 或手写 JSON。

```powershell
$zip = (Resolve-Path -LiteralPath '.\Banyu-MCP-M7-DSH.zip').Path
$py = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
if (Test-Path -LiteralPath $py) {
    & $py -I -B -X utf8 $zip --install --profile desktop
} else {
    py -3.12 -I -B -X utf8 $zip --install --profile desktop
}
if ($LASTEXITCODE -ne 0) { throw '安装失败，请报告第一条错误' }
```

2. 脚本在 `$DSH_HOME/mcp/banyu-m7/<版本摘要>/` 建独立虚拟环境，安装依赖，启动真实 stdio 自检，检查 18 个工具并只读列出工程。默认 `DSH_HOME` 为当前用户的 `.dsh`。仅在自检通过后，将一个 `insert` 条目合入 `profiles/desktop/cordis.patch.yml`。已有配置改动前同目录备份，原有手工同名配置会阻止注册。不要发送配置全文或备份。可将 `desktop` 换成已启用的 `web` 或 `headless`。
3. 核对输出。在 Harness 里实际调用 `mcp__banyu__banyu_list_projects`。分开报告脚本自检和 Harness 调用结果。若工具未出现，提示用户完全退出再打开 Harness 后重新调用，不强制结束当前进程。只有 ZIP 时工程数为 0 属正常情况。原生 Harness 从启动配置发现 MCP，单独复制 ZIP 不会注册工具。
4. 安装只允许只读检查。不要新建、复验、改写工程，或将工程上传。原生工程操作另需 PATH 中的嘉立创 EDA 专业版 CLI。M7 局部改版覆盖指定线段与过孔，需先预检并取得明确确认，写入单独副本。板语本身不调用在线模型，Harness 使用工具结果时遵循其模型设置。

## 更换工程目录、检查和移除

- 可以把完整工程文件夹放到工作目录下，保留 `.eprj3` 主文件及其所有配套目录。也可以在安装命令末尾加 `--workspace "工程所在的上级目录"` 并重跑，路径必须存在。已有工作区不会随 Harness 聊天目录自动切换。
- 用 `--check` 替换 `--install` 即可检查注册与 stdio，不写配置。重复安装相同版本和路径不会重复追加配置。
- 用 `--remove` 替换 `--install` 仅移除本包管理的注册段，保留安装文件、备份和工程。若配置已由外部编辑，请先核实，避免整份覆盖或随意删除。
- 运行时入口为 `experiments/omp-base/mcp_service.py`。`requirements-dsh.txt` 引用 `tools/boardkit/requirements-mcp.txt` 与同目录 `requirements.txt`。18 个工具包含 `banyu_preview_project_change` 和 `banyu_apply_project_change`。不含用户工程、模型密钥、嘉立创程序或 Python 安装包。
