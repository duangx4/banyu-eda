"""Public geometry fixtures for the X1 C.8 ground and clock checks."""
import unittest

from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

from c7_audit import compare_gaps
from ground_audit import (compare_areas, crystal_clearance, opening_clearances,
                          validate, width_gaps)
from package_rules import ground_path
from paste_via import mask_openings
from rev_c8 import PLAN
from trace_angles import acute_junctions


class GroundAuditTest(unittest.TestCase):
    def test_return_detour_is_distinct_from_separate_copper(self):
        whole = box(-1, -1, 3, 1)
        for height, same in [(.5, True), (1.1, False)]:
            top = whole.difference(box(.5, -height, 1.5, height))
            path = ground_path(Point(0, 0), [Point(2, 0)], top, whole)
            self.assertFalse(path['straight'])
            self.assertEqual(path['gap'], 1.)
            self.assertEqual(path['same_region'], same)

    def test_assembly_shift_makes_nominal_pass_fail(self):
        part = dict(footprint='CRYSTAL-SMD_L3.2-W1.5-1', x=0, y=0, a=90)
        rings = [(Point(1.15, 0), .26)]
        self.assertGreater(crystal_clearance(part, rings, .075), 0)
        self.assertLess(crystal_clearance(part, rings, .175), 0)

    def test_top_trace_edges_can_fail_with_a_covered_centre(self):
        plane = box(-1, -1, 3, 1)
        trace = dict(netName='X', layerId=1, width=.14/.0254, startX=0, startY=0, endX=2/.0254, endY=0)
        def gaps(p, vias):
            return width_gaps([('LINE', trace)], vias, {1: p})
        clipped = plane.difference(box(.4, .05, .6, .1))
        self.assertTrue(clipped.covers(LineString([(0, 0), (2, 0)])))
        old, new = gaps(plane, {}), gaps(clipped, {'Y': [Point(.5, 0)]})
        with self.assertRaisesRegex(ValueError, 'newly uncovered'):
            compare_areas(old, new)
        self.assertAlmostEqual(compare_areas(new, old)['changed'][0]['beforeMm2'], .004)
        self.assertFalse(compare_areas(old, gaps(clipped, {'X': [Point(.5, 0)]}))['changed'])

    def test_same_size_shifted_gap_and_missing_group_are_blocked(self):
        old = {('A', 2): box(1, 1, 2, 2)}
        for new in [{}, {('A', 2): box(1.1, 1, 2.1, 2)}]:
            with self.assertRaises(ValueError):
                compare_areas(old, new)

    def test_previous_route_exclusions_do_not_apply(self):
        for key in [('ADC_B', 2), ('SD_D3', 2), ('USER_N', 2)]:
            with self.assertRaisesRegex(ValueError, 'new gap'):
                compare_gaps({key: LineString([(0, 0), (1, 0)])},
                             {key: LineString([(.1, 0), (1.001, 0)])}, excluded=(), shifts={})

    def test_clock_reuses_both_vias_and_clears_the_new_hole(self):
        def route(rows):
            self.assertEqual({(n, layer, w) for n, layer, *_, w in rows}, {('IMU_SCK', 2, .14)})
            return unary_union([LineString([(x, y), (u, v)]) for _, _, x, y, u, v, _ in rows])
        old, new = route(PLAN['remove']), route(PLAN['add'])
        self.assertTrue(old.boundary.equals(new.boundary))
        self.assertEqual(acute_junctions(PLAN['add'], []), [])
        self.assertAlmostEqual(new.length - old.length, .292893, places=6)
        hole = Point(PLAN['newVias'][1][1:])
        self.assertLess(old.distance(hole), .618)
        self.assertGreater(new.distance(hole), .618 + .07)

    def test_moved_hole_and_nearest_hole_checked_separately(self):
        def row(x, y):
            return dict(xy=[x, y], straight=True, on_plane=True, via=.85, drillToPasteMm=.30,
                        ringToMaskMm=.10)
        old = dict(returns=dict(C22=dict(same_region=True, gap=.77), C23={}), y2RingGapMm=dict(nominal=-.11))
        after = dict(returns=dict(C22=row(37.25, 24.95), C16=row(23.30, 33.85), C17=row(24.60, 35.90), C23={}),
                     c17Stitch=row(25.30, 35.80), y2RingGapMm=dict(shifted=.285), c22PowerDrillToPasteMm=.32,
                     clock=dict(bottomMm=5., uncoveredMm2=0, traceGapMm=.16, viaGapMm=.37))
        old['clock'] = dict(bottomMm=4.72)
        validate(old, after, PLAN)
        for hole in (after['c17Stitch'], after['returns']['C17']):
            hole['drillToPasteMm'] = .249999
            with self.assertRaisesRegex(ValueError, 'C17'):
                validate(old, after, PLAN)
            hole['drillToPasteMm'] = .30
        after['clock']['traceGapMm'] = .149999
        with self.assertRaisesRegex(ValueError, 'clock clearance'):
            validate(old, after, PLAN)


class MaskTest(unittest.TestCase):
    HEADER = '%FSLAX45Y45*%\n%MOMM*%\n'

    def test_corner_gap_of_c17_not_bounding_box(self):
        pad = box(24.15, 34.65002, 25.05, 35.45002)
        result = opening_clearances(Point(25.2, 35.6), [pad], [(pad, .0508)])
        self.assertAlmostEqual(result['drillToMaskMm'], .011318, places=6)
        self.assertLess(result['ringToMaskMm'], 0)

    def test_flash_units_and_oval_orientation(self):
        for tool, expected in [('C,1', .5), ('O,1X2', .5), ('O,2X1', 0), ('R,2X1', 0)]:
            raw = self.HEADER + f'%ADD11{tool}*%\nG54D11*\nG01X100000Y-200000D03*'
            (core, radius), = mask_openings(raw)
            self.assertAlmostEqual(core.distance(Point(2, 2)) - radius, expected)

    def test_arc_circle_bounds_and_changed_dialect(self):
        raw = self.HEADER + 'G36*\nG01X0Y0D02*\nG02X200000Y0I100000J0D01*\nG01X0Y0D01*\nG37*'
        (region, _), = mask_openings(raw)
        self.assertEqual(region.bounds, (0, -1, 2, 1))
        for bad in (raw[:-5], raw.replace('MOMM', 'MOIN'), raw + '\n%LPC*%',
                    raw + '\nG01X500Y-500D03*', raw + '\n%AMRoundRect*unknown*%'):
            with self.assertRaises(ValueError):
                list(mask_openings(bad))
