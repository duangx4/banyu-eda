"""Exercise the development ZIP and a stripped ordinary-project reader in isolation."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
SERVICE = 'experiments/omp-base/mcp_service.py'
READ_ONLY = {
    'mcp_stdio', 'mcp_reference', 'mcp_verification', 'mcp_workspace', 'netlist',
    'm8_extract', 'm8_query', 'm9_evidence', 'm9_paths', 'm10_tracks',
}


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
                if (name.startswith('src/banyu/') or name == SERVICE or
                        (path.parent == Path('tools') and path.suffix == '.md') or
                        (path.parent == Path('tools/boardkit') and path.stem in READ_ONLY)):
                    package.extract(name, small)
        assert list((small / 'experiments').rglob('*.py')) == [small / SERVICE]
        run('tests/workspace/check_legacy.py', full)
        for server in (full, small):
            run('tests/contracts/m10/check_contract.py', '--server', server)
            run('tests/workspace/check_stdio.py', '--server', server)
    print('Full and stripped ordinary-project stdio checks passed')


if __name__ == '__main__':
    check()
