"""Build the source-only ZIP consumed directly by CPython and DSH."""
import argparse
import ast
from hashlib import sha256
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NAME = 'Banyu-MCP-M11-dev.zip'
CANDIDATE = 'Banyu-MCP-M11-candidate.zip'

# Explicit inputs keep local projects, logs, environment files and build products out.
FILES = {
    'src/banyu': 'stdio.py prompts.py reader.py legacy.py',
    'src/banyu/pcb': 'extract.py query.py paths.py',
    'src/banyu/review': 'facts.py changes.py',
    'src/banyu/schematic': 'netlist.py exports.py',
    'src/banyu/references': 'reader.py chat_ocr.ps1',
    'src/banyu/verification': 'manifest.py reports.py track_rules.py track_record.py track_width.py',
    'src/banyu/core': 'values.py',
    'src/banyu/easyeda': 'board.py',
    'src/banyu/workspace': 'discovery.py project.py session.py',
    'docs': 'verification-format.md',
    'tools': 'make_delivery_manifest.py m9-review.md M8-CLI直接操作流程.md',
    'experiments/omp-base': 'mcp_service.py',
}


def candidate_contents():
    packaging = ROOT / 'packaging'
    contents = {
        'README.md': (packaging / 'README.md').read_bytes(),
        'THIRD-PARTY.md': (packaging / 'THIRD-PARTY.md').read_bytes(),
    }
    native = ROOT / 'docs/native-trial.md'
    contents['docs/native-trial.md'] = native.read_bytes()
    with TemporaryDirectory() as directory:
        root = Path(directory)
        fixtures = ROOT / 'tests/fixtures'
        indicators = runpy.run_path(str(fixtures / 'generate_indicators.py'))
        copies = root / 'copies'
        for name in ('baseline', 'widen-5v', 'wrong-5v'):
            indicators['write_project'](copies / name, indicators['WIDEN'][name])
        delivery = runpy.run_path(str(fixtures / 'verification/sample.py'))['delivery']
        delivery(root / 'delivery/valid')
        delivery(root / 'delivery/wrong-branch', wrong=True)
        for file in root.rglob('*'):
            if file.is_file():
                contents[f'examples/synthetic/{file.relative_to(root).as_posix()}'] = file.read_bytes()
    return contents


def build(path, *, candidate=False):
    files = {name: HERE / name for name in ('__main__.py', 'configure.py', 'README.md', 'requirements-dsh.txt')}
    for parent, names in FILES.items():
        for name in names.split():
            files[f'{parent}/{name}'] = ROOT / parent / name
    contents = {key: file.read_bytes().replace(b'\r\n', b'\n') for key, file in files.items()}
    if candidate:
        contents.update({key: data.replace(b'\r\n', b'\n')
                         for key, data in candidate_contents().items()})
        contents['VERSION.txt'] = b'Banyu MCP M11 candidate\nWindows x64 / CPython 3.12 / MCP stdio\n'
        checksums = ''.join(f'{sha256(data).hexdigest()}  {name}\n'
                            for name, data in sorted(contents.items()))
        contents['SHA256SUMS.txt'] = checksums.encode('utf-8')
    source = ast.parse(contents['src/banyu/stdio.py'])
    tools = {node.name for node in ast.walk(source) if isinstance(node, ast.FunctionDef)
             and any(isinstance(d, ast.Call) and getattr(d.func, 'attr', '') == 'tool'
                     for d in node.decorator_list)}
    if len(tools) != 12 or not {'banyu_pcb_context', 'banyu_open_project', 'banyu_read_reference'} <= tools:
        raise ValueError('Expected the read-only service with 12 tools')
    path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, 'w') as archive:
        for key in sorted(contents):
            archive.writestr(ZipInfo(key), contents[key], compress_type=ZIP_DEFLATED)
    print(f'{path} ({len(contents)} files, {len(tools)} tools)\nSHA256 {sha256(path.read_bytes()).hexdigest()}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', action='store_true', help='include standalone trial documentation and examples')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    output = args.output or ROOT / 'native-replay' / (CANDIDATE if args.candidate else NAME)
    build(output.resolve(), candidate=args.candidate)
