# M11.4　stdio 与安装入口

2026-12-26，Windows x64，Python 3.12.7。基于 9a47af3，回退可使用该提交的 M11.3 服务及配套安装器。原始记录保存在本机 `native-replay/m11/20261226T085820Z-copies/`。本阶段仅验证开发包的只读查询和兼容性。

## 接口与调用方

- [stdio](../../../src/banyu/stdio.py) 保留参数、提示、类型及协议处理。[Reader](../../../src/banyu/reader.py) 负责每实例的工程操作。[旧副本读取](../../../src/banyu/legacy.py) 延迟加载，使用当前内核读取字节，保留双层几何、锁定和交接冲突逻辑，无需加载 OMP、路由器、练习或编辑代码。
- 旧源码导入路径与 experiments/omp-base/mcp_service.py 保留转发，历史 SDK 继续使用。DSH 注册配置和在线实验适配器改用 src/banyu/stdio.py。仅修改适配器入口，未发起在线实验。保持 --workspace 和 --project 互斥。
- 12 个工具仍全部只读，3 个提示词与 25 个行为用例保持 M10 对照。唯一工具变更为 banyu_changes 的可选 baseline 和说明，另在初始化说明加入普通副本指引。[契约脚本](../../../tests/contracts/m10/check_contract.py) 先校验扩展，再按原无参接口核对原始 schema。两份冻结 JSON 未改。新增调用见[普通副本检查](04-ordinary-copy.md)。
- 开发 ZIP 共 29 项、76,499 字节，SHA-256 为 `b72dacb28956e14a5c049ced552be5094e7586badf9b27d6f84e80eeae38c713`。保留一个旧启动脚本。包内仅列服务与安装器实际依赖，旧开发依赖清单不变。M11.3 开发包有 83 项。

## 复跑与判定

在源码根用单独 Python 3.12 虚拟环境运行。构建及测试用临时目录，不在用户工程下构造旧票据。

```powershell
python -m pip install --only-binary=:all: -r tools/mcp-dsh/requirements-dsh.txt
python -m pip check
python -I -B -X utf8 tests/workspace/check_package.py
python -B -X utf8 tools/mcp-dsh/build.py
```

- 新环境 pip check 通过，未安装 numba、pdfplumber。首次 fixtures 测试因仍引用旧 desk_workspace 导入 numba 失败，已切换为新内核，独立期望不变。core、fixtures、pcb、review、references、verification 六组 13、3、4、5、5、8 项通过。
- 完整解包和仅保留 src/banyu 与两份提示文档的精简环境均通过 SDK 契约、同名工程双会话、重绑、普通副本检查。完整包单独模拟旧会话，检测 5V_IN 改动、三版冲突与回退，篡改快照后拒绝票据，原理图变化后旧票据与差异均过期。配置生成器在空工作区真实启动 stdio 并发现 12 个只读工具。
- 另在本机运行目录下创建专用 DSH_HOME 和空 profiles/desktop，生成 5 个测试工程。开发 ZIP 的 --install、--check、--remove 均退出 0，自检发现 5 个工程。移除后用保留的独立环境和解包入口再次通过契约和普通副本测试。未更改用户配置，未启动用户 Harness 或在线模型。升级、故障恢复、无仓库机器及完整候选包仍待 M11.6。
- 开发环境复跑 62 项聚焦、60 项 BoardKit、6 项安装器、两组 B05 82 和 8 均通过。OMP 232 通过、7 项缺本机输入跳过。5 例 M10 读模型对照、M9 四组 SDK、历史 M10 线宽记录解包回归通过。测试有重叠。
