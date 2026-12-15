"""Independent measurements for X1 C.7. Native layer 2 is bottom, 16 is L3."""
from collections import Counter
import json
from zipfile import ZipFile

from shapely.geometry import Point
from shapely.ops import unary_union

from audit_c import fills, SPI
from board_check import bypass_pairs, copper, read_artifacts
from critical_eco import MODULES
from critical_paths import report, rounded
from package_rules import via_intrusions, window, within_limits
from sdio import metrics as sdio_metrics
from verify import active, require
from x1 import NAME, OUT, load


# C.7 replay envelope for the two observed edge shifts, not a board design rule.
EDGE_SHIFTS = {('UART_TX', 2): .001768, ('USER_N', 2): .001576}
GERBER_UNIT = .00001


def outer_gaps(folder):
    items = active(folder / NAME / 'pcb/PCB1.epcb2', 'PCB')
    vias, tracks, _ = copper(load(folder / 'verification.json'), items)
    pours = sorted((d['layerId'], d['netName']) for k, d in items if k == 'POUR')
    require(pours == [(1, 'GND'), (2, 'GND'), (15, 'GND'), (16, 'VCC_3V3')], 'reference assignment')
    with ZipFile(folder / 'Gerber.zip') as z:
        planes = {i: fills(z, f'InnerLayer{i}.G{i}') for i in (1, 2)}
    require(all(not plane.is_empty for plane in planes.values()), 'empty reference layer')
    return centre_gaps(tracks, vias, planes, .65)


def centre_gaps(tracks, vias, planes, escape_mm):
    gaps = {}
    for (net, layer), lines in tracks.items():
        if layer in planes:
            own = unary_union([p.buffer(escape_mm) for p in vias.get(net, [])])
            gaps[net, layer] = unary_union(lines).difference(planes[layer]).difference(own)
    return gaps


def compare_gaps(old, new, *, excluded=('ADC_B', 'SD_D3'), shifts=EDGE_SHIFTS):
    def adjacent(gaps):
        return {k for k in gaps if k[0] not in excluded}

    keys = adjacent(old)
    require(keys == adjacent(new) and keys, 'missing or extra adjacent trace')
    changes = []
    for net, layer in sorted(keys):
        a, b = old[net, layer], new[net, layer]
        # Compare positions as well as totals. Buffer by one Gerber coordinate unit
        # so floating-point noding does not misclassify a collinear diagonal.
        exposed = b.difference(a.buffer(GERBER_UNIT)).length
        if abs(a.length - b.length) > GERBER_UNIT or exposed > GERBER_UNIT:
            changes.append(dict(net=net, layer=layer, beforeMm=round(a.length, 6),
                                afterMm=round(b.length, 6), newPortionMm=round(exposed, 6)))
        require(b.length <= a.length + GERBER_UNIT, f'{net} layer {layer} reference gap increased')
        require(exposed <= shifts.get((net, layer), 0.) + GERBER_UNIT,
                f'{net} layer {layer} new gap needs review')
    return dict(comparedNetLayers=len(keys), changed=changes)


def packages(pads, items, vias):
    parts = load(OUT / 'board.json')
    with ZipFile(OUT / 'Gerber.zip') as z:
        top, inner = fills(z, 'TopLayer.GTL'), fills(z, 'InnerLayer1.G1')
    rows = bypass_pairs(pads, vias['GND'], top, inner)
    for ref, limit in [('C1', 2.5), ('C2', 1.6)]:
        require(within_limits(rows[ref], limit, 1.0), ref + ' bypass regression')
    require(all(row['on_plane'] for row in rows.values()), 'return via missing L2 ground')
    caps = Counter(parts[ref]['footprint'] for ref in rows)
    require(caps == {'C0603': 19, 'C0805': 4}, 'unexpected X1 capacitor footprints')
    # Only U5 has the hard no-via rule. The two crystal body projections are diagnostic.
    zones = {'U5': ('LGA-14_L3.0-W2.5-P0.50-TL', 3, 2.5),
             'Y1': ('CRYSTAL-SMD_4P-L3.2-W2.5-BL', 3.2, 2.5),
             'Y2': ('CRYSTAL-SMD_L3.2-W1.5-1', 3.2, 1.5)}
    holes = [(d['netName'], Point(d['centerX']*.0254, -d['centerY']*.0254), d['viaDiameter']*.0127)
             for kind, d in items if kind == 'VIA']
    rings = {}
    for ref, (footprint, w, h) in zones.items():
        zone = window(parts[ref], footprint, (-w/2, -h/2, w/2, h/2))
        rings[ref] = sorted(net for net, _ in via_intrusions(zone, holes))
    require(not rings['U5'], 'via ring enters IMU package')
    return dict(capacitors=dict(caps), pairs=rounded(rows), viaRingsInsideProjection=rings,
                straightReturnReview=[r for r, v in rows.items() if not v['straight']],
                imuDegrees=parts['U5']['a'], spiVias={net: len(vias[net]) for net in SPI})


def snapshot():
    base, electrical, _, pads, items = read_artifacts()
    vias, traces, _ = copper(base, items)
    paths = report()
    checks = {op: rounded(module.metrics(paths)) for op, module in MODULES.items()}
    checks['sdio'] = rounded(sdio_metrics(paths))
    adc = {layer: unary_union(lines).length for (n, layer), lines in traces.items() if n == 'ADC_B'}
    d3 = paths['main_paths']['SD_D3 U1.52-J3.2']
    usb = {net: electrical['nets'][net]['over_void_mm2'] for net in ('USB_DP', 'USB_DM')}
    require(not any(usb.values()), 'USB reference copper')
    return dict(critical=checks, packages=packages(pads, items, vias), usbVoidsMm2=usb,
                adc=rounded(dict(totalMm=sum(adc.values()), l3Mm=adc.get(16, 0.), vias=len(vias['ADC_B']))),
                d3=rounded(dict(mainMm=d3['mm'], branchMm=d3['off_path_mm'], mainGapMm=d3['outer_gap_mm'])))


if __name__ == '__main__':
    print(json.dumps(snapshot(), ensure_ascii=False))
