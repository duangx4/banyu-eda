"""Public geometry checks for the C.11 power changes."""
import unittest

from shapely.geometry import LineString, Point

from buck_loop import path
from power_bend_audit import check_sense, check_tee, validate
from rev_c11 import PLAN, TEE, USB, VOS, check_angles


def native(lines):
    return [('LINE', dict(netName=n, layerId=l, startX=x/.0254, startY=-y/.0254,
                          endX=u/.0254, endY=-v/.0254, width=w/.0254)) for n, l, x, y, u, v, w in lines]


class PowerBendsTest(unittest.TestCase):
    def test_only_target_corners_disappear(self):
        fixed = path(USB, .30, (18.25, 4.85), (18.25, 4.4), (18.45, 4.2))
        fixed += path(VOS, .65, (8.6, 7.4), (9.35, 6.65)) + path(VOS, .5, (8.15, 6.65), (9.35, 6.65))
        old, new = [native(fixed + PLAN[k]) for k in ('remove', 'add')]
        result = check_angles(old, new)
        self.assertEqual(len(result['removedCorners']), 4)
        self.assertEqual(result['removedAcute']['xy_mm'], [18.25, 4.4])
        self.assertEqual(result['acutePairs'], 1)
        with self.assertRaisesRegex(ValueError, 'right-angle'):
            check_angles(old, new + native(path(USB, .30, (0, 0), (0, 1), (1, 1))))

    def test_tee_requires_three_matching_arms(self):
        lines = [(n, w, LineString([(u, v), (x, y)])) for n, _, x, y, u, v, w in PLAN['add']]
        check_tee(lines)
        with self.assertRaisesRegex(ValueError, 'tee arms'):
            check_tee(lines[:2] + lines[3:])
        with self.assertRaisesRegex(ValueError, 'width'):
            check_tee(lines + [(USB, .16, LineString([TEE, (19.05, 4.4)]))])

    def test_sense_requires_both_pad_endpoints_and_continuity(self):
        pads = {'U4.6': (VOS, Point(0, 0)), 'C4.1': (VOS, Point(2, 1))}
        a, b = LineString([(0, 0), (1, 0)]), LineString([(1, 0), (2, 1)])
        self.assertAlmostEqual(check_sense([a, b], pads).length, 1 + 2**.5)
        with self.assertRaisesRegex(ValueError, 'broken'):
            check_sense([a, LineString([(1.01, .01), (2, 1)])], pads)
        with self.assertRaisesRegex(ValueError, 'endpoint'):
            check_sense([a, b], dict(pads, **{'C4.1': ('GND', Point(2, 1))}))

    def test_entry_and_whole_trace_have_separate_clearance_checks(self):
        before = dict(bypassMm=3.1, senseMm=8.55, bypassGapMm=.713, senseGapMm2=0,
                      groundPadGapMm=.2468, entryPadGapMm=.64, extRingGapMm=.16, switchGapMm=.225)
        after = dict(before, bypassMm=2.94, senseMm=7.73, entryPadGapMm=.355, extRingGapMm=.208)
        validate(before, after)
        for field, value in [('entryPadGapMm', .29999), ('groundPadGapMm', .24679), ('switchGapMm', .22499),
                             ('extRingGapMm', .15999), ('senseGapMm2', .0001), ('bypassMm', 3.1)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate(before, {**after, field: value})
