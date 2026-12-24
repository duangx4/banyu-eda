"""Opt-in DeepSeek Flash test. Expose only the public two-pad CTRL fixture to the model."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
from time import monotonic
from uuid import uuid4

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_mcp_board import EXAMPLE, call, open_fault, session, snapshot

MODEL = 'deepseek-v4.1-flash'
ENDPOINT = 'https://opencode.ai/inference/go/v1/chat/completions'
SCOPE = 'boardkit-sample'
TOOLS = {'banyu_inspect_verification', 'banyu_project_status', 'banyu_resume_failed_board',
         'banyu_verify_board', 'banyu_net', 'banyu_plan_route'}
QUESTION = ('请排查当前已绑定的公开练习板。修好 CTRL 断连，使用原线宽 0.27 mm，'
            '只允许在顶层添加最多 4 条 CTRL 线段，不能改原件。试验任务号为 boardkit-sample。'
            '先查看具体报告，自行选择线段与工具。接续成功后由客户端自动绑定新副本。'
            '请在新副本独立复验，若工具拒绝或结果失败，依原因调整。只有两轮结果、网表和 BOM 都通过才回答 passed，否则回答 failed。')


def authorization():
    """Keep provider credentials in memory and out of test artifacts."""
    home = Path(os.getenv('XDG_DATA_HOME') or Path.home()/'.local/share')
    try:
        config = json.loads((home/'opencode'/'auth.json').read_bytes())['opencode-go']
        if config['type'] == 'api' and isinstance(config['key'], str) and config['key'].strip():
            return config['key']
    except (OSError, ValueError, KeyError, TypeError):
        pass
    raise RuntimeError('本机没有可用的 OpenCode Go 配置')

def secret(value):
    data = value.encode()
    encoded = ''.join(f'\\x{byte:02x}' for byte in data)
    return f"require {encoded} "


def allowed_lines(args):
    if set(args) != {'source_run', 'repairs'} or args['source_run'] != SCOPE:
        return False
    request = args['repairs']
    if not isinstance(request, dict) or set(request) != {'lines'}:
        return False
    rows = request['lines']
    return isinstance(rows, list) and 1 <= len(rows) <= 4 and all(
        isinstance(row, list) and len(row) == 7 and row[0] == 'CTRL' and type(row[1]) is int and row[1] == 1
        and all(type(x) in (float, int) for x in row[2:]) and row[-1] == .27
        and all(123 <= x <= 127 for x in row[2:6:2]) and all(91 <= y <= 93 for y in row[3:6:2])
        for row in rows)


def public_report(report):
    return dict(status=report['status'], erc=report['ercCount'], strictDrc=report['drcTotal'],
                reopened=report.get('reopened'), reopenStatus=report.get('reopenStatus'),
                exports=report.get('exports'), unit='mm',
                violations=[{k: sample[k] for k in ('type', 'net', 'x', 'y', 'layerIds')}
                            for sample in report['samples']])


async def exercise(client, send, *, retry_test=False):
    source, initial = await open_fault(client)
    assert initial['drcTotal'] == 2
    snapshot_before = snapshot(source.parent)
    candidate = None
    verified = None
    inspected = False
    attempts = 0
    trace = []
    definitions = [{'type': 'function', 'function': dict(name=tool.name, description=tool.description,
                                                          parameters=tool.inputSchema)}
                   for tool in (await client.list_tools()).tools if tool.name in TOOLS]
    for entry in definitions:
        if entry['function']['name'] == 'banyu_verify_board':
            entry['function'].update(description='对合成题的已授权候选做独立复验，客户端固定源工程。',
                                     parameters={'type': 'object', 'properties': {}, 'additionalProperties': False})
    messages = [{'role': 'system', 'content': '只使用给定工具处理合成练习板。每轮只调用一个工具。不得猜测通过。'
                 '新副本需要再调用 banyu_verify_board。最终文本必须只含一个英文单词 passed 或 failed，无标点、格式或解释。'},
                {'role': 'user', 'content': QUESTION}]
    for _ in range(10):
        message = await send(messages, definitions)
        calls = message.get('tool_calls', [])
        if not calls:
            verdict = (message.get('content') or '').strip().lower()
            if not verified or verified['status'] != 'passed':
                raise RuntimeError('模型未完成独立的通过复验')
            if verdict not in ('passed', 'failed'):
                raise RuntimeError('模型未按要求返回单词，不能核验最终判断')
            if verdict != 'passed':
                raise RuntimeError('模型最终判断与复验结果不一致')
            assert snapshot(source.parent) == snapshot_before
            return dict(model=MODEL, fault=source.parent.parent.name, repaired=candidate.parent.parent.name,
                        rechecked=Path(verified['project']).parent.parent.name, trace=trace,
                        sourceUnchanged=True, checks=verified['rounds'], verdict=verdict)
        if len(calls) != 1:
            raise RuntimeError('只接受串行调用')
        tool = calls[0]
        name = tool['function']['name']
        args = json.loads(tool['function']['arguments'])
        if name not in TOOLS or not isinstance(args, dict):
            raise RuntimeError('调用超出练习范围')
        messages.append(dict(role='assistant', content='', tool_calls=calls))
        result = dict(status='unavailable', message='超出练习范围。请用既定任务号和 CTRL 网顶层线段。')
        entry = dict(tool=name)
        if name == 'banyu_project_status' and not args:
            status = await call(client, name)
            result = {k: status[k] for k in ('status', 'filesUnchanged', 'reportStatus')}
        elif name == 'banyu_inspect_verification' and not args:
            result = public_report(await call(client, name))
            inspected = True
        elif name == 'banyu_net' and args == {'net': 'CTRL'}:
            reply = await call(client, name, **args)
            result = dict(pads=reply['pads'], matched=reply['matched'])
        elif name == 'banyu_plan_route' and args.get('net') == 'CTRL' and inspected:
            reply = await call(client, name, **args)
            result = {k: reply[k] for k in ('status', 'repairs', 'clearanceMm') if k in reply}
        elif name == 'banyu_resume_failed_board' and inspected and allowed_lines(args) and not candidate:
            attempts += 1
            if attempts > 3:
                raise RuntimeError('超出试建次数')
            # Optional negative control: use an invalid layer on the first SDK request only.
            # This tests actual server rejection, without letting the model write any other net.
            request = args['repairs']
            if retry_test and attempts == 1:
                request = json.loads(json.dumps(request))
                request['lines'][0][1] = 12
                entry['injectedInvalidLayer'] = True
            reply = await call(client, name, source_run=source.parent.parent.name, repairs=request)
            entry['lines'] = request['lines']
            assert reply.get('sourceUnchanged') is True
            if reply['status'] == 'passed':
                assert reply['geometry']['changedNets'] == ['CTRL'] and reply['verification']['reopened']
                candidate = Path(reply['project'])
                assert (await call(client, 'banyu_open_project', project=str(candidate)))['status'] == 'bound'
                result = dict(public_report(reply['verification']), boundToCopy=True)
            elif 'verification' in reply:
                result = public_report(reply['verification'])
            else:
                result = dict(status=reply['status'], message='线段未被接受，原工程不变。')
                if entry.get('injectedInvalidLayer'):
                    assert reply['status'] == 'unavailable' and '层号' in reply['message']
                    result['message'] = '测试客户端首次传入了非法层 12，服务已拒绝。可重试合法的顶层线段。'
        elif name == 'banyu_verify_board' and not args and candidate and not verified:
            current = await call(client, 'banyu_project_status')
            assert current['project'] == str(candidate) and current['filesUnchanged']
            verified = await call(client, name, source_sha256=current['projectSha256'], confirm=True)
            assert verified['sourceUnchanged'] and not verified['fabricationApproved']
            result = public_report(verified['verification'])
        trace.append(dict(entry, status=result.get('status', 'read'), strictDrc=result.get('strictDrc')))
        messages.append(dict(role='tool', tool_call_id=tool['id'], content=json.dumps(result, ensure_ascii=False)))
    raise RuntimeError('模型未在十轮内完成复验')


async def main(retry_test):
    key = authorization()
    headers = {'Authorization': 'Bearer ' + key, 'x-opencode-session': str(uuid4()),
               'User-Agent': 'Banyu-MCP/1.0'}
    before = snapshot(EXAMPLE)
    start = monotonic()
    async with httpx.AsyncClient(headers=headers, follow_redirects=False, timeout=60) as http, session() as client:
        async def send(messages, definitions):
            response = await http.post(ENDPOINT, json=dict(model=MODEL, messages=messages, tools=definitions,
                                                          stream=False, thinking=dict(type='disabled'),
                                                          temperature=0, max_tokens=900))
            if response.status_code != 200:
                raise RuntimeError(f'模型接口 HTTP {response.status_code}')
            data = response.json()
            if data.get('model') != MODEL or len(data.get('choices', [])) != 1:
                raise RuntimeError('模型标识或响应条数不符')
            return data['choices'][0]['message']

        result = await exercise(client, send, retry_test=retry_test)
    assert snapshot(EXAMPLE) == before
    print(json.dumps(dict(result, elapsedSeconds=round(monotonic()-start, 1)), ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--retry-test', action='store_true', help='首次 SDK 请求注入非法层 12，观察模型能否重试')
    args = parser.parse_args()
    try:
        asyncio.run(main(args.retry_test))
    except Exception as error:
        while isinstance(error, BaseExceptionGroup):
            error = error.exceptions[0]
        print(str(error) if type(error) is RuntimeError else type(error).__name__, file=sys.stderr)
        sys.exit(1)
