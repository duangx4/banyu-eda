'''Official MCP SDK smoke test for the public 555 breathing-light exercise board.'''
import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
PROJECT = Path('practice/555-breathing/native-checked/v1/Breathe')


def snapshot(folder):
    return {path.relative_to(folder).as_posix(): sha256(path.read_bytes()).hexdigest()
            for path in folder.rglob('*') if path.is_file()}


async def injected_cli_failure(project_folder):
    """Test error propagation on a temporary copy. Never touches the public input."""
    with TemporaryDirectory(prefix='banyu-mcp-failure-') as temporary:
        workspace = Path(temporary).resolve()
        source = workspace / 'fixture' / project_folder.name
        source.parent.mkdir()
        copytree(project_folder, source)
        before = snapshot(source)
        launcher = f'''import sys
sys.path.insert(0, {str(ROOT)!r})
from tools.boardkit.mcp_native import McpScratchProject
from tools.boardkit.mcp_stdio import main
def fail_stage(self, phase, *args, **kwargs):
    self.log['current'] = phase
    raise RuntimeError('mock CLI failure')
McpScratchProject.stage = fail_stage
main(['--workspace', {str(workspace)!r}])
'''
        params = StdioServerParameters(command=sys.executable, cwd=ROOT,
            args=['-I', '-B', '-X', 'utf8', '-c', launcher])
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            project = str((source / (project_folder.name + '.eprj3')).resolve())
            opened = (await client.call_tool('banyu_open_project', {'project': project})).structuredContent
            assert opened['status'] == 'bound', opened
            failed = (await client.call_tool('banyu_verify_board', dict(
                source_sha256=opened['projectSha256'], confirm=True))).structuredContent
            assert failed['status'] == 'failed' and failed['sourceUnchanged'], failed
            assert failed['errorType'] == 'RuntimeError' and failed['failureStage'] == 'verify', failed
            assert failed['attemptedCopy'] and Path(failed['runPath']).is_file(), failed
            failed_project = Path(failed['attemptedCopy']) / project_folder.name / (project_folder.name + '.eprj3')
            failed_open = (await client.call_tool('banyu_open_project', {'project': str(failed_project)})).structuredContent
            assert failed_open['status'] == 'bound', failed_open
            report = (await client.call_tool('banyu_inspect_verification', {})).structuredContent
            assert report['status'] == 'unavailable' and report['cliError']['type'] == 'RuntimeError', report
        assert snapshot(source) == before


async def main(workspace=None):
    project_folder = (ROOT / PROJECT).resolve()
    project = project_folder / (project_folder.name + '.eprj3')
    before = snapshot(project_folder)
    if workspace:
        workspace = Path(workspace)
        if not workspace.is_absolute():
            workspace = ROOT / workspace
        workspace = workspace.resolve()
        scope_arg = '--workspace'
        scope = workspace
    else:
        scope_arg = '--project'
        scope = project_folder
    params = StdioServerParameters(command=sys.executable, cwd=ROOT, args=[
        '-I', '-B', '-X', 'utf8', 'experiments/omp-base/mcp_service.py', scope_arg, str(scope)])
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        hello = await client.initialize()
        tools = (await client.list_tools()).tools
        print(hello.protocolVersion, [tool.name for tool in tools])
        expected = {'banyu_list_projects', 'banyu_open_project', 'banyu_project_status',
                    'banyu_pin', 'banyu_net', 'banyu_changes', 'banyu_ticket',
                    'banyu_inspect_verification', 'banyu_resume_failed_board', 'banyu_trace',
                    'banyu_verify_board', 'banyu_plan_route', 'banyu_preview_board', 'banyu_create_board',
                    'banyu_read_reference', 'banyu_project_overview',
                    'banyu_preview_project_change', 'banyu_apply_project_change'}
        assert expected <= {tool.name for tool in tools}
        writes = {'banyu_resume_failed_board', 'banyu_verify_board', 'banyu_create_board',
                  'banyu_apply_project_change'}
        assert all(tool.annotations.readOnlyHint == (tool.name not in writes) for tool in tools)
        listed = (await client.call_tool('banyu_list_projects', {})).structuredContent
        assert any(item['project'] == str(project) for item in listed['projects']), listed
        if workspace:
            unbound = (await client.call_tool('banyu_project_status', {})).structuredContent
            assert unbound['status'] == 'unbound', unbound
            opened = (await client.call_tool('banyu_open_project', {'project': str(project)})).structuredContent
            assert opened['status'] == 'bound' and opened['project'] == str(project), opened
        outside = (await client.call_tool('banyu_open_project', {'project': str(ROOT / 'README.md')})).structuredContent
        assert outside['status'] == 'unavailable' and '工作目录内' in outside['message'], outside
        status = (await client.call_tool('banyu_project_status', {})).structuredContent
        assert status['status'] == 'available' and status['filesUnchanged'], status
        report = (await client.call_tool('banyu_inspect_verification', {})).structuredContent
        assert report['status'] == 'unavailable', report
        for ref, pin in (('U2', '5'), ('NO_SUCH_PART', '33')):
            reply = await client.call_tool('banyu_pin', {'ref': ref, 'pin': pin})
            assert not reply.isError, reply.content
            result = reply.structuredContent
            assert result['pcbSha256'] == before['pcb/Breathe.epcb2'], result
            if ref == 'U2':
                assert result['matched'] and result['nets'] == ['CTRL'] and result['peers'] == ['C4.1'], result
            else:
                assert not result['matched'] and not result['nets'] and not result['peers'], result
            print(json.dumps(result, ensure_ascii=False))
        net = (await client.call_tool('banyu_net', {'net': 'CTRL'})).structuredContent
        assert net['pcbSha256'] == before['pcb/Breathe.epcb2'] and net['matched']
        assert set(net['pads']) == {'U2.5', 'C4.1'} and net['padCount'] == 2 and not net['truncated']
        print(json.dumps(net, ensure_ascii=False))
    assert snapshot(project_folder) == before
    await injected_cli_failure(project_folder)
    print(f'Closed stdio; {len(before)} source files unchanged; injected CLI error remained failed.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path,
                        help='optional fixed workspace containing the public exercise project')
    asyncio.run(main(parser.parse_args().workspace))
