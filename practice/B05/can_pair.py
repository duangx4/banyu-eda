"""Fixed X1 CAN pair and switchable termination, in mm from the upper left."""
from itertools import pairwise
from math import sqrt

from x1 import PCB
from verify import active, require


def path(net, layer, *points):
    return [(net, layer, *a, *b, .14) for a, b in pairwise(points)]


REMOVE = [
    *path('CAN_H', 1, (2, 21.3), (3.3, 20), (5.15, 20)),
    *path('CAN_H', 1, (7.6, 18.35), (7.5, 18.35), (5.85, 20), (5.15, 20)),
    *path('CAN_L', 1, (2, 18.75), (.95, 19.8), (.95, 22.2), (1.1, 22.35), (2.85, 22.35), (4.5, 24)),
    *path('CAN_L', 1, (2, 18.75), (3.7, 17.05), (7.6, 17.05)),
    *path('TERM', 1, (2, 24), (2.75, 23.25), (3.05, 23.25)),
    *path('TERM', 2, (3.05, 23.25), (4.15, 22.15), (4.15, 19.5)),
    *path('TERM', 1, (4.15, 19.5), (5.15, 18.5)),
]
MOVES = {'R29': [4, 21.25, 270]}
ADD = [
    # R29.1 is on the H trunk. J5.2 is plated through and also feeds the switch.
    *path('CAN_H', 1, (7.6, 18.35), (7.1, 18.35), (6.75, 18), (6.5, 18)),
    *path('CAN_H', 1, (3.2, 21.3), (6.5, 18)),
    *path('CAN_H', 1, (3.2, 21.3), (2, 21.3)),
    *path('CAN_L', 1, (7.6, 17.05), (6.75, 17.05), (4.05, 19.75), (3, 19.75), (2, 18.75)),
    *path('CAN_L', 2, (2, 18.75), (2.4, 18.75), (4.9, 21.25)),
    *path('CAN_L', 1, (4.9, 21.25), (4.9, 23.6), (4.5, 24)),
    *path('TERM', 1, (4, 22), (2, 24)),
]
OLD_VIAS = [('TERM', 3.05, 23.25), ('TERM', 4.15, 19.5)]
NEW_VIAS = [('CAN_L', 4.9, 21.25)]


def top_lines():
    for kind, d in active(PCB, 'PCB'):
        if kind == 'LINE' and d['layerId'] == 1 and d['netName'] in ('CAN_H', 'CAN_L'):
            yield (d['netName'], 1, *(round(d[key] * (-.0254 if key.endswith('Y') else .0254), 5)
                                     for key in ('startX', 'startY', 'endX', 'endY', 'width')))


def corridor(lines):
    # Compare the actual 45-degree runs along the pair axis, not their X projection.
    diagonals = {'CAN_H': [], 'CAN_L': []}
    for net, layer, x, y, a, b, width in lines:
        if layer == 1 and net in diagonals and abs(x + y - a - b) < 1e-5:
            lo, hi = sorted(((x - y) / sqrt(2), (a - b) / sqrt(2)))
            diagonals[net].append((lo, hi, (x + y) / sqrt(2), width))
    spans = []
    for h0, h1, h, wh in diagonals['CAN_H']:
        for l0, l1, l, wl in diagonals['CAN_L']:
            start, end = max(h0, l0), min(h1, l1)
            if start < end and .45 <= h - l <= .55 and wh == wl == .14:
                spans.append((start, end, h - l))
    return max(((end - start, gap) for start, end, gap in spans), default=(0., None))


def metrics(report, lines=None):
    paths = report['main_paths']
    h, l, term = (paths[k] for k in ('CAN_H U9.7-J5.1', 'CAN_L U9.6-J5.2', 'TERM R29.2-SW3.1'))
    paired, spacing = corridor(top_lines() if lines is None else lines)
    return dict(mainMm=[h['mm'], l['mm']], skewMm=abs(h['mm'] - l['mm']),
                pairedDiagonalMm=paired, centerSpacingMm=spacing,
                mainVias=[h['vias'], l['vias']], mainGapsMm=[h['outer_gap_mm'], l['outer_gap_mm']],
                hStubMm=h['off_path_mm'], lSwitchMm=l['off_path_mm'], termMm=term['mm'],
                switchVias=h['off_path_vias'] + l['off_path_vias'] + term['vias'],
                termGapMm=term['outer_gap_mm'])


def validate(before, after):
    require(after['mainVias'] == [0, 0] and after['hStubMm'] < .001, 'CAN main path or R29 tap')
    require(after['skewMm'] < min(.05, before['skewMm']) and max(after['mainMm']) < 7.2, 'CAN lengths')
    require(after['pairedDiagonalMm'] >= 2.9 and .49 <= after['centerSpacingMm'] <= .50, 'CAN pair')
    require(after['switchVias'] == 1 and after['termMm'] < min(3, before['termMm']) and
            after['lSwitchMm'] < min(7, before['lSwitchMm']), 'CAN switch branches')
    require(after['termGapMm'] <= .001 and all(a <= b + .01 for a, b in
            zip(after['mainGapsMm'], before['mainGapsMm'], strict=True)), 'CAN reference gap increased')
