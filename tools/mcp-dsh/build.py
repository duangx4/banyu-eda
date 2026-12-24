"""Build the source-only ZIP consumed directly by CPython and DSH."""
import argparse
import ast
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NAME = 'Banyu-MCP-M7-DSH.zip'

# Explicit inputs keep local projects, logs, environment files and build products out.
FILES = {
    'tools': 'editor-common.js verify-cli.py cli-roundtrip.js',
    'tools/boardkit': '''
        assembly.py delivery.py design.py desk_ticket.py desk_workspace.py fabrication.py
        handoff.py handoff_report.py inlet.py native.py netlist.py operations.py report.py
        router.py wish.py editor.js icons.svg library.toml review.html chat_ocr.ps1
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
    if len(tools) != 18 or not {'banyu_preview_project_change', 'banyu_apply_project_change'} <= tools:
        raise ValueError('Expected the M7 service with 18 tools')
    path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, 'w') as archive:
        for key in sorted(contents):
            archive.writestr(ZipInfo(key), contents[key], compress_type=ZIP_DEFLATED)
    print(f'{path} ({len(contents)} files, {len(tools)} tools)\nSHA256 {sha256(path.read_bytes()).hexdigest()}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'native-replay' / NAME)
    build(parser.parse_args().output.resolve())
