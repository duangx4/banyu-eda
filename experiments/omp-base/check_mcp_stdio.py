'''Official MCP SDK smoke test for the public 555 breathing-light exercise board.'''
import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
PROJECT = Path('practice/555-breathing/native-checked/v1/Breathe')


def snapshot(folder):
    return {path.relative_to(folder).as_posix(): sha256(path.read_bytes()).hexdigest()
            for path in folder.rglob('*') if path.is_file()}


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
        expected = {'banyu_list_projects', 'banyu_read_reference', 'banyu_open_project',
                    'banyu_project_status', 'banyu_pcb_context', 'banyu_project_overview',
                    'banyu_inspect_verification', 'banyu_trace', 'banyu_pin', 'banyu_net',
                    'banyu_changes', 'banyu_ticket'}
        assert {tool.name for tool in tools} == expected
        assert all(tool.annotations.readOnlyHint is True for tool in tools)
        prompts = {prompt.name for prompt in (await client.list_prompts()).prompts}
        assert {'banyu_start', 'banyu_cli_operator', 'banyu_hardware_review'} <= prompts, prompts
        guide = await client.get_prompt('banyu_cli_operator', {})
        assert 'invoke --session' in guide.messages[0].content.text
        listed = (await client.call_tool('banyu_list_projects', {})).structuredContent
        assert any(item['project'] == str(project) for item in listed['projects']), listed
        if workspace:
            unbound = (await client.call_tool('banyu_project_status', {})).structuredContent
            assert unbound['status'] == 'unbound', unbound
            opened = (await client.call_tool('banyu_open_project', {'project': str(project)})).structuredContent
            assert opened['status'] == 'bound' and opened['project'] == str(project), opened
        outside = (await client.call_tool('banyu_open_project', {'project': str(ROOT / 'README.md')})).structuredContent
        assert outside['status'] == 'unavailable' and '工作目录内' in outside['message'], outside
        assert (await client.call_tool('banyu_project_status', {})).structuredContent['status'] == 'unbound'
        assert (await client.call_tool('banyu_open_project', {'project': str(project)})).structuredContent['status'] == 'bound'
        status = (await client.call_tool('banyu_project_status', {})).structuredContent
        assert status['status'] == 'available' and status['filesUnchanged'], status
        report = (await client.call_tool('banyu_inspect_verification', {})).structuredContent
        assert report['status'] == 'unavailable', report
        context_tool = {tool.name: tool for tool in tools}['banyu_pcb_context']
        assert context_tool.annotations.readOnlyHint
        context = (await client.call_tool('banyu_pcb_context', {'limit': 5, 'include_svg': True})).structuredContent
        assert context['status'] == 'available' and context['units'] == 'mil', context
        assert context['source_sha256'] == status['projectSha256'] and context['objects'], context
        assert context['svg'].startswith('<svg ') and not context['applied'], context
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
    print(f'Closed stdio; {len(before)} source files unchanged; MCP exposed only reference tools and prompts.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path,
                        help='optional fixed workspace containing the public exercise project')
    asyncio.run(main(parser.parse_args().workspace))
