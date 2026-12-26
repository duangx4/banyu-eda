"""Exercise session isolation and project-wide freshness over MCP stdio."""
import argparse
import asyncio
from contextlib import asynccontextmanager
from hashlib import sha256
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / 'practice/555-breathing/native-checked/v1/Breathe'
PCB = Path('pcb/Breathe.epcb2')
SCHEMATIC = Path('sch/Breathe/Breathe.esch2')


def snapshot(folder):
    return {path.relative_to(folder).as_posix(): sha256(path.read_bytes()).hexdigest()
            for path in folder.rglob('*') if path.is_file()}


def append_empty_line(path):
    with path.open('ab') as stream:
        stream.write(b'\n')


@asynccontextmanager
async def connect(server, scope, folder):
    params = StdioServerParameters(command=sys.executable, cwd=server, args=[
        '-I', '-B', '-X', 'utf8', 'experiments/omp-base/mcp_service.py', scope, str(folder)
    ])
    async with stdio_client(params) as streams, ClientSession(*streams) as sdk:
        await sdk.initialize()
        yield sdk


async def call(sdk, name, **args):
    reply = await sdk.call_tool(f'banyu_{name}', args)
    assert not reply.isError, (name, reply.content)
    return reply.structuredContent


async def exercise(server, workspace_a, workspace_b):
    initial_a, initial_b = snapshot(workspace_a), snapshot(workspace_b)
    workspace_errors = {}
    async with connect(server, '--workspace', workspace_a) as first, \
               connect(server, '--workspace', workspace_b) as second:
        bound_a, bound_b = await asyncio.gather(
            call(first, 'open_project', project='Breathe'),
            call(second, 'open_project', project='Breathe'),
        )
        assert bound_a['status'] == bound_b['status'] == 'bound'
        assert bound_a['projectSha256'] != bound_b['projectSha256']
        assert bound_a['pcbSha256'] != bound_b['pcbSha256']
        for sdk, bound, workspace in ((first, bound_a, workspace_a), (second, bound_b, workspace_b)):
            result = await call(sdk, 'project_status')
            assert result['status'] == 'available' and result['filesUnchanged']
            assert result['projectSha256'] == bound['projectSha256']
            assert result['pcbSha256'] == bound['pcbSha256']
            assert Path(result['project']) == workspace / 'Breathe/Breathe.eprj3'

        context = await call(first, 'pcb_context', kind='trace', limit=1)
        assert context['status'] == 'available'
        trace_id = context['objects'][0]['id']

        assert snapshot(workspace_a) == initial_a
        assert snapshot(workspace_b) == initial_b
        append_empty_line(workspace_a / 'Breathe' / SCHEMATIC)
        changed_a = snapshot(workspace_a)
        assert changed_a.keys() == initial_a.keys()
        assert {name for name in initial_a if initial_a[name] != changed_a[name]} == {
            (Path('Breathe') / SCHEMATIC).as_posix()
        }
        stale_calls = [
            ('project_status', {}),
            ('trace', {'identifier': trace_id}),
            ('pin', {'ref': 'U2', 'pin': '5'}),
            ('net', {'net': 'GND'}),
            ('pcb_context', {'limit': 1}),
            ('inspect_verification', {}),
        ]
        results = await asyncio.gather(*(call(first, name, **args) for name, args in stale_calls))
        for (name, _), row in zip(stale_calls, results):
            if row.get('status') != 'stale':
                workspace_errors[name] = row.get('status')
        assert results[0]['pcbSha256'] == bound_a['pcbSha256']
        assert results[0]['projectSha256'] != bound_a['projectSha256']

        other = await call(second, 'pcb_context', limit=1)
        assert other['status'] == 'available' and other['source_sha256'] == bound_b['projectSha256']
        failed = await call(first, 'open_project', project='does-not-exist')
        assert failed['status'] == 'unavailable'
        assert (await call(first, 'project_status'))['status'] == 'unbound'
        still_bound = await call(second, 'project_status')
        assert still_bound['status'] == 'available'
        assert still_bound['projectSha256'] == bound_b['projectSha256']

        rebound = await call(first, 'open_project', project='Breathe')
        assert rebound['status'] == 'bound'
        assert rebound['projectSha256'] == results[0]['projectSha256']
        assert rebound['pcbSha256'] == bound_a['pcbSha256']
        new_context = await call(first, 'pcb_context', limit=1)
        assert new_context['status'] == 'available'
        assert new_context['source_sha256'] == rebound['projectSha256']
        assert snapshot(workspace_a) == changed_a
        assert snapshot(workspace_b) == initial_b

    async with connect(server, '--project', workspace_a / 'Breathe') as sdk:
        current = await call(sdk, 'project_status')
        assert current['status'] == 'available' and current['filesUnchanged']
        assert current['projectSha256'] == rebound['projectSha256']
        assert current['pcbSha256'] == rebound['pcbSha256']
    assert snapshot(workspace_a) == changed_a
    assert snapshot(workspace_b) == initial_b
    assert not workspace_errors, f'Expected stale after schematic-only change: {workspace_errors}'


async def run(server):
    original = snapshot(FIXTURE)
    assert original, 'Missing tracked public fixture board'
    with TemporaryDirectory() as temporary:
        workspace_a = Path(temporary).resolve() / 'workspace A'
        workspace_b = Path(temporary).resolve() / 'workspace B'
        shutil.copytree(FIXTURE, workspace_a / 'Breathe')
        shutil.copytree(FIXTURE, workspace_b / 'Breathe')
        append_empty_line(workspace_b / 'Breathe' / PCB)
        try:
            await exercise(server, workspace_a, workspace_b)
        finally:
            assert snapshot(FIXTURE) == original
    print('SDK workspace isolation, schematic freshness, failed switch, rebind and --project passed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server', type=Path, default=ROOT)
    args = parser.parse_args()
    asyncio.run(run(args.server.resolve()))
