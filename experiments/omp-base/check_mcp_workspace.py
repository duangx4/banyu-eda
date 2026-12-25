"""M6.1 SDK regression, or read-only preview of an explicitly selected workspace."""
import argparse
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_mcp_stdio import PROJECT, ROOT, snapshot


@asynccontextmanager
async def session(workspace):
    params = StdioServerParameters(command=sys.executable, cwd=ROOT, args=[
        '-I', '-B', '-X', 'utf8', 'experiments/omp-base/mcp_service.py',
        '--workspace', str(workspace)])
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        hello = await client.initialize()
        assert 'banyu_list_projects' in hello.instructions
        yield client


async def call(client, name='list_projects', **params):
    reply = await client.call_tool('banyu_' + name, params)
    assert not reply.isError and isinstance(reply.structuredContent, dict), name
    return reply.structuredContent


async def prompt(client):
    result = await client.get_prompt('banyu_start')
    return result.messages[0].content.text


async def preview(workspace):
    """Only call the read-only discovery tool. Do not output paths or file names."""
    async with session(workspace) as client:
        info = await call(client)
        print(info['summary'])
        print(info['question'])
        for i, item in enumerate(info['options'], 1):
            print(f"{i}. {item['label']}")


async def exercise(root):
    workspace = root/'新工作区 with spaces'
    workspace.mkdir()
    async with session(workspace) as client:
        assert 'banyu_start' in {p.name for p in (await client.list_prompts()).prompts}
        tools = {t.name: t for t in (await client.list_tools()).tools}
        listing = tools['banyu_list_projects']
        assert listing.annotations.readOnlyHint
        assert listing.inputSchema['properties']['intent']['default'] == 'unspecified'
        assert '从零设计一块板' in await prompt(client)
        empty = await call(client)
        assert empty['count'] == 0 and not empty['projects'] and empty['workspaceState'] == 'empty'
        assert empty['nextAction'] == 'ask_intent' and len(empty['options']) == 4
        clear = await call(client, intent='new_design')
        assert clear['nextAction'] == 'discuss_requirements' and not clear['question'] and not clear['options']
        assert (await call(client, intent='modify'))['nextAction'] == 'provide_project'
        assert (await client.call_tool('banyu_list_projects', {'intent': 'invalid'})).isError
        assert (await call(client, 'project_status'))['status'] == 'unbound'
        assert not list(workspace.iterdir())
        print('Empty workspace, explicit task, optional prompt and no writes: OK')

        (workspace/'private.CSV').write_text('private contents', encoding='utf8')
        before = snapshot(workspace)
        refs = await call(client)
        assert refs['workspaceState'] == 'references' and refs['referenceCounts'] == {'table': 1}
        assert 'private.CSV' not in json.dumps(refs) and 'private contents' not in json.dumps(refs)
        assert 'private.CSV' not in await prompt(client)
        assert (await call(client, intent='references'))['nextAction'] == 'discuss_requirements'
        assert snapshot(workspace) == before

        lone = workspace/'incomplete.eprj3'
        lone.touch()
        info = await call(client, intent='modify')
        assert info['workspaceState'] == 'incomplete' and info['nextAction'] == 'provide_project'
        assert info['projects'][0]['missingFiles'] == ['pcb/*.epcb2', '*.esch2']
        lone.unlink()
        source = copytree(ROOT/PROJECT, workspace/'第一版')
        before = snapshot(workspace)
        single = await call(client, intent='inspect')
        assert single['workspaceState'] == 'single' and single['nextAction'] == 'open_project'
        assert (await call(client, 'project_status'))['status'] == 'unbound'
        selected = single['projects'][0]['relativePath']
        assert selected == '第一版/Breathe.eprj3'
        assert '检查设计问题' in await prompt(client)
        assert snapshot(workspace) == before
        print('References and new project discovered in the same session: OK')

        copytree(source, workspace/'第二版')
        before = snapshot(workspace)
        multiple = await call(client, intent='modify')
        assert multiple['workspaceState'] == 'multiple' and multiple['nextAction'] == 'choose_project'
        assert not multiple['options'] and (await call(client, 'project_status'))['status'] == 'unbound'
        opened = await call(client, 'open_project', project=selected)
        assert opened['status'] == 'bound'
        bound = await call(client, intent='check')
        assert bound['boundProject'] == selected and bound['nextAction'] == 'check_binding'
        assert snapshot(workspace) == before
        assert (await call(client, 'pin', ref='U2', pin='5'))['nets'] == ['CTRL']

        (workspace/'broken.eprj3').touch()
        before = snapshot(workspace)
        assert (await call(client, 'open_project', project='broken.eprj3'))['status'] == 'unavailable'
        assert (await call(client, 'project_status'))['status'] == 'unbound'
        assert (await call(client, 'open_project', project=selected))['status'] == 'bound'
        assert (await call(client, 'open_project', project=str(root)))['status'] == 'unavailable'
        assert (await call(client, 'project_status'))['status'] == 'unbound'
        assert (await call(client, 'open_project', project=selected))['status'] == 'bound'
        outside = copytree(source, root/'outside')
        link = workspace/'link'
        if sys.platform == 'win32':
            import _winapi
            _winapi.CreateJunction(str(outside), str(link))
        else:
            link.symlink_to(outside, target_is_directory=True)
        try:
            filtered = await call(client)
            assert filtered['count'] == 3 and filtered['skippedLinks'] == 1
            missing = {item['relativePath']: item['missingFiles'] for item in filtered['projects']}
            assert missing['broken.eprj3'] == ['pcb/*.epcb2', '*.esch2'] and missing[selected] == []
            assert (await call(client, 'open_project', project='link/Breathe.eprj3'))['status'] == 'unavailable'
            assert (await call(client, 'project_status'))['status'] == 'unbound'
            assert (await call(client, 'open_project', project=selected))['status'] == 'bound'
        finally:
            if link.is_junction():
                link.rmdir()
            else:
                link.unlink()
        status = await call(client, 'project_status')
        assert status['status'] == 'available' and status['filesUnchanged']
        assert status['project'] == opened['project'] and status['projectSha256'] == opened['projectSha256']
        assert snapshot(workspace) == before
        print('Multiple candidates, explicit binding, bad project, scope and link rejection: OK')


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, help='preview only, no test files or project binding')
    folder = parser.parse_args().workspace
    if folder is not None:
        if not folder.is_dir():
            parser.error('工作目录不存在或不可访问')
        await preview(folder.resolve())
    else:
        with TemporaryDirectory(prefix='banyu-workspace-') as tmp:
            await exercise(Path(tmp).resolve())


if __name__ == '__main__':
    asyncio.run(main())
