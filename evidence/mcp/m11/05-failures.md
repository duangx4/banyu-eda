# M11.5　普通交付证据的离线检查

2026-12-26，Windows x64、Python 3.12.7，基于 abdfa48。范围限清单格式和读取器。所有新报告均为自制合成输入，没有发起原生编辑、真实重开、在线模型或实物测试。复核人员仍需核实批准规格和证据来源。

## 复跑

从源码根使用已安装开发包声明依赖的独立 Python 3.12 环境。样例输出目录须新建。

```powershell
python -B -X utf8 tests/fixtures/verification/sample.py native-replay/sample-delivery
python -B -X utf8 -m unittest discover -s tests/verification -v
python -I -B -X utf8 tests/workspace/check_package.py
python -B -X utf8 tools/mcp-dsh/build.py
```

将服务工作区指向生成目录，分别绑定 valid、wrong-branch、missing-reopen 下面的 project，传入各自的 manifest.json 相对路径。[数据格式与写入前检查](../../../docs/verification-format.md)列出字段与边界。合成输入不进入开发 ZIP。

| 检查 | 已观察的行为 | 验收限制 |
|---|---|---|
| V01 | 移动目录后改版与新建设计记录均为 consistent，5 件、11 个物理焊盘、11 个逻辑脚。改版重新比较原版和交付版 | 新建只比对导出与结构化规格。没有原生两轮结果 |
| V02 | 缺重开报告、会话标识复用、时间重叠、分组缺失或重复、漏跑、失败均拦截 | 无法认证外部会话真实性 |
| V03 | 替换摘要、跨版本报告、换页、工作区外路径、源件变化、核对期间改写文件均未得出一致 | 仅核对固定文件集，需外部保留原始清单摘要 |
| V04 | 换网、数量、封装、料号、参数变化及规格和两轮 BOM 一起改错均检出 | 极性保持 unknown |
| V05 | 模拟超时、原版等于候选时中止。整理工具拒绝覆盖 | 未实测 CLI 超时及恢复 |
| V06 | 改错电源支路时两轮模拟 DRC 均为零，范围重算仍拦截 | 未验原生重叠及 NRST 反例 |
| V07 | 从副本读取，逐个移除 15 项必需文件均失败。专项文件仅核摘要，另交 TRACK 模式核内容 | 未验真实解包后原生可编辑性 |

本机运行目录 `native-replay/m11/20261226T091520Z-manifest/`。六组独立环境测试通过 13、3、4、5、5、22 项，共 52 项，其中 14 项为清单测试。另跑 BoardKit 60、聚焦回归 62、隔离安装器 6，存在交集。完整开发包和精简服务各通过 SDK 绑定、失效、普通副本、清单和 M10 的 12 工具、3 提示、25 个行为对照。完整包另测旧票据、整理工具和空工作区。旧 TRACK 历史记录复跑通过。首次比对发现新说明的缩进差异，随后检查表直接影响旧提示词，已修正兼容投影并将检查表单列在新文档。冻结的 JSON 和旧提示词不变。

开发 ZIP 32 项、86,547 字节，SHA-256 为 `cbd1a2ddfab1a9f5f8403bef903b8e821f649203cc7a3d4a169a38bb8f89bcc8`。本地原始输出见 clean-*.log、package.log、tracks.log 等。未达到原生改版验收，待有实际记录后再编写 05-native.md。
