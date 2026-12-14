"""Read frozen X1 exports; emit a board-specific screening report on stdout."""
import json
from collections import Counter, defaultdict
from hashlib import sha256
from zipfile import ZipFile

from shapely.geometry import Point, LineString
from shapely.ops import unary_union

from x1 import OUT, PCB, PRJ, REV, REV_B, load
from audit_c import fills, inspect
from design import contract
from paste_via import scan
from simulation import bom as read_bom
from trace_angles import native_junctions
from verify import active, pins, require


def read_artifacts():
    require(REV_B, 'Set BANYU_X1_REV to B, B1 or C')
    base = load(OUT / 'verification.json')
    prev = load(OUT / 'electrical.json')
    for name, expected in base['files'].items():
        require(sha256(next(PRJ.rglob(name)).read_bytes()).hexdigest() == expected, name)
    require(prev['hash'] == sha256(PCB.read_bytes()).hexdigest(), 'PCB mismatch')
    require(prev['gerber'] == sha256((OUT / 'Gerber.zip').read_bytes()).hexdigest(), 'Gerber mismatch')
    for side in ('sch', 'pcb'):
        require(pins(OUT, contract(), side) == base['pins'], side)
    parts = load(OUT / 'final.json')['all']
    bom = read_bom(OUT)
    require(parts.keys() == bom.keys() == contract().keys(), 'component set')
    for ref, part in parts.items():
        require(part['code'] == bom[ref]['Supplier Part'], ref + ' part mismatch')
    pads = {r + '.' + pin: (net, Point(x*.0254, -y*.0254))
            for r, c in parts.items() for pin, net, x, y, *_ in c['pads']}
    items = active(PCB, 'PCB')
    return base, prev, bom, pads, items


def copper(base, items):
    vias = defaultdict(list)
    traces = defaultdict(list)
    widths = defaultdict(set)
    for k, d in items:
        if k == 'VIA':
            vias[d['netName']].append(Point(d['centerX']*.0254, -d['centerY']*.0254))
        if k == 'LINE':
            net = d['netName']
            xy = [(round(d[p+'X']*.0254, 5), round(-d[p+'Y']*.0254, 5))
                  for p in ('start', 'end')]
            traces[net, d['layerId']].append(LineString(xy))
            widths[net].add(round(d['width']*.0254, 4))
    require(sum(map(len, traces.values())) == base['tracks'], 'trace count')
    require(sum(map(len, vias.values())) == base['vias'], 'via count')
    return vias, traces, widths


def reference_planes():
    with ZipFile(OUT / 'Gerber.zip') as z:
        return {i: fills(z, f'InnerLayer{i}.G{i}') for i in (1, 2)}


def check():
    base, prev, bom, pads, items = read_artifacts()
    vias, traces, widths = copper(base, items)
    planes = reference_planes()
    with ZipFile(OUT / 'Gerber.zip') as z:
        ground = fills(z, 'TopLayer.GTL')

    # Pairing is specific to X1. Neither distance represents loop inductance.
    pairs = {1:'U3.6', 2:'U3.3', 3:'U4.2', 4:'L1.2', 5:'L1.2', 6:'U1.64',
             7:'U1.19', 8:'U1.32', 9:'U1.48', 10:'U1.13', 11:'U1.13',
             12:'U1.31', 13:'U1.47', 21:'U5.5', 22:'U5.8', 23:'U5.8',
             24:'U6.3', 25:'U1.64', 26:'U7.1', 27:'J3.4', 28:'J3.4',
             30:'U8.8', 35:'U9.3'}
    caps = {}
    for number, pin in pairs.items():
        ref = f'C{number}'
        net, pos = pads[ref + '.1']
        gnd, ret = pads[ref + '.2']
        require(net == pads[pin][0] and gnd == 'GND', ref + ' pad net')
        near = min(vias['GND'], key=ret.distance)
        caps[ref] = dict(pin=pin, value=bom[ref]['Value'], mpn=bom[ref]['Manufacturer Part'],
                         pad_mm=round(pos.distance(pads[pin][1]), 3),
                         nearest_gnd_via_mm=round(ret.distance(near), 3),
                         straight_in_top_pour=ground.covers(LineString([ret, near])))
    duplicates = Counter()
    gaps = Counter()
    for (net, layer), segments in traces.items():
        merged = unary_union(segments)
        extra = sum(s.length for s in segments) - merged.length
        if extra > .001:
            duplicates[net] += round(extra, 3)
        if layer in planes and net.startswith(('IMU_', 'SD_', 'USB_D', 'HSE_', 'LSE_')):
            own = unary_union([p.buffer(.65) for p in vias.get(net, [])])
            gaps[net] += merged.difference(planes[layer]).difference(own).length
    power = ('USB_5V', 'SYS_5V', 'EXT_5V', 'SD_VCC', 'VCC_3V3')
    return dict(rev=REV, pcb=prev['hash'], gerber=prev['gerber'], pin_count=base['pins'],
                caps=caps, via_count={n: len(v) for n, v in vias.items()},
                inner_lines={i: {n: len(q) for (n, l), q in traces.items() if l == i} for i in (15, 16)},
                inner_pours={d['layerId']: d['netName'] for k, d in items
                             if k == 'POUR' and d['layerId'] in (15, 16)},
                power_width_mm={n: sorted(widths[n]) for n in power},
                acute_junctions=native_junctions(items),
                duplicate_centerline_mm=dict(duplicates),
                outer_centerline_gap_mm={n: round(v, 3) for n, v in gaps.items()},
                paste_via=scan(OUT / 'Gerber.zip'), component_check=inspect(OUT, PCB))


if __name__ == '__main__':
    print(json.dumps(check(), ensure_ascii=False, indent=2))
