'''M7 SDK test for read-only localized-revision preview and one-time authorization.'''
import asyncio
from hashlib import sha256
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
SOURCE = ROOT / 'practice/555-breathing/native-checked/v1/Breathe'


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): sha256(p.read_bytes()).hexdigest()
            for p in folder.rglob('*') if p.is_file()}


async def main():
    with TemporaryDirectory(prefix='banyu-m7-') as temporary:
        workspace = Path(temporary).resolve()
        project_dir = workspace / 'input' / SOURCE.name
        project_dir.parent.mkdir()
        copytree(SOURCE, project_dir)
        before = snapshot(project_dir)
        launcher = f'''import sys
sys.path.insert(0, {str(ROOT)!r})
from tools.boardkit.mcp_native import McpScratchProject
from tools.boardkit.mcp_stdio import main
def fail_stage(self, phase, *args, **kwargs):
    self.log['current'] = phase
    raise RuntimeError('M7 injected CLI failure')
McpScratchProject.stage = fail_stage
main(['--workspace', {str(workspace)!r}])
'''
        params = StdioServerParameters(command=sys.executable, cwd=ROOT,
            args=['-I', '-B', '-X', 'utf8', '-c', launcher])
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            names = {t.name for t in (await client.list_tools()).tools}
            assert {'banyu_preview_project_change', 'banyu_apply_project_change'} <= names
            opened = (await client.call_tool('banyu_open_project', {
                'project': str(project_dir / (SOURCE.name + '.eprj3'))})).structuredContent
            assert opened['status'] == 'bound', opened
            repair = {'lines': [['GND', 1, 101, 82, 103, 82, .2]]}
            preview = (await client.call_tool('banyu_preview_project_change', {
                'repairs': repair, 'version': 'm7-smoke'})).structuredContent
            assert preview['status'] == 'requires_confirmation', preview
            assert preview['sourceProjectSha256'] == opened['projectSha256'], preview
            assert preview['destination'].endswith('boardkit-m7-smoke'), preview
            assert preview['changedNets'] == ['GND'] and preview['requestedLines'] == 1, preview
            assert snapshot(project_dir) == before, 'preview changed source files'
            assert not (workspace / 'boardkit-m7-smoke').exists(), 'preview created destination'
            reopened = (await client.call_tool('banyu_open_project', {
                'project': str(project_dir / (SOURCE.name + '.eprj3'))})).structuredContent
            assert reopened['status'] == 'bound', reopened
            switched = (await client.call_tool('banyu_apply_project_change', {
                'change_id': preview['changeId'],
                'source_sha256': preview['sourceProjectSha256'],
                'confirm': True})).structuredContent
            assert switched['status'] == 'requires_preview', switched
            preview = (await client.call_tool('banyu_preview_project_change', {
                'repairs': repair, 'version': 'm7-smoke'})).structuredContent
            assert preview['status'] == 'requires_confirmation', preview
            pending = (await client.call_tool('banyu_apply_project_change', {
                'change_id': preview['changeId'], 'source_sha256': preview['sourceProjectSha256'],
                'confirm': False})).structuredContent
            assert pending['status'] == 'requires_confirmation', pending
            stale = (await client.call_tool('banyu_apply_project_change', {
                'change_id': preview['changeId'], 'source_sha256': '0' * 64,
                'confirm': True})).structuredContent
            assert stale['status'] == 'stale', stale
            replay = (await client.call_tool('banyu_apply_project_change', {
                'change_id': preview['changeId'], 'source_sha256': preview['sourceProjectSha256'],
                'confirm': True})).structuredContent
            assert replay['status'] == 'requires_preview', replay
            preview2 = (await client.call_tool('banyu_preview_project_change', {
                'repairs': repair, 'version': 'm7-smoke'})).structuredContent
            assert preview2['status'] == 'requires_confirmation', preview2
            touched = project_dir / 'pcb' / 'Breathe.epcb2'
            original = touched.read_bytes()
            try:
                touched.write_bytes(original + b' ')
                changed = (await client.call_tool('banyu_apply_project_change', {
                    'change_id': preview2['changeId'],
                    'source_sha256': preview2['sourceProjectSha256'],
                    'confirm': True})).structuredContent
                assert changed['status'] == 'stale', changed
            finally:
                touched.write_bytes(original)
            preview3 = (await client.call_tool('banyu_preview_project_change', {
                'repairs': repair, 'version': 'm7-failure'})).structuredContent
            assert preview3['status'] == 'requires_confirmation', preview3
            failed = (await client.call_tool('banyu_apply_project_change', {
                'change_id': preview3['changeId'],
                'source_sha256': preview3['sourceProjectSha256'],
                'confirm': True})).structuredContent
            assert failed['status'] == 'failed' and failed['sourceUnchanged'], failed
            assert failed['failureStage'] == 'resume' and failed['errorType'] == 'RuntimeError', failed
            assert Path(failed['runPath']).is_file() and Path(failed['attemptedCopy']).is_dir(), failed
        assert snapshot(project_dir) == before
        assert len(list(workspace.glob('boardkit-*'))) == 1
        print('M7 SDK preview, confirmation, snapshot, replay and injected-failure checks passed.')
        print('Source unchanged; injected native stage failed honestly in one isolated retained copy.')


if __name__ == '__main__':
    asyncio.run(main())
