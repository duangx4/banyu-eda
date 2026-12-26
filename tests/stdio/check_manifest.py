"""Use a relocated synthetic bundle against the source or extracted stdio service."""
import asyncio
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'tests/fixtures/verification'), str(ROOT / 'tests/workspace')]
from sample import delivery
from check_stdio import call, connect, snapshot


async def check(server):
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        folder = root / '移动 交付'
        delivery(folder)
        manifest = '移动 交付/manifest.json'
        tool = server / 'tools/make_delivery_manifest.py'
        initial = snapshot(root)
        if tool.exists():
            (root / manifest).unlink()
            cmd = [sys.executable, '-I', '-B', '-X', 'utf8', tool, folder]
            subprocess.run(cmd, check=True, cwd=server)
            assert snapshot(root) == initial
            again = subprocess.run(cmd, capture_output=True, cwd=server)
            assert again.returncode and b'FileExistsError' in again.stderr
        async with connect(server, '--workspace', root) as sdk:
            async def inspect(name=manifest, **extra):
                return await call(sdk, 'inspect_verification', manifest=name, **extra)
            assert (await inspect())['status'] == 'unbound'
            assert (await call(sdk, 'open_project', project='移动 交付/project'))['status'] == 'bound'
            assert (await call(sdk, 'inspect_verification'))['status'] == 'unavailable'
            result = await inspect()
            assert result['status'] == 'consistent' and not result['fabricationApproved'], result
            for args in ({'track_baseline': 'base'}, {'track_report': ''}, {'approved_min_mil': 0}):
                assert (await inspect(**args))['reason'] == 'choose_manifest_or_track'
            for name in ('', '../manifest.json', str(root / manifest), '移动 交付/changes.json'):
                assert (await inspect(name))['status'] == 'unavailable'
            assert snapshot(root) == initial
            (folder / 'reports/BOM.csv').write_bytes(b'changed')
            assert (await inspect())['status'] == 'stale'
            with next((folder / 'project').rglob('*.esch2')).open('ab') as stream:
                stream.write(b'\n')
            assert (await inspect())['status'] == 'stale'
    print('Delivery SDK: evidence checks, exclusive modes, relocation and read-only behavior passed')


if __name__ == '__main__':
    asyncio.run(check(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT))
