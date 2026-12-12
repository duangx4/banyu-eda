"""Import a new Breath555 V1 layout and verify its saved and reopened native project.

Input: candidate_dir/v1/{Breath555.kicad_pcb,Breath555.kicad_pro,drc.json}.
Evidence: verification.json, cli-run.json and v1/ under a new output directory.
"""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

EVENT = Path(__file__).resolve().parents[2]
PRACTICE = EVENT / 'practice/555-breathing'
sys.path.insert(0, str(PRACTICE / 'tools'))
import build_native as build
import verify_native as verify

KICAD = Path('C:/Program Files/KiCad/10.0/bin')
SEED = Path('evidence/2026-12-07-cli/native/regulator')
DRC_KEYS = ('violations', 'unconnected_items', 'schematic_parity')

# Only the child interpreter needs KiCad's pcbnew bindings.
READ_PLACEMENT = """
import json, sys, pcbnew
board = pcbnew.LoadBoard(sys.argv[1])
placement = {}
for fp in board.GetFootprints():
    ref = fp.GetReference()
    if not ref or ref in placement or fp.GetLayer() != pcbnew.F_Cu:
        raise ValueError(f'Invalid, duplicate or non-top reference: {ref!r}')
    pos = fp.GetPosition()
    placement[ref] = dict(x=pcbnew.ToMM(pos.x), y=pcbnew.ToMM(pos.y),
                          angle=fp.GetOrientationDegrees(), layerId=1)
print(json.dumps(placement, allow_nan=False))
"""


def run(*args):
    proc = subprocess.run(args, capture_output=True, encoding='utf-8', errors='replace', timeout=120)
    if proc.returncode:
        raise RuntimeError(f'{args[0]} exited {proc.returncode}: {proc.stdout[-1000:]} {proc.stderr[-2000:]}')
    return proc.stdout


def check_drc(path):
    drc = verify.read_json(path)
    for key in DRC_KEYS:
        if drc.get(key) != []:
            raise ValueError(f'Expected an empty {key} array in {path}')
    return {key: len(drc[key]) for key in DRC_KEYS}


def editor_placement(checks):
    result = {}
    for f in checks['footprints']:
        ref = f['ref']
        if ref in result:
            raise ValueError(f'Duplicate editor designator: {ref}')
        result[ref] = dict(x=f['x'], y=f['y'], angle=f['rotation'], layerId=f['layer'])
    return result


def placement_diff(source, native):
    # The V1 converter preserves the origin and rotation but reverses the Y axis.
    actual = {ref: dict(x=p['x'] * 0.0254, y=-p['y'] * 0.0254,
                        angle=p['angle'], layerId=p['layerId']) for ref, p in native.items()}
    delta = {}
    for ref in sorted(source.keys() | actual.keys()):
        a, b = source.get(ref), actual.get(ref)
        if (a and b and a['layerId'] == b['layerId']
                and math.hypot(a['x'] - b['x'], a['y'] - b['y']) <= 0.001
                and abs(math.remainder(a['angle'] - b['angle'], 360)) <= 0.001):
            continue
        delta[ref] = {'expected': a, 'actual': b}
    return delta


def stage(candidate, scratch, target, report):
    source = candidate / 'v1'
    report['candidateDrc'] = check_drc(source / 'drc.json')
    pcb = scratch / 'pcb/v1/Breath555.kicad_pcb'
    sch = scratch / 'design/v1/Breathe.kicad_sch'
    for src, dst in ((source / pcb.name, pcb), (source / 'Breath555.kicad_pro', pcb.with_suffix('.kicad_pro')),
                     (PRACTICE / 'design/v1/Breathe.kicad_sch', sch)):
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        report.setdefault('sha256', {})[src.name] = hashlib.sha256(dst.read_bytes()).hexdigest()

    # Match pcb/check_board.py: parity needs three files with the same stem.
    board = sch.with_suffix('.kicad_pcb')
    shutil.copyfile(pcb, board)
    pro = verify.read_json(pcb.with_suffix('.kicad_pro'))
    pro['meta']['filename'] = 'Breathe.kicad_pro'
    build.save(sch.with_suffix('.kicad_pro'), pro)
    drc = target / 'drc.json'
    run(KICAD / 'kicad-cli.exe', 'pcb', 'drc', '--severity-all', '--schematic-parity',
        '--all-track-errors', '--format', 'json', '--output', drc, board)
    report['recheckedDrc'] = check_drc(drc)
    # migrate_board_settings writes these four V1 diameters as native radii.
    rules = pro['board']['design_settings']['rules']
    default, = (c for c in pro['net_settings']['classes'] if c['name'] == 'Default')
    if (rules['min_via_diameter'], rules['min_through_hole_diameter'],
            default['via_diameter'], default['via_drill']) != (0.60, 0.30, 0.70, 0.35):
        raise ValueError('Candidate via rules differ from the supported V1 native migration')
    placement = json.loads(run(KICAD / 'python.exe', '-B', '-X', 'utf8', '-c', READ_PLACEMENT, pcb))
    if placement.keys() != build.SPEC['parts'].keys():
        raise ValueError('Candidate designators differ from the V1 contract')
    report['sourceMm'] = placement
    # Historical editor export is only a negative control, never a conversion input.
    old = verify.read_json(PRACTICE / 'native-checked/v1/editor-checks.json')
    changed = placement_diff(placement, editor_placement(old))
    report['changedFromOriginal'] = sorted(changed)
    if not changed or {'J1', 'J2', 'SW1'}.intersection(changed):
        raise ValueError('Expected a new placement with J1, J2 and SW1 fixed')
    return placement


def import_v1(scratch, target, log):
    log['doctor'] = build.cli('doctor')
    if not (log['doctor']['connected'] and log['doctor']['versionMatch']):
        raise RuntimeError('Open the matching desktop client first')
    # Redirect both hard-coded roots. Never open the checked-in seed in the client.
    shutil.copytree(EVENT / SEED, scratch / SEED)
    with patch.object(build, 'PRACTICE', scratch), patch.object(build, 'EVENT', scratch):
        archive, log['converter'] = build.convert(scratch)
        project = build.import_native(target, archive, scratch, log)
    log['boardImport'] = build.migrate_board_settings(project)
    log['schematicDisplay'] = {p.name: build.hide_schematic_metadata(p)
                               for p in project.parent.rglob('*') if p.suffix in {'.esch2', '.epcb2'}}
    page, = project.parent.rglob('*.esch2')
    log['schematicLayout'] = build.format_breathe_schematic(page)
    log['synchronized'] = build.run_editor(project, 'sync', log, change={})
    build.export(project, target, log)  # inspect in a new session after the PCB save
    synced, reopened = log['sessions'][-2:]
    if synced['sessionId'] == reopened['sessionId'] or not all(s['closed'] for s in log['sessions']):
        raise RuntimeError('Expected distinct, closed save and inspection sessions')


def verify_v1(target, source, result, errors):
    parts = build.SPEC['parts']
    pins = {f'{ref}.{pin}': net or '' for ref, part in parts.items() for pin, net in part['pins'].items()}
    if len(parts) != 21 or len(pins) != 60 or list(pins.values()).count('') != 2:
        raise ValueError('Expected 21 parts, 58 connected pins and two NC pins')
    expected = {ref: {k: part[k] for k in ('value', 'mpn', 'footprint')} for ref, part in parts.items()}
    rows, values = verify.bom(target / 'BOM.csv')
    result['bom'] = dict(rows=rows, parts=len(values), differences=verify.differences(expected, values))
    for key, name in (('schematicPins', 'netlist.json'), ('pcbPins', 'pcb-netlist.json')):
        actual = verify.netlist_pins(target / name, pcb=key == 'pcbPins')
        result[key] = dict(checked=len(actual), connected=sum(map(bool, actual.values())),
                           differences=verify.differences(pins, actual))
    checks = verify.read_json(target / 'editor-checks.json')
    result['erc'] = checks['erc']
    drc = result['drc'] = checks['drc']
    if checks['erc'] != []:
        errors.append('ERC did not pass')
    if (drc['state'] != 'passed' or drc['totalCount'] != 0 or drc['failedItems'] != 0
            or drc['violations'] != [] or not drc['groups'] or any(g['count'] != 0 for g in drc['groups'])):
        errors.append('DRC did not pass all groups')
    result['footprints'] = {'differences': verify.differences(
        {ref: part['footprint'] for ref, part in parts.items()},
        {f['ref']: f['footprint'] for f in checks['footprints']})}
    board, = target.rglob('*.epcb2')
    saved, geometry = verify.pcb_contents(board)
    result['savedPlacement'] = {'differences': placement_diff(source, saved)}
    result['reopenedPlacement'] = {'differences': placement_diff(source, editor_placement(checks))}
    for key in ('bom', 'schematicPins', 'pcbPins', 'footprints', 'savedPlacement', 'reopenedPlacement'):
        if result[key]['differences']:
            errors.append(f'{key} mismatch')
    counts = Counter()
    for (kind, _), n in geometry.items():
        counts[kind] += n
    result['geometry'] = dict(components=len(saved), primitiveCounts=counts, sha256=verify.geometry_digest(geometry))
    if not all(counts[k] for k in ('LINE', 'VIA', 'BOARD_OUTLINE')):
        errors.append('Incomplete native geometry')
    result['gerber'] = verify.gerber(target / 'Gerber.zip')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('candidate_dir', type=Path)
    parser.add_argument('fresh_output_dir', type=Path)
    args = parser.parse_args()
    candidate = args.candidate_dir.resolve(strict=True)
    out = args.fresh_output_dir.resolve()
    out.mkdir(parents=True, exist_ok=False)
    target = out / 'v1'
    target.mkdir()
    report = {'candidate': str(candidate), 'passed': False, 'versions': {'v1': {}}, 'errors': []}
    log = {'sessions': []}
    try:
        with tempfile.TemporaryDirectory(prefix='astra-pcb-') as tmp:
            scratch = Path(tmp).resolve()
            source = stage(candidate, scratch, target, report)
            import_v1(scratch, target, log)
        verify_v1(target, source, report['versions']['v1'], report['errors'])
        report['passed'] = not report['errors']
    except Exception as exc:
        report['errors'].append(f'{type(exc).__name__}: {exc}')
    finally:
        build.save(out / 'cli-run.json', log)
        build.save(out / 'verification.json', report)
    print('PASS' if report['passed'] else 'FAIL', out / 'verification.json')
    for error in report['errors']:
        print(error, file=sys.stderr)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
