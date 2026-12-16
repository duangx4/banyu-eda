"""Read-only measurements for pinned native boards. Coordinates in mm, Y down."""
from collections import Counter
from hashlib import sha256
import json
import sys
from zipfile import ZipFile

from x1 import NAME, OUT, load
from audit_c import fills
from board_check import copper
from c7_audit import centre_gaps
from ground_audit import width_gaps
from mask_audit import SIDES, clearances
from paste_via import holes, mask_openings, openings
from rev_c11 import PARTS_HASH, PLAN, baseline
from revision import frozen_review
from trace_angles import classify_bends, native_junctions
from verify import active, require


def frozen(board):
    if board == 'C.10':
        return baseline(), NAME
    if board == 'C.11':
        return frozen_review('X1-C-11-power-*/BanyuX1-RevC.11.zip', 'power-bends-result.json',
            '8585e788657631949f265713994bc7de217f1398c625b741ea4bad6c4a3d21ae',
            '26178d16100ee44e3b76159bfb00bb288cb9441df9ebb939209cca9d75d24ff0',
            parts_hash=PARTS_HASH), NAME
    require(board == '555-B', 'unknown board')
    folder = OUT.parent / '555-RevB-unpacked'
    for name, expected in {
        'Banyu555/pcb/PCB1.epcb2': '5c05121f2056b653fedfb19373c6a01a3562e5d30efdef875576e9e769878c97',
        'Gerber.zip': '1203605d1cbd72b66b2b15b1b7316af9a0d7e666e12ae2cb34d3f69ae041dac9',
        'verification.json': 'e4cee14c095ec8a0846d096062861f33228145d5726e2c288b7431b99fe019d7',
    }.items():
        require(sha256((folder / name).read_bytes()).hexdigest() == expected, 'changed ' + name)
    return folder, 'Banyu555'


def mask_report(items, archive, paste):
    nets, radii = {}, {}
    for kind, d in items:
        if kind != 'VIA':
            continue
        xy = round(d['centerX']*.0254, 5), round(-d['centerY']*.0254, 5)
        drill, ring = (round(d[key]*.0254, 5)/2 for key in ('holeDiameter', 'viaDiameter'))
        require(xy not in nets and 0 < drill < ring, 'ambiguous via')
        nets[xy], radii[xy] = d['netName'], (drill, ring)
    exported = Counter((p.x, p.y, diameter) for p, diameter in holes(archive.read('Drill_PTH_Through_Via.DRL').decode()))
    require(exported == Counter((*xy, d*2) for xy, (d, _) in radii.items()), 'drill data')
    masks = {side: list(mask_openings(archive.read(file).decode())) for side, file in SIDES.items()}
    rows = clearances(nets, masks, paste, radii=radii)
    sides = {}
    for side in SIDES:
        xy = min(rows, key=lambda p: rows[p][side]['ringMm'])
        sides[side] = dict(net=nets[xy], xy_mm=xy, minRingMm=rows[xy][side]['ringMm'],
                           overlaps=sum(row[side]['ringMm'] <= 0 for row in rows.values()))
    return dict(vias=len(rows), sides=sides, pasteHits=sum(row['drillToPasteMm'] <= 0 for row in rows.values()))


def reference_report(items, check, archive, escape_mm):
    pours = sorted((d['layerId'], d['netName']) for k, d in items if k == 'POUR')
    require(pours == [(1, 'GND'), (2, 'GND'), (15, 'GND'), (16, 'VCC_3V3')], 'unsupported reference stack')
    planes = {i: fills(archive, f'InnerLayer{i}.G{i}') for i in (1, 2)}
    require(all(not plane.is_empty for plane in planes.values()), 'empty reference layer')
    vias, tracks, _ = copper(check, items)
    lines = centre_gaps(tracks, vias, planes, escape_mm)
    areas = width_gaps(items, vias, planes, escape_mm)
    require(lines and lines.keys() == areas.keys(), 'incomplete reference projection')
    return [dict(net=n, layer=l, gapMm=round(lines[n, l].length, 6), gapMm2=round(areas[n, l].area, 8))
            for n, l in sorted(lines)]


def scan(folder, name, tools, scope):
    pcb, gerber = folder / name / 'pcb/PCB1.epcb2', folder / 'Gerber.zip'
    check = load(folder / 'verification.json')
    items = active(pcb, 'PCB')
    require(sum(k == 'LINE' for k, _ in items) == check['tracks'] > 0, 'missing native lines')
    result = dict(pcbSha256=sha256(pcb.read_bytes()).hexdigest(), gerberSha256=sha256(gerber.read_bytes()).hexdigest())
    with ZipFile(gerber) as archive:
        if {'angles', 'mask'} & set(tools):
            paste = [s for _, s in openings(archive.read('Gerber_TopPasteMaskLayer.GTP').decode())]
            require(paste and 'Gerber_BottomPasteMaskLayer.GBP' not in archive.namelist(), 'top paste only')
        if 'angles' in tools:
            power = {'USB_5V', 'VCC_3V3', 'SYS_5V', 'SD_VCC', 'EXT_5V', 'VDDA', 'VBAT'} if name == NAME else {
                'USB_5V', 'BAT_POS', 'BAT_CHG', 'VCC_RUN'}
            nets = power if scope == 'power' else None
            excluded, hits = classify_bends(items, {1: paste}, nets)
            acute = [h for h in native_junctions(items) if nets is None or h['net'] in nets]
            result['angles'] = dict(excluded=excluded, right=hits, acute=acute)
        if 'reference' in tools:
            require(name == NAME, 'no inner reference planes')
            result['reference'] = reference_report(items, check, archive, .65)
        if 'mask' in tools:
            result['mask'] = mask_report(items, archive, paste)
    return result


def measure(board, tools, scope):
    if tools == ['layout'] and scope == 'layout':
        folder, name = frozen(board)
        pcb = folder / name / 'pcb/PCB1.epcb2'
        return dict(path=str(pcb), pcbSha256=sha256(pcb.read_bytes()).hexdigest())
    require(__debug__ and scope in ('all', 'power') and tools and set(tools) <= {'angles', 'reference', 'mask'},
            'invalid measurement request')
    folder, name = frozen(board)
    result = scan(folder, name, tools, scope)
    require(frozen(board) == (folder, name), 'baseline changed')
    if board == 'C.10' and 'angles' in tools and result['angles']['right']:
        result['recipe'] = PLAN
    return result


if __name__ == '__main__':
    print(json.dumps(measure(**json.load(sys.stdin)), allow_nan=False))
