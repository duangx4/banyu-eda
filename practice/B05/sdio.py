"""Fixed C.2 SDIO edit, millimetres from the upper left. No general routing input."""
from collections import Counter
from itertools import pairwise
import json

from c22 import geometry, drills, paste_shapes
from critical_paths import report, rounded
from paste_via import scan
from release import checks
from revb import accept
from simulation import bom
from verify import require
from x1 import NAME, OUT, PCB, REV_C, action, load, save


def path(net, layer, *points):
    return [(net, layer, *a, *b, .16 if net == 'SD_CK' else .14) for a, b in pairwise(points)]


REMOVE = [
    *path('SD_CK', 2, (28.8, 15.25), (42.1, 15.25), (43.55, 13.8)),
    *path('SD_CK', 1, (43.55, 13.8), (43.55, 16.7)),
    *path('SD_D0', 2, (29.75, 17.65), (34.1, 17.65), (34.95, 16.8), (37.2, 16.8),
          (38.35, 17.95), (39.35, 17.95)),
    *path('SD_D0', 1, (40.35, 18.8), (40.7, 19.15), (41.2, 19.15)),
    *path('SD_D0', 2, (41.2, 19.15), (42.65, 17.7), (43.05, 17.7)),
    *path('SD_D0', 1, (43.05, 17.7), (43.2, 17.55), (45.1, 17.55), (45.25, 17.4),
          (45.25, 17.2), (45.75, 16.7)),
    *path('SD_D2', 2, (26.6, 18.7), (37.5, 18.7)),
    *path('SD_D3', 2, (34, 14.9), (34.55, 14.35), (34.85, 14.35), (34.35, 14.85),
          (33.65, 14.85), (32.95, 14.15), (31.6, 14.15)),
]
ADD = [
    *path('SD_CK', 2, (28.8, 15.25), (41, 15.25), (42, 14.25)),
    *path('SD_CK', 1, (42, 14.25), (43.55, 15.8), (43.55, 16.7)),
    # R17 stays on a short stub at the existing (39.35, 17.95) via.
    *path('SD_D0', 2, (29.75, 17.65), (34.2, 17.65), (35.05, 16.8), (37.95, 16.8),
          (39.1, 17.95), (39.35, 17.95), (39.65, 17.95), (41, 16.6), (41, 16.05),
          (43.25, 13.8), (43.55, 13.8)),
    *path('SD_D0', 1, (43.55, 13.8), (44.35, 14.6), (45.15, 14.6), (45.75, 15.2), (45.75, 16.7)),
    *path('SD_D2', 2, (26.6, 18.7), (27.15, 18.7), (27.6, 18.25), (27.6, 17.45),
          (27.9, 17.15), (28.3, 17.15), (28.6, 17.45), (28.6, 18.1), (29.05, 18.55),
          (29.7, 18.55), (30.15, 18.1), (32.7, 18.1), (33.3, 18.7), (37.5, 18.7)),
    *path('SD_D3', 2, (34, 14.9), (34.30, 14.9), (34.85, 14.35)),
    # Drop R20's existing via straight onto the horizontal D3 trunk.
    *path('SD_D3', 2, (31.6, 14.15), (31.6, 14.9)),
]
OLD_VIAS = [('SD_CK', 43.55, 13.8), ('SD_D0', 41.2, 19.15), ('SD_D0', 43.05, 17.7)]
NEW_VIAS = [('SD_CK', 42, 14.25), ('SD_D0', 43.55, 13.8)]


def edit():
    require(REV_C and OUT.name.startswith('X1-C-3-sdio-'), 'new C.3 copy required')
    result = action('routeSDIO', copyOnly=True, remove=REMOVE, add=ADD, oldVias=OLD_VIAS, newVias=NEW_VIAS)
    require(result['errors'] == [], 'SDIO strict DRC failed')
    for stage in ('check', 'final', 'board', 'model'):
        action(stage)


def check_delta(diff, expected_lines, expected_vias, *, line_signature=Counter):
    def mm(x):
        return round(x * .0254, 5)

    lines, vias = [], []
    for kind, raw in diff.elements():
        d = json.loads(raw)
        if kind == 'LINE':
            lines.append((d['netName'], d['layerId'], mm(d['startX']), -mm(d['startY']),
                          mm(d['endX']), -mm(d['endY']), mm(d['width'])))
        elif kind == 'VIA':
            require(mm(d['holeDiameter']) == .30 and mm(d['viaDiameter']) == .52, 'via dimensions')
            vias.append((d['netName'], mm(d['centerX']), -mm(d['centerY'])))
        else:
            raise ValueError('unexpected change: ' + kind)
    require(line_signature(lines) == line_signature(expected_lines), 'saved line delta')
    require(Counter(vias) == Counter(expected_vias), 'saved via delta')
    return len(lines)


def metrics(r):
    names = ['SD_CLK', 'SD_CK', 'SD_CMD', 'SD_D0', 'SD_D1', 'SD_D2', 'SD_D3']
    paths = {k.split()[0]: v for k, v in r['main_paths'].items() if k.split()[0] in names}
    return dict(clockMm=r['sdio']['clock_mm'], deltaMm=r['sdio']['delta_mm'],
                outliers=r['sdio']['at_least_10mm'], dataVias=[paths[n]['vias'] for n in names[3:]],
                dataMm=[paths[n]['mm'] for n in names[3:]], d3Loop='loop' in paths['SD_D3'],
                gapsMm={n: paths[n]['outer_gap_mm'] for n in names}, totalVias=r['vias'])


def finish(base, before):
    checks()
    accept()
    require(load(base / 'final.json')['all'] == load(OUT / 'final.json')['all'], 'component diff')
    require(bom(base) == bom(OUT), 'BOM diff')
    old, new = geometry(base / NAME / 'pcb/PCB1.epcb2'), geometry(PCB)
    check_delta(old - new, REMOVE, OLD_VIAS)
    check_delta(new - old, ADD, NEW_VIAS)
    prev, now = drills(base), drills(OUT)
    require(prev - now == {(41.2, 19.15, .30): 1, (43.05, 17.7, .30): 1} and
            now - prev == {(42, 14.25, .30): 1}, 'unexpected drill changes')
    require(paste_shapes(base) == paste_shapes(OUT) and not scan(OUT / 'Gerber.zip')['hits'], 'paste')
    after = metrics(report())
    result = rounded(dict(before=before, after=after, removedLines=len(REMOVE), addedLines=len(ADD),
                          pasteViaOverlaps=0, hardwareTested=False))
    save(OUT / 'sdio-result.json', result)
    require(before['d3Loop'] and not after['d3Loop'] and after['totalVias'] == before['totalVias'] - 1,
            'loop or drill count')
    require(not after['outliers'] and after['dataVias'] == [2] * 4 and after['clockMm'] < before['clockMm'],
            'SDIO length or via screen')
    for name, gap in after['gapsMm'].items():
        require(gap <= before['gapsMm'][name] + .001, name + ' reference gap increased')
