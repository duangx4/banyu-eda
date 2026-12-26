# 双路电源指示板保存格式夹具

本夹具的连接、尺寸、符号及焊盘几何均为本任务自制，可随项目再分发。保存日志的构造方式参考仓库自身的 `experiments/omp-base/test_layout.py`。未使用第三方工程、封装、3D 模型或厂商资料。引脚 1 为两颗 LED 的阳极，2 为阴极。连接器的引脚 1、2、3 分别引入 5 V、3.3 V 和公共地。电源范围、器件测试资料和接口表见 [indicator-reference.csv](indicator-reference.csv)。

从赛项目录执行 `python tests/fixtures/generate_indicators.py <空输出目录>`。所生成目录均含 `Indicators.eprj3`、`pcb/Indicators.epcb2` 和 `sch/Main/Indicators.esch2`。将工作区绑定到生成目录中的一份工程。用 `baseline` 执行 U01；对照原版分别检查 `widen-5v`、`widen-3v3` 与两份错路候选。独立答案与保护对象见 [expected.json](expected.json)。

两个目标位于各自电源输入到对应电阻的直线路径上。每次只允许把指定直线从 6 mil 加宽到 10 mil。原理图、器件属性、引脚连接、板框、规则、其余走线及所有坐标保持一致。错路候选只改了另一条电源线，同样符合默认最小线宽，便于验证范围判定是否独立于规则判定。两个方向的负例分别镜像另一个方向的正例，验收必须绑定到对应任务规格。

这是面向保存格式只读测试的合成数据。嘉立创 EDA 原生打开、CLI 编辑、重开、导出、ERC、DRC 和实物均未验证。合成日志中的规则和器件参数是测试输入。U03 原生两轮复验须另用可在现场原生打开的工程验证。CSV 参数仅用于复现测试，不作为器件选型或打样资料。
