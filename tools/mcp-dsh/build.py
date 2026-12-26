"""Build the source-only ZIP consumed directly by CPython and DSH."""
import argparse
import ast
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NAME = 'Banyu-MCP-M11-dev.zip'

# Explicit inputs keep local projects, logs, environment files and build products out.
FILES = {
    'src/banyu/pcb': 'extract.py query.py paths.py',
    'src/banyu/review': 'facts.py',
    'src/banyu/schematic': 'netlist.py exports.py',
    'src/banyu/references': 'reader.py chat_ocr.ps1',
    'src/banyu/verification': 'reports.py track_rules.py track_record.py track_width.py',
    'src/banyu/core': 'values.py',
    'src/banyu/easyeda': 'board.py',
    'src/banyu/workspace': 'discovery.py project.py session.py',
    'tools': 'editor-common.js verify-cli.py cli-roundtrip.js m9-review.md M8-CLI直接操作流程.md',
    'tools/boardkit': '''
        assembly.py delivery.py design.py desk_ticket.py desk_workspace.py fabrication.py
        handoff.py handoff_report.py inlet.py native.py netlist.py operations.py report.py
        router.py wish.py editor.js icons.svg library.toml review.html chat_ocr.ps1
        m8_extract.py m8_query.py m9_evidence.py m9_paths.py m10_tracks.py
        mcp_build.py mcp_editor.js mcp_native.py mcp_reference.py mcp_repairs.py
        mcp_route.py mcp_route_worker.py mcp_stdio.py mcp_verification.py mcp_workspace.py
        requirements-mcp.txt requirements.txt''',
    'experiments/omp-base': '''
        mcp_service.py layout_edit.py layout_editor.js pcb_layout.py pcb_spacing.py review.py''',
    'experiments/astra-pcb': 'inspect_artwork.py task.py',
    'practice/555-native': 'cli.py editor.js preview.py',
    'practice/555-breathing/tools': '''
        revise_timing.py build_native.py verify_native.py schematic_layout.py editor.js''',
    'practice/555-breathing/design': 'parts.json',
    'practice/B05': 'paste_via.py trace_angles.py',
    'cases/boardkit': 'indicator.toml',
}


def build(path):
    files = {name: HERE / name for name in ('__main__.py', 'configure.py', 'README.md', 'requirements-dsh.txt')}
    for parent, names in FILES.items():
        for name in names.split():
            files[f'{parent}/{name}'] = ROOT / parent / name
    contents = {key: file.read_bytes().replace(b'\r\n', b'\n') for key, file in files.items()}
    source = ast.parse(contents['tools/boardkit/mcp_stdio.py'])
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
    parser.add_argument('--output', type=Path, default=ROOT / 'native-replay' / NAME)
    build(parser.parse_args().output.resolve())
