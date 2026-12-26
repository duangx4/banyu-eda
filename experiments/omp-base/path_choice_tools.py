"""Shared script permission and an optional projection of the production stdio tool."""
from contextlib import asynccontextmanager
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from jsonschema import Draft202012Validator
from check_mcp_stdio import ROOT, ClientSession, StdioServerParameters, stdio_client, snapshot
from check_path_ab import encode, parse
from path_choice_cases import BOARDS, exercise, materialize

PATH = 'banyu_pcb_context'
JS = 'run_js'


def schema(**fields):
    return dict(type='object', properties=fields, required=list(fields), additionalProperties=False)


def tool(name, description, parameters):
    return dict(type='function', function=dict(name=name, description=description, parameters=parameters))


# Frozen tool description from feature/mcp-m9 at 8b34208 for the SDK comparison.
OLD_DESCRIPTION = '''读取已绑定保存版。region 为 native PCB mil [xmin,ymin,xmax,ymax]，X 向右、Y 向下。
        返回的组件/焊盘/走线/过孔/文本坐标同用此坐标系；boardBounds 单独使用 mm，仍为 X 向右、Y 向下。
        按网络、对象 ID、类型交集分页。savedEvidence 为全板保存记录，填充新鲜度未知。
        netClasses 来自 NET.netType，ruleSelectors 为保存的对象选择器，不推断覆盖顺序。仅分析单板，epan2 仅计入指纹。
        include_review 按 offset 和 limit 另列全板网络的分层线长、宽度、过孔和填充标志，不受对象过滤影响。
        path_pairs 传 1 至 8 组 {"start":"U2.8","end":"C5.1"}，可用焊盘 ID 代替位号.脚号。
        pathEvidence 从全板同网直线端点追踪几何链、换层和最窄段，不受对象过滤影响。未知不等于断路，找到也不证明导通。
        只需路径请传 paths_only=true 和 path_pairs，返回 pathSummary，不可同时过滤、分页或请求 SVG、审查。重名时改用详情核对。
        missingRuleFields 仅检查 TRACK、RADIUS、SAFE 基础字段。
        kind 示例 constraint、pad、component、trace、via、outline。include_svg 请求局部示意。savedReport 仅查已有报告。'''

SELECTOR = dict(type='string', minLength=1, maxLength=256)
SCRIPT = tool(JS, '独立 V8 计算。code 为 JS 函数体，可用参数 board, pairs, thresholdMil，'
              '与题中同名。用 return 返回 JSON 值。无文件或网络，限 0.5 秒、4096 字符输出。',
              schema(code=dict(type='string', minLength=1, maxLength=8000)))
QUERY = tool(PATH, '查询当前合成板指定焊盘对的保存版最短路径摘要，含走线与过孔 ID、'
             '平面长度、换层及最窄段。端点格式为位号.脚号。只读，已固定 paths_only=true。',
             schema(path_pairs=dict(type='array', minItems=1, maxItems=8,
                                    items=schema(start=SELECTOR, end=SELECTOR))))
GUIDE = tool(PATH, '已知焊盘对时，可直接批量计算最短走线路径，无需先读板或写脚本。'
             '将 pairs 数组原样传给 path_pairs（1 至 8 对，起止点用位号.脚号）。'
             '按输入顺序返回状态、原因、走线与过孔 ID、平面长度、换层次数、最小线宽和所有最窄段。'
             '只读保存版几何，固定 paths_only=true，不判断电气导通或规则是否达标。',
             QUERY['function']['parameters'])


READ = tool('read_board', '读取绑定合成板全部原始对象，返回 board，含 pads、lines、vias。单位 mil。', schema())


def available(arm, on_demand=False):
    tools = [READ, SCRIPT] if on_demand else [SCRIPT]
    if arm == 'front':
        return [QUERY] + tools
    if arm == 'guide':
        return tools + [GUIDE]
    return tools + [QUERY] if arm == 'plus' else tools


# Fixed child program. Model text is passed only as data to a fresh embedded V8
# isolate without host bindings, never to the shell or Python interpreter.
WORKER = """
import sys
from py_mini_racer import MiniRacer
with MiniRacer() as js:
    result = js.eval(sys.stdin.buffer.read().decode(), timeout_sec=0.5, max_memory=33554432)
    if isinstance(result, str) and len(result) <= 4096:
        sys.stdout.buffer.write(result.encode())
"""


def calculate(code, task, *, legacy=False):
    values = ','.join(encode(task[k]) for k in ('board', 'pairs', 'thresholdMil'))
    # In the initial trial, local const pairs collided with the function
    # parameter. Keep the original scope only for auditing those recordings.
    if not legacy:
        code = '{\n' + code + '\n}'
    src = 'JSON.stringify((function(board,pairs,thresholdMil){"use strict";\n' + code + '\n})(' + values + '))'
    try:
        proc = subprocess.run([sys.executable, '-I', '-B', '-c', WORKER], input=src.encode(),
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5)
        result = parse(proc.stdout)
        if proc.returncode == 0 and (result is not None or proc.stdout == b'null'):
            encode(result)
            return dict(value=result)
    except (subprocess.TimeoutExpired, ValueError, RecursionError):
        pass
    return dict(error='script failed, exceeded limits or missing JSON return')


async def dispatch(arm, fn, task, query, on_demand=False, *, legacy=False, sdk_tools=None):
    specs = sdk_tools or available(arm, on_demand)
    spec = next((t['function'] for t in specs if t['function']['name'] == fn['name']), None)
    if not spec or not isinstance(fn['arguments'], str) or len(fn['arguments']) > 20000:
        return dict(error='unavailable tool or invalid arguments')
    args = parse(fn['arguments'])
    if not Draft202012Validator(spec['parameters']).is_valid(args):
        return dict(error='invalid arguments')
    if fn['name'] == JS:
        return calculate(args['code'], task, legacy=legacy)
    if fn['name'] == 'read_board':
        return dict(board=task['board'])
    if sdk_tools:
        if args.keys() - spec['parameters']['properties'].keys():
            return dict(error='unexpected parameter')
        return await query(args)
    return await query(args['path_pairs'])


def sdk_catalog(spec):
    if spec.name != PATH or not spec.description or spec.description == OLD_DESCRIPTION:
        raise ValueError('expected an updated PCB tool description')
    return {arm: [READ, SCRIPT, tool(PATH, text, spec.inputSchema)]
            for arm, text in [('plus', OLD_DESCRIPTION), ('guide', spec.description)]}


@asynccontextmanager
async def bound_service(name):
    with TemporaryDirectory() as tmp:
        folder = Path(tmp) / name
        materialize(folder, BOARDS[name])
        before = snapshot(folder)
        params = StdioServerParameters(command=sys.executable, cwd=ROOT, args=[
            '-I', '-B', '-X', 'utf8', 'experiments/omp-base/mcp_service.py', '--project', str(folder)])
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            tools = (await client.list_tools()).tools
            if len(tools) != 12 or not all(t.annotations.readOnlyHint for t in tools):
                raise ValueError('unexpected service tools')
            try:
                yield client, tools, before
            finally:
                if snapshot(folder) != before:
                    raise ValueError('project files changed')


@asynccontextmanager
async def service(name, *, sdk=False):
    async with bound_service(name) as (client, tools, before):
        spec, = [t for t in tools if t.name == PATH]

        async def full_query(args):
            Draft202012Validator(spec.inputSchema).validate(args)
            result = await client.call_tool(PATH, args)
            ctx = result.structuredContent
            if result.isError or not ctx or ctx['status'] != 'available':
                return dict(error='invalid PCB query or incompatible filters')
            Draft202012Validator(spec.outputSchema).validate(ctx)
            if (ctx['applied'] is not False or ctx['pcbSha256'] != before['pcb/Test.epcb2']
                    or ctx['savedEvidence']['freshness'] != 'unknown'
                    or (ctx.get('pathSummary') and ctx['pathSummary']['electricalConnectivityVerified'] is not False)):
                raise ValueError('read-only evidence contract failed')
            # Only synthetic geometry. No report, project metadata, local paths or diagnostics.
            keys = ('status', 'pathSummary', 'pathEvidence', 'objects', 'total', 'offset', 'next_offset')
            return {k: ctx[k] for k in keys if ctx.get(k) is not None}

        async def query(pairs):
            return (await full_query(dict(path_pairs=pairs, paths_only=True)))['pathSummary']

        task, gold = exercise(name, 10)
        fn = dict(name=PATH, arguments=encode(dict(path_pairs=task['pairs'])))
        results = await dispatch('plus', fn, task, query)
        for p, row, label in zip(task['pairs'], results['paths'], gold, strict=True):
            expected = dict(p, net=None if label['status'] == 'different_nets' else 'V',
                            status=label['status'], reason=label['reason'], orderedIds=label['ids'],
                            planarLengthMil=label['length'], layerChanges=label['changes'],
                            minTraceWidthMil=label['width'], narrowestTraceIds=label['narrow'])
            if row != expected:
                raise ValueError((name, row, expected))
        if sdk:
            catalog = sdk_catalog(spec)
            args = dict(path_pairs=task['pairs'], paths_only=True)
            for arm, specs in catalog.items():
                check = await dispatch(arm, dict(name=PATH, arguments=encode(args)),
                                       task, full_query, sdk_tools=specs)
                if check.get('pathSummary') != results:
                    raise ValueError('SDK dispatch mismatch')
            yield full_query, before, catalog
        else:
            yield query, before, None
