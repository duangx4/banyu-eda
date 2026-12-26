"""Replay the M10 SDK contract against a source tree or an unpacked candidate."""
import argparse
import asyncio
from datetime import datetime
from difflib import unified_diff
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

from jsonschema import validate
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FIXTURE = ROOT / 'practice/555-breathing/native-checked/v1/Breathe'


def snapshot(folder):
    return {
        path.relative_to(folder).as_posix(): sha256(path.read_bytes()).hexdigest()
        for path in folder.rglob('*') if path.is_file()
    }


def normalize(value, work):
    if isinstance(value, dict):
        result = {key: normalize(item, work) for key, item in value.items()}
        if isinstance(result.get('observedAt'), str):
            assert datetime.fromisoformat(result['observedAt']).utcoffset() is not None
            result['observedAt'] = '<observedAt>'
        return result
    if isinstance(value, list):
        return [normalize(item, work) for item in value]
    if isinstance(value, str):
        # Replace only the known scope and the CLI guide's example paths.
        for prefix in {str(work), work.as_posix()}:
            value = value.replace(prefix, '<workspace>')
        if '<workspace>' in value:
            value = value.replace(chr(92), '/')
        value = value.replace('D:/workspace/boardkit-candidate', '<example-prepare-dir>')
        value = value.replace(r'C:\Program Files\lceda-pro\lceda-pro.exe', '<example-cli-exe>')
    return value


def dump(value):
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + '\n'


def verify_file(name, actual, capture):
    target = HERE / name
    rendered = dump(actual)
    if capture:
        target.write_text(rendered, encoding='utf8', newline='\n')
        return
    frozen = target.read_text(encoding='utf8')
    # Compare serialized numbers too: 0, 0.0 and -0.0 have different wire forms.
    if frozen != rendered:
        diff = ''.join(unified_diff(frozen.splitlines(True), rendered.splitlines(True),
                                    fromfile=name, tofile='current SDK response'))
        raise AssertionError(diff)


def server_parameters(server, scope, folder):
    entry = 'src/banyu/stdio.py' if (server / 'src/banyu/stdio.py').is_file() else 'experiments/omp-base/mcp_service.py'
    return StdioServerParameters(command=sys.executable, cwd=server, args=[
        '-I', '-B', '-X', 'utf8', entry, scope, str(folder)
    ])


async def collect(server, work):
    params = server_parameters(server, '--workspace', work)
    async with stdio_client(params) as streams, ClientSession(*streams) as sdk:
        await sdk.initialize()
        tools = {tool.name: tool for tool in (await sdk.list_tools()).tools}
        prompts = sorted((await sdk.list_prompts()).prompts, key=lambda item: item.name)
        assert len(tools) == 12 and len(prompts) == 3
        assert all(tool.annotations.readOnlyHint is True and tool.annotations.openWorldHint is False
                   for tool in tools.values())
        interface = {
            'tools': [tool.model_dump(mode='json', exclude_none=True)
                      for _, tool in sorted(tools.items())],
            'prompts': [
                {'discovery': prompt.model_dump(mode='json', exclude_none=True),
                 'result': (await sdk.get_prompt(prompt.name, {})).model_dump(mode='json', exclude_none=True)}
                for prompt in prompts
            ],
        }
        cases = {}

        async def call(case, tool, expected, args=None, *, error=False, status_key='status'):
            name = f'banyu_{tool}'
            reply = await sdk.call_tool(name, args or {})
            assert reply.isError is error, (case, reply)
            if error:
                row = [item.model_dump(mode='json') for item in reply.content]
                assert expected in row[0]['text'], (case, row)
            else:
                row = reply.structuredContent
                assert row[status_key] == expected, (case, row)
                validate(row, tools[name].outputSchema)
            cases[case] = dict(tool=name, arguments=args or {}, isError=error, result=row)
            return row

        before = snapshot(work)
        await call('unbound_status', 'project_status', 'unbound')
        await call('unbound_context', 'pcb_context', 'unbound')
        await call('unbound_verification', 'inspect_verification', 'unbound')
        await call('unbound_changes', 'changes', '请先用 banyu_open_project', error=True)
        await call('list_projects', 'list_projects', 'single', status_key='workspaceState')
        await call('read_reference', 'read_reference', 'available', {'path': 'requirements.txt'})
        bound = await call('bind', 'open_project', 'bound', {'project': 'Breathe'})
        available = await call('bound_status', 'project_status', 'available')
        assert bound['projectSha256'] == available['projectSha256']
        overview = await call('overview', 'project_overview', 'available', {'limit': 1})
        assert overview['pcbSha256'] == bound['pcbSha256']
        context = await call('context', 'pcb_context', 'available', {
            'kind': 'trace', 'limit': 1, 'include_review': True,
        })
        assert context['source_sha256'] == bound['projectSha256']
        trace_id = context['objects'][0]['id']
        trace = await call('trace', 'trace', 'available', {'identifier': trace_id})
        assert trace['pcbSha256'] == bound['pcbSha256']
        await call('pin', 'pin', True, {'ref': 'U2', 'pin': '5'}, status_key='matched')
        await call('net', 'net', True, {'net': 'GND'}, status_key='matched')
        await call('missing_verification', 'inspect_verification', 'unavailable')
        await call('missing_track_baseline', 'inspect_verification', 'unknown', {'approved_min_mil': 3})
        await call('ordinary_changes', 'changes', 'unavailable')
        await call('ordinary_ticket', 'ticket', 'unverified', {'ticket': 'desk-test'})
        await call('invalid_input_type', 'pcb_context', 'include_review', {'include_review': 'false'}, error=True)
        await call('invalid_page_size', 'project_overview', 'unavailable', {'limit': 61})
        await call('outside_scope', 'open_project', 'unavailable', {'project': '../outside'})
        await call('unbound_after_failed_open', 'project_status', 'unbound')
        await call('rebind', 'open_project', 'bound', {'project': 'Breathe'})
        assert snapshot(work) == before
        pcb = work / 'Breathe/pcb/Breathe.epcb2'
        with pcb.open('ab') as stream:
            stream.write(b'\n')
        stale = await call('stale_status', 'project_status', 'stale')
        assert stale['boundPcbSha256'] == bound['pcbSha256'] != stale['pcbSha256']
        await call('stale_context', 'pcb_context', 'stale')
        await call('stale_trace', 'trace', 'stale', {'identifier': trace_id})
    return normalize(interface, work), normalize(cases, work)


async def run(server, capture):
    public_before = snapshot(FIXTURE)
    assert public_before, 'Missing tracked public contract board'
    with TemporaryDirectory() as directory:
        work = Path(directory).resolve() / 'SDK 空间'
        shutil.copytree(FIXTURE, work / 'Breathe')
        (work / 'requirements.txt').write_bytes('用 5 V 供电。\n'.encode())
        interface, behavior = await collect(server, work)
        changes = next(t for t in interface['tools'] if t['name'] == 'banyu_changes')
        properties = changes['inputSchema']['properties']
        if 'baseline' in properties:
            # Project only the documented M11 optional argument back onto the frozen interface.
            assert not capture, 'Never regenerate the M10 fixture from the M11 service'
            assert properties.pop('baseline') == {
                'anyOf': [{'type': 'string'}, {'type': 'null'}], 'default': None, 'title': 'Baseline'}
            assert changes['description'] == '传工作区相对目录 baseline 比较原版和已绑定副本。无参沿用旧编辑会话。差异不构成批准。'
            changes['description'] = '只复核当前编辑副本的保存差异，不含候选。普通工程返回 unavailable。'
        inspect = next(t for t in interface['tools'] if t['name'] == 'banyu_inspect_verification')
        options = inspect['inputSchema']['properties']
        if 'manifest' in options:
            assert not capture
            assert options.pop('manifest') == {
                'anyOf': [{'type': 'string'}, {'type': 'null'}], 'default': None, 'title': 'Manifest'}
            prefix = '单独传 manifest 相对路径核对普通交付清单。consistent 仅表示证据一致。\n        '
            assert inspect['description'].startswith(prefix)
            inspect['description'] = inspect['description'][len(prefix):]
        verify_file('interface.json', interface, capture)
        verify_file('behavior.json', behavior, capture)
    assert snapshot(FIXTURE) == public_before
    print(f"M10 SDK: {len(interface['tools'])} tools, {len(interface['prompts'])} prompts, "
          f"{len(behavior)} behavior cases")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server', type=Path, default=ROOT,
                        help='root of the source checkout or independently unpacked M10 ZIP')
    parser.add_argument('--capture', action='store_true',
                        help='explicitly regenerate goldens from the reviewed M10 baseline')
    args = parser.parse_args()
    asyncio.run(run(args.server.resolve(), args.capture))
