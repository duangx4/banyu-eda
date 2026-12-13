"""Offline CAN routing checks against the X1 Rev C trace fixture."""
from collections import Counter, defaultdict
from itertools import combinations
import json
from pathlib import Path
import unittest

from shapely.geometry import LineString, Point, box

import can_pair as can
from critical_paths import measure


def routes(lines, vias, r29):
    traces, holes = defaultdict(list), defaultdict(list)
    for net, layer, x, y, a, b, _ in lines:
        line = LineString([(x, y), (a, b)])
        # Native save merges the collinear sections through the R29 pad centre.
        if net == 'CAN_H' and line.distance(Point(r29[0])) < 1e-6 and r29[0] not in line.coords:
            line = LineString([(x, y), r29[0], (a, b)])
        traces[net, layer].append(line)
    for net, x, y in vias:
        holes[net].append(Point(x, y))
    pads = {'U9.7': ('CAN_H', Point(7.6, 18.35)), 'J5.1': ('CAN_H', Point(2, 21.3)),
            'U9.6': ('CAN_L', Point(7.6, 17.05)), 'J5.2': ('CAN_L', Point(2, 18.75)),
            'SW3.2': ('CAN_L', Point(4.5, 24)), 'SW3.1': ('TERM', Point(2, 24)),
            'R29.1': ('CAN_H', Point(r29[0])), 'R29.2': ('TERM', Point(r29[1]))}
    paths = {}
    for name in ('CAN_H U9.7-J5.1', 'CAN_L U9.6-J5.2', 'TERM R29.2-SW3.1',
                 'CAN_H U9.7-R29.1', 'CAN_L J5.2-SW3.2'):
        net, pins = name.split()
        paths[name] = measure(net, *pins.split('-'), pads, traces, holes, {})
    return paths


class CanPairTest(unittest.TestCase):
    def setUp(self):
        board = json.loads(Path(__file__).with_name('revC.json').read_bytes())
        nets = {'CAN_H', 'CAN_L', 'TERM'}
        lines = [tuple(row) for row in board['lines'] if row[0] in nets]
        vias = [tuple(row) for row in board['vias'] if row[0] in nets]
        self.assertEqual(Counter(lines), Counter(can.REMOVE))
        self.assertEqual(Counter(vias), Counter(can.OLD_VIAS))
        old = routes(lines, vias, [(5.15, 20), (5.15, 18.5)])
        x, y, angle = can.MOVES['R29']
        self.assertEqual(angle, 270)
        self.paths = routes(can.ADD, can.NEW_VIAS, [(x, y - .75), (x, y + .75)])
        self.before = can.metrics(dict(main_paths=old), lines)
        self.after = can.metrics(dict(main_paths=self.paths), can.ADD)

    def test_main_and_switch_topology(self):
        can.validate(self.before, self.after)
        self.assertAlmostEqual(self.after['skewMm'], .021, places=3)
        self.assertAlmostEqual(self.after['pairedDiagonalMm'], 2.970, places=3)
        self.assertAlmostEqual(self.after['centerSpacingMm'], .495, places=3)
        for name in ('CAN_H U9.7-J5.1', 'CAN_L U9.6-J5.2', 'TERM R29.2-SW3.1'):
            self.assertEqual(list(self.paths[name]['layers_mm']), [1])
            self.assertNotIn('loop', self.paths[name])
        branch = self.paths['CAN_L J5.2-SW3.2']
        self.assertEqual(branch['vias'], 1)
        self.assertAlmostEqual(branch['mm'], self.after['lSwitchMm'])
        self.assertAlmostEqual(branch['mm'], 6.851, places=3)
        self.assertAlmostEqual(self.after['termMm'], 2.828, places=3)

    def test_spacing_between_changed_copper_and_local_pads(self):
        objects = [(net, layer, LineString([(x, y), (a, b)]).buffer(w / 2))
                   for net, layer, x, y, a, b, w in can.ADD]
        objects += [(net, 0, Point(x, y).buffer(.26)) for net, x, y in can.NEW_VIAS]
        x, y, _ = can.MOVES['R29']
        # Outward-rounded R0603 and SW3 pad rectangles. Layer zero spans both sides.
        objects.extend([('CAN_H', 1, box(x - .44, y - 1.16, x + .44, y - .34)),
                        ('TERM', 1, box(x - .44, y + .34, x + .44, y + 1.16)),
                        ('CAN_H', 0, box(1.2, 20.48, 2.8, 22.1)),
                        ('CAN_L', 0, Point(2, 18.75).buffer(.81)),
                        ('TERM', 1, box(1.39, 22.74, 2.61, 25.26)),
                        ('CAN_L', 1, box(3.89, 22.74, 5.11, 25.26))])
        for (net, layer, a), (other, side, b) in combinations(objects, 2):
            if net != other and (not layer or not side or layer == side):
                self.assertGreaterEqual(a.distance(b), .25, (net, other))

    def test_fail_on_wrong_via_pairing_or_return_regression(self):
        for change in (dict(mainVias=[1, 0]), dict(pairedDiagonalMm=0), dict(centerSpacingMm=.7),
                       dict(lSwitchMm=8), dict(mainGapsMm=[0, .5]), dict(termGapMm=.4)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                can.validate(self.before, {**self.after, **change})
