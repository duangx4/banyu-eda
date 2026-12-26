# M11.5 原生副本复验

2026-12-26，Windows x64、Python 3.12.7、嘉立创专业版 4.1.128.eafc08c8，doctor 版本匹配，HALF_OFFLINE。使用自制 RailCheck 开发板。因库件再分发权未核实，原始工程、运行日志及交付 ZIP 仅留本机。MCP 保持只读。由 Agent 直接调用 CLI，未触碰用户工程或更改全局模板。

在 M11 源码根执行 `python -B -X utf8 experiments/omp-base/m11_native.py <本机自制RailCheck目录>`。仅接受 [M10 固定四文件摘要](../../../experiments/omp-base/m10_native.py)一致的目录，另需官方客户端及已安装声明依赖的 Python。此开发检查会在新副本改板。试用包用户使用[自己的工程](../../../docs/native-trial.md)。

- 原版指纹为 0872f069b8d49372de1f895ea5f9716f2a7ff7af78f41f6386c32041cd926e3d。单板单页，原生 mil、Y 向上、角度为度。目标为顶层 HIGH 从 R11.2 到 LED1.1 的未锁定线 ab0d2e33aa677649，7.0866 改至 10 mil。LOW、其余走线、原理图、器件、规则及两层 RETURN 铺铜定义受保护。
- 运行目录前缀为 native-replay/m11/20261226T。110210Z-rail 为预演。原比较器将保存元数据及填充都列为未解释，暂停交付。核对轮廓后，顶层走线两侧退让各约 1.46 mil，另有轮廓坐标精度变化。底层为小数精度变化。仅剔除填充的随机 ID，固定两层完整几何摘要。在 110753Z-rail 的全新副本写前记录三项许可，保存后重算范围与之相符，未解释文件为零。详见 plan.json、delivery/changes.json 和 [保存差异格式](../../../docs/verification-format.md)。
- 正式运行 preflight、first、reopen、accept 四个独立无头会话全部关闭。首轮保存读回和另起会话重开都执行 ERC、严格 DRC 和详细分组，八组各零，failedItems 为零。原生详细结果未提供 skippedItems 字段，报告按八组实到情况统计漏组，无法独立证明各组内部无跳项。原始记录在各轮 native.json 与 log.json。
- 两轮各 7 个器件、15 个物理焊盘与 15 个逻辑脚，最大中心误差 0.001456 mm。两份逐脚网表及逐件 BOM 与原版相符，BOM 字节一致。交付工程指纹 8f17ec0a883ea9c45cb786bcdf5011bde11793099570be87b603091bf6d4b537，RailCheck-M11.zip 摘要 8f7562d864d0a7e3a3effc21c9f52bb8cc34266aacc3c4690ad5c7fef7e66e01。
- 临时目录解包，逐文件复核。另制验收副本打开并独立检查，网表、BOM、走线、铜区及文件摘要一致。解压候选服务通过 stdio 返回 consistent 和 matched_saved_changes。复制一份记录，仅把允许线的网络改成 LOW 并重建清单，保留真实零错误报告，得到 unverified / scope。见 delivery-sdk.json 和 wrong-spec-sdk.json。该反例只改规格，未在原生 EDA 故意错接。
- 六组单测依次为 13、1、4、5、9、22 项，合计 54 项。完整与精简服务 SDK 通过，见 sdk.log。另见[隔离安装](06-install.md)。

仅证明这块开发板的路径。尚未覆盖原生从空目录创建、留出工程、真实超时恢复、TRACK 交叉复验、桌面人工编辑、在线模型和实物。极性与生产适用性需另验。
