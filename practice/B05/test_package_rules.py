import unittest
from unittest.mock import patch

import numpy as np
from shapely.geometry import Point, Polygon, box

from clearance import inspect
from package_rules import bypass, via_intrusions, window, within_limits


class PackageRulesTest(unittest.TestCase):
    def setUp(self):
        self.pads = {'C.1': ('VCC', Point(0, 1)), 'C.2': ('GND', Point(0, 0)),
                     'U.6': ('VCC', Point(2.5, 1))}
        self.top = box(0, 0, 3, 2)
        self.inner = box(-1, -1, 3, 1)
        self.holes = [Point(2, 0), Point(1, 0)]

    def pair(self):
        return bypass(self.pads, 'C.1', 'C.2', 'U.6', self.holes, self.top, self.inner)

    def test_copper_boundary_and_exact_limits(self):
        result = self.pair()
        self.assertEqual(result, dict(feed=2.5, via=1., straight=True, on_plane=True))
        self.assertTrue(within_limits(result, 2.5, 1))
        self.assertFalse(within_limits(result, 2.49999, 1))
        self.assertFalse(within_limits(result, 2.5, .99999))
        for value in (float('nan'), float('inf'), 0, -1):
            with self.assertRaises(ValueError):
                within_limits(result, value, 1)

    def test_swapped_pads_and_wrong_rail(self):
        self.pads['C.1'], self.pads['C.2'] = self.pads['C.2'], self.pads['C.1']
        with self.assertRaisesRegex(ValueError, 'pad net'):
            self.pair()
        self.pads['C.1'], self.pads['C.2'] = ('VBAT', Point(0, 1)), self.pads['C.1']
        with self.assertRaisesRegex(ValueError, 'pad net'):
            self.pair()

    def test_missing_copper_or_holes_is_not_a_pass(self):
        for attr, value in [('inner', Polygon()), ('top', None), ('holes', [])]:
            with self.subTest(attr=attr), patch.object(self, attr, value), self.assertRaises(ValueError):
                self.pair()

    def test_cutout_between_endpoints_and_missing_plane_at_via(self):
        self.top = self.top.difference(box(.4, -.5, .6, .5))
        self.assertFalse(self.pair()['straight'])
        self.inner = self.inner.difference(Point(1, 0).buffer(.2))
        self.assertFalse(self.pair()['on_plane'])
        self.assertFalse(within_limits(self.pair(), 2.5, 1))

    def test_coincident_via_and_equal_distance_tie(self):
        self.holes = [Point(0, 0)]
        self.assertTrue(self.pair()['straight'])
        self.holes = [Point(1, 0), Point(-1, 0)]
        result = self.pair()
        self.holes.reverse()
        self.assertEqual(self.pair(), result)

    def test_off_centre_window_rotates_about_native_origin(self):
        part = dict(footprint='X', x=100, y=-200, a=90)
        bounds = (0, 0, 2, 1)
        self.assertTrue(window(part, 'X', bounds).equals_exact(box(2.54, 3.08, 3.54, 5.08),
                                                            1e-9, normalize=True))
        for wrong in (dict(part, a=45), dict(part, footprint='Y')):
            with self.assertRaises(ValueError):
                window(wrong, 'X', bounds)

    def test_ring_enters_window_even_when_centre_is_outside(self):
        holes = [('GND', Point(1.255, 0), .26), ('VCC', Point(1.25, 0), .25)]
        self.assertEqual(via_intrusions(box(-1, -1, 1, 1), holes), [('GND', Point(1.255, 0))])

    def test_gap_below_limit_must_not_round_to_pass(self):
        for gap, expected in [(.24996, True), (.25, False)]:
            meshes = {'A': np.array([[[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]]])}
            meshes['B'] = meshes['A'] + [1 + gap, 0, 0]
            shapes = {key: Polygon(mesh[0, :, :2]) for key, mesh in meshes.items()}
            with patch('clearance.bodies', return_value=(shapes, meshes)), patch('builtins.print'):
                result = inspect(None)
            self.assertEqual(result['near'][0][2], .25)
            self.assertEqual(bool(result['belowQuarterMm']), expected)
