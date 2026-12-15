"""Synthetic apertures and tracks for the X1 C.9 inspection."""
from copy import deepcopy
import unittest

from shapely.geometry import Point, box

from ground_audit import compare_areas, width_gaps
from mask_audit import check_clearances, clearances, copper_screen
from rev_c9 import PLAN


class MaskAuditTest(unittest.TestCase):
    def test_different_via_sizes_on_the_same_board(self):
        sizes = {(0, 0): (.10, .22), (2, 0): (.17, .35)}
        masks = {k: [(Point(1, 0), .20)] for k in ('top', 'bottom')}
        rows = clearances(sizes, masks, [Point(1, 0)], radii=sizes)
        self.assertAlmostEqual(rows[0, 0]['top']['ringMm'], .58)
        self.assertAlmostEqual(rows[2, 0]['bottom']['ringMm'], .45)
        self.assertAlmostEqual(rows[2, 0]['drillToPasteMm'], .83)

    def setUp(self):
        self.targets = [(i, 0) for i in range(4)]
        self.holes = self.targets + [(8, 0)]
        self.masks = dict(top=[(box(-1, .45, 9, 1), .05)], bottom=[(Point(1, -.6), .12)])
        self.paste = [box(-1, .45, 9, 1)]
        self.rows = clearances(self.holes, self.masks, self.paste)

    def test_openings_on_either_side_and_plugging_screen(self):
        report = check_clearances(self.rows, self.targets, baseline=False)
        self.assertAlmostEqual(report['top']['minRingMm'], .14)
        self.assertAlmostEqual(report['bottom']['minDrillMm'], .33)
        self.assertEqual(report['top']['ringsTouching'], 0)
        self.assertEqual(report['top']['drillBelow035'], 5)
        self.assertEqual(report['bottom']['drillBelow035'], 1)

    def test_ring_hits_when_drill_and_paste_clear(self):
        self.masks['top'] = [(box(-1, .26, 3, 1), .05)]
        rows = clearances(self.holes, self.masks, self.paste)
        self.assertGreater(rows[(0, 0)]['top']['drillMm'], 0)
        self.assertLess(rows[(0, 0)]['top']['ringMm'], 0)
        check_clearances(rows, self.targets, baseline=True)
        with self.assertRaisesRegex(ValueError, 'top ring'):
            check_clearances(rows, self.targets, baseline=False)

    def test_unmoved_bottom_conflict_and_missing_layer(self):
        self.masks['bottom'].append((Point(8, -.4), .15))
        with self.assertRaisesRegex(ValueError, 'bottom ring'):
            check_clearances(clearances(self.holes, self.masks, self.paste), self.targets, baseline=False)
        self.masks['bottom'] = []
        with self.assertRaisesRegex(ValueError, 'missing openings'):
            clearances(self.holes, self.masks, self.paste)

    def test_raw_limits_and_wrong_hole(self):
        for field, value, error in [('ringMm', .0249999, 'target mask'), ('drillToPasteMm', .1799999, 'paste')]:
            rows = deepcopy(self.rows)
            target = rows[(1, 0)]
            if field == 'ringMm':
                target = target['top']
            target[field] = value
            with self.assertRaisesRegex(ValueError, error):
                check_clearances(rows, self.targets, baseline=False)
        with self.assertRaisesRegex(ValueError, 'target vias'):
            check_clearances(self.rows, self.targets[:3] + [(1, 0)], baseline=False)

    def test_via_exclusion_boundary_can_shift_without_a_copper_change(self):
        wire = dict(layerId=1, netName='X', startX=0, startY=0, endX=2/.0254, endY=0, width=.3/.0254)
        def uncovered(y):
            return width_gaps([('LINE', wire)], {'X': [Point(0, y)]}, {1: box(-1, -1, .2, 1)})
        with self.assertRaisesRegex(ValueError, 'newly uncovered'):
            compare_areas(uncovered(0), uncovered(-.06))

    def test_copper_uses_actual_width_layer_and_net(self):
        items = [('LAYER', dict(layerId=i, use=True, layerType=t)) for i, t in
                 [(1, 'TOP'), (2, 'BOTTOM'), (15, 'SIGNAL'), (16, 'SIGNAL')]]
        items.append(('RULE_TEMPLATE', {'name': 'Two Layers Board'}))
        for net, layer, y, width in [('A', 1, 0, .2), ('B', 1, .5, .3), ('A', 1, -.01, .1), ('C', 2, 0, .1)]:
            items.append(('LINE', dict(netName=net, layerId=layer, startX=0, endX=1/.0254,
                                       startY=-y/.0254, endY=-y/.0254, width=width/.0254)))
        holes = {(0, 2): 'B', (0, 3): 'B', (0, 4): 'C'}
        result = copper_screen(items, holes)
        self.assertAlmostEqual(result['minTraceGapMm'], .25)
        self.assertAlmostEqual(result['minForeignViaTraceMm'], 1.64)
        self.assertAlmostEqual(result['minViaDrillGapMm'], .70)
        items[3][1]['use'] = False
        with self.assertRaisesRegex(ValueError, 'four enabled'):
            copper_screen(items, holes)

    def test_fanout_ends_at_power_hole_and_original_pad(self):
        first, second = PLAN['add']
        self.assertEqual(first[2:4], PLAN['newVias'][-1][1:])
        self.assertEqual(first[4:6], second[2:4])
        self.assertEqual(second[4:6], PLAN['remove'][0][4:6])
        self.assertAlmostEqual(first[4] - first[2], first[5] - first[3])
        self.assertEqual({(row[0], row[1], row[-1]) for row in PLAN['add']}, {('VCC_3V3', 1, .30)})
