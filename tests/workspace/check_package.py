"""Exercise the development ZIP and a stripped ordinary-project reader in isolation."""
import asyncio
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]


def run(*args):
    subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', *args],
                   cwd=ROOT, check=True, timeout=90)


def check():
    with TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        archive = root / 'dev.zip'
        full, small = root / '完整 测试', root / '只读 测试'
        run('tools/mcp-dsh/build.py', '--output', archive)
        with ZipFile(archive) as package:
            assert package.testzip() is None
            package.extractall(full)
            for name in package.namelist():
                path = Path(name)
                if name.startswith('src/banyu/') or (path.parent == Path('tools') and path.suffix == '.md'):
                    package.extract(name, small)
        assert not (small / 'experiments').exists() and not (small / 'tools/boardkit').exists()
        assert not (full / 'practice').exists() and not (full / 'tools/boardkit').exists()
        empty = root / '空工作区'
        empty.mkdir()
        cfg = runpy.run_path(str(full / 'configure.py'))
        asyncio.run(cfg['probe'](cfg['entry'](empty)))
        assert not list(empty.iterdir())
        run('tests/workspace/check_legacy.py', full)
        for server in (full, small):
            run('tests/contracts/m10/check_contract.py', '--server', server)
            run('tests/workspace/check_stdio.py', '--server', server)
            run('tests/stdio/check_changes.py', server)
            run('tests/stdio/check_manifest.py', server)
    print('Full and stripped ordinary-project stdio checks passed')


if __name__ == '__main__':
    check()
