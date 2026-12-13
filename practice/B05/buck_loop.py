"""X1 C.3 buck feed and output return, in millimetres from the upper left."""
from itertools import pairwise
from zipfile import ZipFile

from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from audit_c import fills
from board_check import copper
from critical_paths import rounded
from verify import active, require
from x1 import OUT, PCB, load


def path(net, width, *points):
    return [(net, 1, *a, *b, width) for a, b in pairwise(points)]


# The old U3.2 fan-out doubled back over the existing feed from U3.7.
# Keep its narrow pin escape, take the trunk from the via, and land on VIN.
REMOVE = [
    *path('SYS_5V', .30, (17.75, 6.15), (17.75, 6.6), (17.55, 6.8), (17.45, 6.8),
          (16.65, 7.6), (16.65, 8.2), (16.1, 8.75), (15.75, 8.75)),
    ('SYS_5V', 2, 17.75, 4.05, 17.75, 6.95, .30),
    *path('VCC_3V3', .55, (8.6, 9.6), (8.6, 7.25), (9.2, 6.65)),
    *path('VCC_3V3', .55, (8.6, 9.6), (7.55, 8.55), (7.55, 8.25)),
    *path('VCC_3V3', .17, (11.8, 5.25), (9.2, 5.25), (9.2, 6.65)),
    *path('VCC_3V3', .30, (9.2, 5.55), (9.2, 6.65)),
    *path('VCC_3V3', .30, (7.55, 7.15), (7.55, 8.25)),
]
ADD = [
    *path('SYS_5V', .50, (17.75, 6.95), (17.15, 6.95), (16.5, 7.6)),
    *path('SYS_5V', .55, (16.5, 7.6), (16.5, 8.85), (16.25, 9.1)),
    *path('SYS_5V', .38, (16.25, 9.1), (16.1, 9.25)),
    ('SYS_5V', 2, 17.75, 4.05, 17.75, 6.95, .50),
    *path('VCC_3V3', .65, (8.6, 9.6), (8.6, 7.4), (9.35, 6.65)),
    *path('VCC_3V3', .65, (8.6, 9.6), (7.2, 8.2), (6.9, 8.2)),
    # The VOS trace terminates on C4.1. Both load vias leave from separate traces.
    *path('VCC_3V3', .17, (11.8, 5.25), (9.35, 5.25), (9.35, 6.65)),
    *path('VCC_3V3', .50, (8.15, 6.65), (9.35, 6.65)),
    *path('VCC_3V3', .50, (6.9, 7.05), (6.9, 8.2)),
]
OLD_VIAS = [('VCC_3V3', 9.2, 5.55), ('VCC_3V3', 7.55, 7.15), ('GND', 5.55, 7.15)]
NEW_VIAS = [('VCC_3V3', 8.15, 6.65), ('VCC_3V3', 6.9, 7.05), ('GND', 7.25, 11.2)]
MOVES = {'C4': [10.35, 6.65, 0], 'C5': [6.9, 9.2, 270]}


def metrics(report):
    require(report['run'] == OUT.name, 'buck report belongs to another board')
    items = list(active(PCB, 'PCB'))
    vias, traces, _ = copper(load(OUT / 'verification.json'), items)
    parts = load(OUT / 'final.json')['all']
    pads = {f'{ref}.{n}': Point(x * .0254, -y * .0254) for ref, part in parts.items()
            for n, _, x, y, *_ in part['pads']}
    with ZipFile(OUT / 'Gerber.zip') as z:
        top = fills(z, 'TopLayer.GTL')
        ground = fills(z, 'InnerLayer1.G1')
    returns = {}
    for ref in ('C3', 'C4', 'C5'):
        pad = pads[ref + '.2']
        via = min(vias['GND'], key=pad.distance)
        returns[ref] = dict(padToPgndMm=report['ground_pad_to_pgnd_direct_mm'][ref],
                            viaMm=pad.distance(via), topPour=top.covers(LineString([pad, via])),
                            innerGround=ground.covers(via))
    lines = [(d['netName'], d['layerId'], round(d['width'] * .0254, 4),
              LineString([(d[p + 'X'] * .0254, -d[p + 'Y'] * .0254) for p in ('start', 'end')]))
             for k, d in items if k == 'LINE']
    supply = traces['SYS_5V', 1]
    sense = unary_union([line for net, layer, w, line in lines if net == 'VCC_3V3' and
                         layer == 1 and w == .17 and line.bounds[3] < 9 and line.bounds[2] < 14])
    require(not sense.is_empty and sense.distance(pads['U4.6']) < .005 and
            sense.distance(pads['C4.1']) < .005, 'VOS not at C4')
    paths = report['main_paths']
    return rounded(dict(
        wideFeedMm=sum(line.length for net, layer, w, line in lines
                       if net == 'SYS_5V' and layer == 1 and w >= .50),
        wideBridgeMm=sum(line.length for net, layer, w, line in lines
                         if net == 'SYS_5V' and layer == 2 and w >= .50),
        feedOverlapMm=sum(line.length for line in supply) - unary_union(supply).length,
        vinMm=paths['SYS_5V U3.2-U4.2']['mm'], c3Mm=paths['SYS_5V U4.2-C3.1']['mm'],
        swMm=paths['BUCK_SW U4.7-L1.1']['mm'], nearestVccViaToVosMm=min(map(sense.distance, vias['VCC_3V3'])),
        returns=returns))


def validate(before, after):
    require(before['feedOverlapMm'] > .4 and after['feedOverlapMm'] == 0 and
            after['wideFeedMm'] >= 3 and after['wideBridgeMm'] >= 2.89, 'SYS_5V trunk or overlap')
    require(after['vinMm'] <= before['vinMm'] + .3, 'SYS_5V detour')
    require(after['c3Mm'] == before['c3Mm'] and after['swMm'] == before['swMm'] and
            after['returns']['C3'] == before['returns']['C3'], 'input loop or SW changed')
    require(before['nearestVccViaToVosMm'] < .01 and after['nearestVccViaToVosMm'] >= 1,
            'VOS still passes through a load via')
    for ref, reduction in (('C4', .1), ('C5', 1.3)):
        old, new = before['returns'][ref], after['returns'][ref]
        require(new['padToPgndMm'] <= old['padToPgndMm'] - reduction, ref + ' PGND distance')
        require(new['viaMm'] <= 1.1 and new['innerGround'] and new['topPour'], ref + ' ground return')
