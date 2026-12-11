# PCB 开源开发经验与复现笔记

本项目于 2026-12-08 审阅四份开源 PCB 资料，并在工作区对应固定版本上执行了部分测试。原始仓库、提交、许可范围、命令、输入哈希和测试结果记录于工作区的 `references/pcb/README.md` 与本项目的 [验证记录](../../evidence/2026-12-08-开源资料/验证记录.json)。以下内容是面向本赛项的适配摘要，不包含上游代码或样本数据。

| 上游项目 | 审阅版本 | 许可与本赛项用途 |
| --- | --- | --- |
| [studio-edul/pcb-layout-skill](https://github.com/studio-edul/pcb-layout-skill/tree/62921624db3dffdb0afa097f6b270f68acde3c4d) | `62921624d` | MIT。借鉴嘉立创EDA原生只读布局导出与几何检查，导出器需在本机联调。 |
| [Keitark/pcba-design-skills](https://github.com/Keitark/pcba-design-skills/tree/d41e9996f052016727403236cf0f7476f8f23a1b) | `d41e9996f` | 代码和原创文档为 MIT，卡带衍生图像等按其素材清单采用 CC BY-SA 4.0。借鉴连接器移植和同版验收。 |
| [aklofas/kicad-happy](https://github.com/aklofas/kicad-happy/tree/6b9767e19979cdef91631573753b1547efdbeab9) | `6b9767e19` | MIT。借鉴 EMC、参考平面与去耦审查规则。 |
| [PCBench/PCBench](https://github.com/PCBench/PCBench/tree/dec3be75cbdef74787625f9043c7391cd473bb64) | `dec3be75c` | 仓库为 MIT，数据集中每块板仍需核对原设计授权。用于陌生板测试题源研究。 |

## 对嘉立创EDA的适配

`pcb-layout-skill` 有运行在嘉立创EDA客户端内的只读 JavaScript 导出器和消费布局 JSON 的 Python 检查器。工作区已测试检查器，原生导出器仍待联调。导出的板界包围框和焊盘占位不能代表完整连接器外壳、插拔空间、安装孔禁布或项目自定义间距。使用时应补充真实机械尺寸，异形板还需按实际板框复核。

`pcba-design-skills` 的连接器和卡带案例能帮助定义针序、安装基准及同版验收。已审阅内容未提供可直接读写嘉立创EDA原生工程的实现。`kicad-happy` 的解析和规则面向 KiCad。移植到嘉立创EDA前，须从原生工程获得规则需要的网络、走线、铜区和层信息。PCBench 的板样本和评测代码以 KiCad 为主，转换后要重新核验板框、层、针脚网络及走线约束。

## 本赛项可复用的检查点

- 同一保存版本上复查未连接、严格 DRC、电源连通和冻结网络。开路减少并不代表间距错误也减少。
- EMC 与去耦检查应结合器件电源焊盘、回流路径、过孔、参考平面和层叠。距离阈值由器件与板层决定。
- 自动出题时隔离原始走线答案，并保留禁布区和设计约束。PCBench 的样本数、字段和线路数据只适用于记录中的固定版本。
- 交付时核对原理图与 PCB 的器件集合、封装、每个器件的焊盘号到网络映射及同版 BOM。网络总数一致无法证明接口针脚正确。
- 对连接器改版，先锁定针序、安装基准和外壳包络，再检查局部布线变化及保存后的工程读回。

## 本机验证范围

本机曾运行布局检查器正反样例、`pcba-design-skills` 测试、`kicad-happy` 的参考平面测试及 PCBench 抽样脚本。具体运行环境、结果和失败情况见 [验证记录](../../evidence/2026-12-08-开源资料/验证记录.json)。这些结果只说明对应固定版本与输入的工具测试情况，不代表嘉立创EDA原生适配或实板 EMC 性能已经通过。

比赛练习中的原生增量改版另见 [555 工程验收记录](../../practice/555-breathing/README.md) 与 [CLI 运行记录](../../practice/555-breathing/native-checked/cli-run.json)。这项证据验证了 R4 改版流程，不能替代 J2 连接器替代、线束复用或机械包络用例的实测。
