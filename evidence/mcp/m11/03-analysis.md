# M11.3　保存版分析与资料读取

2026-12-26，Windows，Python 3.12.7。基于 e243b4a。结果来自源码、合成输入、公开 555 v1、临时解包的 MCP SDK 和本机历史记录。日志位于本地 `native-replay/m11/20261226T084641Z-analysis/`。未运行 EDA、真实客户端或硬件。

## 分离范围与限制

- [PCB](../../../src/banyu/pcb) 按保存版的 mil 坐标、Y 向下查询，旋转后的焊盘按图元 ID 区分。支持顶面安装、保存的内信号层、镜像文字标记、圆形非金属化独立孔和约束区域。底面安装、独立特殊焊盘、弧线、非直线板框等拒绝解析。椭圆和长圆焊盘外包框用于定位，不能用于精确间距判断。
- [全板审查](../../../src/banyu/review/facts.py) 按网络分页，与对象筛选独立。每网最多给出 16 个焊盘 ID，保留总数。平面段长不含过孔桶壁与铺铜。
- 555 v1 从 U2.8 到 C5.1、C7.1 的原始段长合计分别为 108.152816、736.944044 mil，显示 2.75、18.72 mm，换层 0、2，最窄均为 0.27 mm。U2.1 到 C7.2 两侧端点相距约 0.002784 mil，仍为 unknown。按同网同层精确端点优先，双端符合保存取整的孤立新线仅作 rounded_line_candidate。重复脚号须指定图元。几何链不证明电气导通。
- [线宽](../../../src/banyu/verification) 分开规则、四格比较和记录匹配。W01–05 按旧线旧限、旧线新限、新线旧限、新线新限依次得到 2/2/0/0、2/0/2/0、2/0/1/0、2/2/1/1、2/2/2/2。4.999999999 mil 低于 5 mil。网络类、区域覆盖、分层覆盖和端点变化不猜测。缺记录为 saved_estimate，错记录不得回退。只读旧报告不写指纹。
- [导出核对](../../../src/banyu/schematic/exports.py) 校验 BOM、两份逐脚网表、编辑器回读和保存焊盘，拒绝重号、缺件、错封装、换网、非有限坐标和重复 JSON 键。允许缺少供应商编码并单列数量。原有建板与报告写入仍在旧目录。
- [资料](../../../src/banyu/references) 读取前后核对摘要，每次 40 行，每行最多 360 字符。实测自制两页 PDF、双工作表 XLSX、CSV、文本及处理中替换。模拟无 OCR 和重复识别。另用 Pillow 和 Arial 68 px 生成 700×180 白底图，本机 Windows OCR 识别出 VIN 5V USB，pending 为 true，未执行资料指令。

## 复跑

在工作树根按 [依赖记录](01-dependencies.md) 准备 Python 环境。保留完整依赖清单，普通只读路径不加载旧布线器。未做全新环境安装或删库试验。

```powershell
foreach ($name in 'core','fixtures','pcb','review','references','verification') {
    python -B -X utf8 -m unittest discover -s "tests/$name" -v
    if ($LASTEXITCODE) { throw $name }
}
python -B -X utf8 -m unittest tools.boardkit.test_m8_extract tools.boardkit.test_m8_query tools.boardkit.test_m9_evidence tools.boardkit.test_m9_paths tools.boardkit.test_m10_tracks experiments.omp-base.test_m10_drc
python -B -X utf8 tests/easyeda/test_m10_read_model.py
python -B -X utf8 tests/workspace/check_package.py
```

各目录分别 13、3、4、1、5、8 项通过。聚焦 62 项通过，五组读模型与 M10 对齐。另复跑 BoardKit 60、安装器 6、B05 82 和 8、OMP 232 通过，OMP 7 项缺本机输入跳过。测试组有重叠。M9 四组 SDK、M10 历史线宽记录和双会话均通过。

开发 ZIP 83 项，SHA-256 为 `9296d2d5c7615556cab3c59be22a3de766ef3cc0ae74251c67a252d0388a340e`。临时完整包与只留两个旧 BoardKit 模块、启动脚本、提示文档和新内核的精简环境均通过 12 工具、3 提示、25 行为及会话测试。完整包另测旧差异与票据失效。当前 ZIP 仍保留旧编辑依赖，不能作为最终试用包。
