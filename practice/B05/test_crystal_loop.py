"""Offline replay of the HSE edit on the Rev C copper fixture."""
from collections import defaultdict
from copy import deepcopy
import json
from pathlib import Path
import unittest

from shapely.geometry import LineString, Point, box

from critical_paths import measure
from crystal_loop import ADD, MOVES, NEW_VIAS, OLD_VIAS, REMOVE, validate


class CrystalLoopTest(unittest.TestCase):
    def setUp(self):
        data = json.loads(Path(__file__).with_name('revC.json').read_bytes())
        lines, holes = list(map(tuple, data['lines'])), list(map(tuple, data['vias']))
        for entries, removed in ((lines, REMOVE), (holes, OLD_VIAS)):
            for row in removed:
                self.assertEqual(entries.count(row), 1)
                entries.remove(row)
        self.lines = lines + ADD
        self.vias = holes + NEW_VIAS

    def test_no_signal_via_or_new_stub(self):
        traces, vias = defaultdict(list), defaultdict(list)
        for net, layer, x, y, a, b, width in self.lines:
            traces[net, layer].append(LineString([(x, y), (a, b)]))
        for net, x, y in self.vias:
            vias[net].append(Point(x, y))
        x, y, angle = MOVES['C15']
        self.assertEqual(angle, 270)
        pads = {'U1.6': ('HSE_OUT', Point(26.75, 28.2)), 'Y1.3': ('HSE_OUT', Point(28.75, 30.85)),
                'C15.1': ('HSE_OUT', Point(x, y - .7))}
        branch = measure('HSE_OUT', 'Y1.3', 'C15.1', pads, traces, vias, {})
        self.assertAlmostEqual(branch['mm'], 2.830, places=3)
        self.assertAlmostEqual(branch['mm'], branch['fixed_ends_min_mm'])
        self.assertAlmostEqual(branch['off_path_mm'], 3.508, places=3)
        self.assertEqual((branch['vias'], branch['off_path_vias']), (0, 0))
        self.assertNotIn('loop', branch)

    def test_pad_trace_and_drill_clearances(self):
        # Top-layer lands beside the new diagonal, from the Rev C.3 footprint export.
        y1 = box(28.05, 31.95, 29.45, 33.15)
        c10 = box(29.9, 30.9, 30.8, 31.7)
        x, y, _ = MOVES['C15']
        cap = box(x - .45, y - 1.1, x + .45, y - .3)
        gnd = box(x - .45, y + .3, x + .45, y + 1.1)
        self.assertGreaterEqual(y1.distance(cap), .24)
        for net, layer, x, y, a, b, width in ADD:
            line = LineString([(x, y), (a, b)])
            for pad in (y1, c10, gnd):
                self.assertGreater(line.distance(pad) - width / 2, .16)
            for other, i, j in self.vias:
                if other != net:
                    self.assertGreater(line.distance(Point(i, j)) - width / 2 - .26, .16)
        for net, x, y in NEW_VIAS:
            hole = Point(x, y)
            for pad in (cap, gnd, y1, c10):
                self.assertGreaterEqual(hole.distance(pad) - .15, .249)
            for other, _, i, j, u, v, width in self.lines:
                if other != net:
                    self.assertGreater(hole.distance(LineString([(i, j), (u, v)])) - .26 - width / 2, .16)

    def test_reject_gap_longer_path_and_broken_ground(self):
        before = dict(lengthMm=dict(C14=2.069, C15=5.67, **{'in': 5.042, 'out': 3.508}),
                      returns={'C15': dict(distanceMm=.899), 'Y1': dict(distanceMm=1.159)})
        after = deepcopy(before)
        after.update(topOnly=True, gapMm=dict(C15=0))
        after['lengthMm']['C15'] = 2.830
        for ref, (_, x, y), gap in zip(('Y1', 'C15'), NEW_VIAS, (1.05, .85)):
            after['returns'][ref].update(viaMm=[x, y], distanceMm=gap, onGroundPlane=True, topContinuous=True)
        validate(before, after)
        for field, value in (('gapMm', {'C15': .01}), ('lengthMm', before['lengthMm']), ('topOnly', False)):
            with self.assertRaises(ValueError):
                validate(before, {**after, field: value})
        for field in ('topContinuous', 'onGroundPlane', 'viaMm'):
            broken = deepcopy(after)
            broken['returns']['Y1'][field] = False
            with self.assertRaises(ValueError):
                validate(before, broken)
