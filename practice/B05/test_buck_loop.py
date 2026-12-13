"""Offline X1 buck checks using the checked-in trace fixture."""
from collections import defaultdict
import json
from pathlib import Path
import unittest

from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

from buck_loop import ADD, MOVES, NEW_VIAS, OLD_VIAS, REMOVE, validate
from critical_paths import measure


class BuckTest(unittest.TestCase):
    def setUp(self):
        board = json.loads(Path(__file__).with_name('revC.json').read_bytes())
        lines, vias = list(map(tuple, board['lines'])), list(map(tuple, board['vias']))
        for group, removed in ((lines, REMOVE), (vias, OLD_VIAS)):
            for row in removed:
                self.assertEqual(group.count(row), 1)
                group.remove(row)
        self.traces, self.holes = defaultdict(list), defaultdict(list)
        self.lines = lines + ADD
        for net, layer, x, y, a, b, _ in self.lines:
            self.traces[net, layer].append(LineString([(x, y), (a, b)]))
        for net, x, y in vias + NEW_VIAS:
            self.holes[net].append(Point(x, y))

    def test_supply_branches_and_width(self):
        pads = {name: ('SYS_5V', Point(xy)) for name, xy in
                [('U3.2', (17.75, 6.15)), ('U3.7', (17.75, 4.85)),
                 ('U4.2', (15.75, 9.25)), ('C3.1', (17.65, 10.45))]}
        for pin, expected_vias in [('U3.2', 0), ('U3.7', 2), ('C3.1', 0)]:
            route = measure('SYS_5V', pin, 'U4.2', pads, self.traces, self.holes, {})
            self.assertEqual(route['vias'], expected_vias)
            self.assertNotIn('loop', route)
            if pin == 'U3.2':
                self.assertLess(route['mm'], 4.5)
            if pin == 'C3.1':
                self.assertAlmostEqual(route['mm'], 2.397, places=3)
        top = self.traces['SYS_5V', 1]
        self.assertAlmostEqual(sum(s.length for s in top), unary_union(top).length)
        for layer, minimum in [(1, 3.), (2, 2.89)]:
            wide = [LineString([(x, y), (a, b)]) for n, l, x, y, a, b, w in self.lines
                    if n == 'SYS_5V' and l == layer and w >= .5]
            self.assertGreater(unary_union(wide).length, minimum)

    def test_feedback_and_output(self):
        self.assertEqual(MOVES, {'C4': [10.35, 6.65, 0], 'C5': [6.9, 9.2, 270]})
        sense = unary_union([LineString([(x, y), (a, b)]) for n, l, x, y, a, b, w in self.lines
                             if n == 'VCC_3V3' and l == 1 and w == .17 and x < 14 and y < 9])
        self.assertTrue(sense.covers(Point(13.85, 8.75)))
        self.assertTrue(sense.covers(Point(9.35, 6.65)))
        self.assertGreater(min(map(sense.distance, self.holes['VCC_3V3'])), 1.)
        output = unary_union([LineString([(x, y), (a, b)]) for n, l, x, y, a, b, w in ADD
                              if n == 'VCC_3V3' and w >= .50])
        for pin in [(9.35, 6.65), (6.9, 8.2), (8.6, 9.6), (8.15, 6.65), (6.9, 7.05)]:
            self.assertTrue(output.covers(Point(pin)))

    def test_new_copper_clearance(self):
        # C3.2 is the limiting pad at the diagonal, just outside the fan-out.
        c3_ground = box(16.97609, 7.74573, 18.32483, 9.15543)
        for net, side, x, y, a, b, width in self.lines:
            line = LineString([(x, y), (a, b)])
            if (net, side, x, y, a, b, width) in ADD:
                if side == 1:
                    self.assertGreaterEqual(line.distance(c3_ground) - width / 2, .16)
                for n, l, xx, yy, aa, bb, w in self.lines:
                    if l == side and net != n:
                        gap = line.distance(LineString([(xx, yy), (aa, bb)])) - (w + width) / 2
                        self.assertGreaterEqual(gap, .16, (net, n, x, y, xx, yy))
                for n, holes in self.holes.items():
                    if n != net:
                        self.assertGreaterEqual(min(map(line.distance, holes)) - width / 2 - .26, .16)
            for name, vx, vy in NEW_VIAS:
                if name != net:
                    self.assertGreaterEqual(line.distance(Point(vx, vy)) - width / 2 - .26, .16)

    def test_reject_missing_ground_and_sw_change(self):
        before = dict(feedOverlapMm=.45, vinMm=4.192, nearestVccViaToVosMm=0., c3Mm=2.397, swMm=2.195,
                      returns={'C3': {}, 'C4': dict(padToPgndMm=5.508), 'C5': dict(padToPgndMm=10.311)})
        after = dict(before, wideFeedMm=3.09, wideBridgeMm=2.9, feedOverlapMm=0, nearestVccViaToVosMm=1.2,
                     returns={'C3': {}, 'C4': dict(padToPgndMm=5.38, viaMm=1., innerGround=True, topPour=True),
                              'C5': dict(padToPgndMm=8.86, viaMm=1.06, innerGround=True, topPour=True)})
        validate(before, after)
        with self.assertRaises(ValueError):
            validate(before, dict(after, swMm=2.2))
        with self.assertRaises(ValueError):
            validate(before, dict(after, nearestVccViaToVosMm=0.))
        after['returns']['C5']['innerGround'] = False
        with self.assertRaises(ValueError):
            validate(before, after)
