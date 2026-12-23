# MCP DeepSeek Flash 联测

日期为 2026-12-23。模型为 `deepseek-v4.1-flash`，通过 OpenCode Go 兼容接口调用。测试输入为公开的呼吸灯练习板副本，仅有 CTRL 网络断连。密钥只由本机 OpenCode 配置读取，未输出或写入工程证据。

## 复跑命令

```powershell
$py = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
& $py -I -B -X utf8 experiments/omp-base/check_mcp_flash.py --retry-test
```

## 观察到的调用顺序

1. 模型查询工程状态并读取两条 CTRL 断连报告。
2. 模型读取 CTRL 网络端点并请求只读同层路由建议。
3. 测试客户端只在第一次修复请求中把第一条线的层号注入为 12。MCP 返回 `unavailable` 和非法层号说明，未创建修复副本。
4. 模型根据错误重试合法的顶层两线修复。MCP 返回 `passed`，严格 DRC 为 0。
5. 模型调用独立复验。两轮 ERC 均为 0，严格 DRC 均为 0，BOM 和逐脚网表均匹配。
6. 模型按约定返回 `passed`。

本次总耗时 112.6 秒，源练习工程哈希保持不变。失败任务为 `boardkit-fw7fycg_`，修复副本为 `boardkit-l55n8n7w`，独立复验副本为 `boardkit-j3wem1pg`。

## 验收边界

这证明模型能在该合成题范围内读取报告、尝试、处理一次参数拒绝、重试并核对复验结果。工具暴露范围由测试客户端限制为给定的网络、工程和操作。它不证明任意硬件工程的设计语义正确，也不代表制造批准。
