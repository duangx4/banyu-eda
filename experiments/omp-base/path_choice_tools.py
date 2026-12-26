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


SELECTOR = dict(type='string', minLength=1, maxLength=256)
SCRIPT = tool(JS, '独立 V8 计算。code 为 JS 函数体，可用参数 board, pairs, thresholdMil，'
              '与题中同名。用 return 返回 JSON 值。无文件或网络，限 0.5 秒、4096 字符输出。',
              schema(code=dict(type='string', minLength=1, maxLength=8000)))
QUERY = tool(PATH, '查询当前合成板指定焊盘对的保存版最短路径摘要，含走线与过孔 ID、'
             '平面长度、换层及最窄段。端点格式为位号.脚号。只读，已固定 paths_only=true。',
             schema(path_pairs=dict(type='array', minItems=1, maxItems=8,
                                    items=schema(start=SELECTOR, end=SELECTOR))))


READ = tool('read_board', '读取绑定合成板全部原始对象，返回 board，含 pads、lines、vias。单位 mil。', schema())


def available(arm, on_demand=False):
    tools = [READ, SCRIPT] if on_demand else [SCRIPT]
    if arm == 'front':
        return [QUERY] + tools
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


async def dispatch(arm, fn, task, query, on_demand=False, *, legacy=False):
    specs = available(arm, on_demand)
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
    return await query(args['path_pairs'])


@asynccontextmanager
async def service(name):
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
            spec, = [t for t in tools if t.name == PATH]

            async def query(pairs):
                args = dict(path_pairs=pairs, paths_only=True)
                Draft202012Validator(spec.inputSchema).validate(args)
                result = await client.call_tool(PATH, args)
                ctx = result.structuredContent
                if result.isError or not ctx or ctx['status'] != 'available':
                    raise ValueError('synthetic project query failed')
                Draft202012Validator(spec.outputSchema).validate(ctx)
                if (ctx['applied'] is not False or ctx['pcbSha256'] != before['pcb/Test.epcb2']
                        or ctx['savedEvidence']['freshness'] != 'unknown'
                        or ctx['pathSummary']['electricalConnectivityVerified'] is not False):
                    raise ValueError('read-only evidence contract failed')
                return ctx['pathSummary']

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
            yield query, before
        if snapshot(folder) != before:
            raise ValueError('project files changed')
