"""Create and verify a new B05 Rev C.2 local input-bypass layout candidate."""
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
import json
import math
import os
from pathlib import Path
from shutil import copytree, ignore_patterns
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
EVENT = HERE.parents[1]
BASE = EVENT / 'native-replay' / 'X1-C-c22-20261212-234813'
if __name__ == '__main__':
    os.environ['BANYU_X1_REV'] = 'C'
    os.environ['BANYU_X1_RUN'] = 'X1-C-2-power-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f')
from x1 import OUT, PRJ, PCB, NAME, REV_C, action, load, save
from verify import active, require
from release import checks
from revb import accept
from simulation import bom
from paste_via import scan
from review import plane
from shapely.geometry import Point


def prepare(base=BASE):
    require(__debug__, 'run with assertions enabled')
    require(REV_C and OUT.name.startswith('X1-C-2-power-') and not OUT.exists(), 'new isolated copy required')
    source = base / NAME
    verification = load(base / 'verification.json')
    require(verification['rev'] == 'C' and verification['components'] == 99 and
            verification['pins'] == 356 and verification['erc'] == 0 and
            verification['strictDrc'] == 0, 'unexpected C.1 baseline verification')
    for name, digest in verification['files'].items():
        matches = list(source.rglob(name))
        require(len(matches) == 1 and sha256(matches[0].read_bytes()).hexdigest() == digest,
                'C.1 baseline hash mismatch: ' + name)
    OUT.mkdir()
    copytree(source, PRJ, ignore=ignore_patterns('*.log'))
    require(sha256(PCB.read_bytes()).hexdigest() == verification['files']['PCB1.epcb2'],
            'copied PCB differs from frozen C.1')
    print('Frozen C.1 copy:', OUT, flush=True)


def edit_and_reopen():
    result = action('movePowerBypass', copyOnly=True)
    require(result['errors'] == [], 'native strict DRC after edit')
    save(OUT / 'power-bypass-edit.json', result)
    # Each action opens a fresh headless CLI session; later sessions therefore
    # re-read the saved source from disk rather than inspecting an unsaved tab.
    for stage in ('check', 'final', 'board', 'model'):
        action(stage)


def primitive_counts(path):
    by_kind = defaultdict(Counter)
    for kind, data in active(path, 'PCB'):
        if kind in ('DOCHEAD', 'POURED'):
            continue
        by_kind[kind][json.dumps(data, sort_keys=True, separators=(',', ':'))] += 1
    return by_kind


def unpack(counter):
    return [json.loads(raw) for raw, count in counter.items() for _ in range(count)]


def pad_map(part):
    return {str(p[0]): p[1] for p in part['pads']}


def pad_xy(parts, ref, number):
    row = next(p for p in parts[ref]['pads'] if str(p[0]) == str(number))
    return (row[2] * .0254, -row[3] * .0254)


def finish(base=BASE, *, publish=False):
    verification = checks()
    accept()
    electrical = load(OUT / 'electrical.json')

    before_parts = load(base / 'final.json')['all']
    after_parts = load(OUT / 'final.json')['all']
    require(before_parts.keys() == after_parts.keys(), 'component set changed')
    require(bom(base) == bom(OUT), 'BOM changed')
    for ref in before_parts:
        old, new = before_parts[ref], after_parts[ref]
        if ref not in ('C1', 'C2'):
            require(old == new, 'unexpected component or pad change: ' + ref)
            continue
        for key in ('code', 'footprint', 'model'):
            require(old[key] == new[key], ref + ' ' + key + ' changed')
        require(pad_map(old) == pad_map(new), ref + ' pad numbers or nets changed')

    old_board, new_board = load(base / 'board.json'), load(OUT / 'board.json')
    require(old_board.keys() == new_board.keys(), 'PCB component map changed')
    for ref in old_board:
        if ref not in ('C1', 'C2'):
            require(old_board[ref] == new_board[ref], 'unexpected component movement: ' + ref)
    expected_pos = {'C1': (18.8, 2.0, 90), 'C2': (19.55, 7.55, 270)}
    for ref, (x, y, angle) in expected_pos.items():
        p = new_board[ref]
        require(abs(p['x'] * .0254 - x) < .01 and abs(-p['y'] * .0254 - y) < .01 and
                p['a'] % 360 == angle, ref + ' position/rotation')
        require(p['code'] == old_board[ref]['code'] and
                p['footprint'] == old_board[ref]['footprint'] and
                p['model'] == old_board[ref]['model'], ref + ' physical identity changed')

    # Compare saved board primitives. Only the four original capacitor feed
    # segments, five replacement segments, and two local ground vias may differ.
    old_geo, new_geo = primitive_counts(base / NAME / 'pcb' / 'PCB1.epcb2'), primitive_counts(PCB)
    kinds = set(old_geo) | set(new_geo)
    for kind in kinds - {'LINE', 'VIA', 'COMPONENT', 'ATTR'}:
        require(old_geo[kind] == new_geo[kind], 'unexpected PCB primitive change: ' + kind)
    def identities(rows):
        return Counter(json.dumps({k: v for k, v in row.items() if k not in ('x', 'y', 'angle')},
                                  sort_keys=True) for row in unpack(rows['COMPONENT']))
    require(identities(old_geo) == identities(new_geo), 'component properties changed')
    old_attrs = {(d['parentId'], d['key']): d for d in unpack(old_geo['ATTR'])}
    new_attrs = {(d['parentId'], d['key']): d for d in unpack(new_geo['ATTR'])}
    require(old_attrs.keys() == new_attrs.keys(), 'PCB attribute set changed')
    moved_caps = {old_board[ref]['id'] for ref in ('C1', 'C2')}
    for key, old in old_attrs.items():
        new = new_attrs[key]
        if old['parentId'] in moved_caps:
            for field in old.keys() | new.keys():
                if field in {'x', 'y', 'angle'}:
                    continue
                require(old.get(field) == new.get(field), 'unexpected capacitor attribute change: ' + str(key) + '/' + field)
        else:
            require(old == new, 'unexpected PCB attribute change: ' + str(key))
    gone_lines = unpack(old_geo['LINE'] - new_geo['LINE'])
    added_lines = unpack(new_geo['LINE'] - old_geo['LINE'])
    def segments(rows):
        require(all(row['layerId'] == 1 for row in rows), 'wrong branch layer')
        return Counter((row['netName'], *(round(row[k] * (-.0254 if k.endswith('Y') else .0254), 3)
                                          for k in ('startX', 'startY', 'endX', 'endY', 'width')))
                       for row in rows)
    require(segments(gone_lines) == Counter([
        ('USB_5V', 29.05, 4.5, 30.85, 2.7, .30), ('USB_5V', 30.85, 2.7, 32.7, 2.7, .30),
        ('EXT_5V', 18.3, 3.6, 17.8, 3.1, .30), ('EXT_5V', 17.8, 3.1, 17.8, 1.6, .30),
    ]), 'unexpected removed copper lines')
    require(segments(added_lines) == Counter([
        ('USB_5V', 18.25, 4.4, 18.25, 4.1, .16), ('USB_5V', 18.25, 4.1, 19., 4.1, .16),
        ('USB_5V', 19., 4.1, 19., 2.7, .30), ('USB_5V', 19., 2.7, 18.801, 2.7, .30),
        ('EXT_5V', 19.05, 6.8, 19.55, 6.85, .30),
    ]), 'unexpected added copper lines')
    gone_vias = unpack(old_geo['VIA'] - new_geo['VIA'])
    added_vias = unpack(new_geo['VIA'] - old_geo['VIA'])
    require(not gone_vias and len(added_vias) == 2 and all(x['netName'] == 'GND' for x in added_vias),
            'unexpected via changes')
    actual_vias = sorted((round(x['centerX'] * .0254, 3), round(-x['centerY'] * .0254, 3))
                         for x in added_vias)
    require(actual_vias == [(19.45, 1.8), (20.35, 8.25)], 'local GND via coordinates')

    before_outline = Counter(raw for raw in old_geo['POLY'] if json.loads(raw).get('layerId') == 11)
    after_outline = Counter(raw for raw in new_geo['POLY'] if json.loads(raw).get('layerId') == 11)
    require(before_outline == after_outline, 'board outline changed')

    require(all(round(v['holeDiameter'] * .0254, 3) == .30 and round(v['viaDiameter'] * .0254, 3) == .52
                for v in added_vias), 'GND via dimensions')
    distances = {}
    for i, (ref, pin) in enumerate((('C1', '6'), ('C2', '3'))):
        distances[f'{ref}_to_U3_{pin}'] = math.dist(pad_xy(after_parts, ref, '1'), pad_xy(after_parts, 'U3', pin))
        distances[f'{ref}_GND_to_localVia'] = math.dist(pad_xy(after_parts, ref, '2'), actual_vias[i])
    require(distances['C1_to_U3_6'] <= 2.5 and distances['C2_to_U3_3'] <= 1.6 and
            distances['C1_GND_to_localVia'] <= 1.0 and distances['C2_GND_to_localVia'] <= 1.0,
            'bypass pad or local via distance')
    c3_u4 = math.dist(pad_xy(after_parts, 'C3', '1'), pad_xy(after_parts, 'U4', '2'))
    require(abs(c3_u4 - 2.247) < .002, 'C3/U4 input loop changed')

    paste_scan = scan(OUT / 'Gerber.zip')
    require(not paste_scan['hits'], 'paste-to-via overlap')
    with ZipFile(OUT / 'Gerber.zip') as gerber:
        gnd = plane(gerber.read('Gerber_InnerLayer1.G1').decode())
    require(all(gnd.buffer(.01).covers(Point(x, y)) for x, y in actual_vias),
            'new local vias are outside the GND plane')

    summary = {
        'case': 'B05-C.2-power-bypass',
        'baseline': 'native-replay/' + base.name,
        'baselinePcbSha256': load(base / 'verification.json')['files']['PCB1.epcb2'],
        'candidatePcbSha256': sha256(PCB.read_bytes()).hexdigest(),
        'candidateGerberSha256': sha256((OUT / 'Gerber.zip').read_bytes()).hexdigest(),
        'components': verification['components'], 'models': verification['models'],
        'logicPins': verification['pins'], 'bomUnchanged': True,
        'erc': verification['erc'], 'strictDrc': verification['strictDrc'],
        'drcGroups': verification['groups'], 'lineDelta': {'removed': 4, 'added': 5},
        'viaDelta': {'removed': 0, 'added': 2, 'net': 'GND', 'coordinatesMm': actual_vias},
        'distancesMm': distances, 'C3_1_to_U4_2_mm': round(c3_u4, 3),
        'pasteViaOverlaps': len(paste_scan['hits']),
        'GND_inner_plane_area_mm2': electrical['inner_pour_area_mm2'][0],
        'hardwareTested': False,
    }
    save(OUT / 'power-bypass-result.json', summary)
    if publish:
        evidence = EVENT / 'evidence' / 'banyu-bench' / 'B05'
        evidence.mkdir(parents=True, exist_ok=True)
        save(evidence / 'power-bypass-result.json', summary)
    print('PASS:', json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    prepare()
    edit_and_reopen()
    finish(publish=True)
