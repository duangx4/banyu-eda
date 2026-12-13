import unittest
from pathlib import Path

from shapely.geometry import LineString, Point, box

from critical_paths import measure, sdio
from x1 import load


def example(top, bottom=(), vias=(), end='Z'):
    pads = {'A': ('N', Point(0, 0)), end: ('N', Point(4, 0))}
    traces = {('N', layer): list(map(LineString, lines)) for layer, lines in [(1, top), (2, bottom)]}
    return measure('N', 'A', end, pads, traces, {'N': list(map(Point, vias))}, {1: box(-1, -1, 3, 1)})


class CriticalPathsTest(unittest.TestCase):
    def test_pullup_and_overlapping_segment_do_not_extend_main(self):
        r = example([[(0, 0), (4, 0)], [(1, 0), (2, 0)], [(2, 0), (2, 3)]])
        self.assertEqual((r['mm'], r['off_path_mm'], r['outer_gap_mm']), (4, 3, 1))

    def test_layer_overlap_alone_does_not_connect(self):
        with self.assertRaisesRegex(ValueError, 'disconnected'):
            example([[(0, 0), (2, 0), (4, 0)]], [[(2, 0), (2, 1)]])

    def test_fixed_via_lower_bound(self):
        r = example([[(0, 0), (1, 1)], [(3, 1), (4, 0)]], [[(1, 1), (3, 1)]], [(1, 1), (3, 1)])
        self.assertEqual(r['fixed_ends_min_mm'], 4)
        self.assertAlmostEqual(r['fixed_vias_min_mm'], 2 + 2 * 2**.5)

    def test_plated_connector_and_branch_via(self):
        r = example([[(0, 0), (4, 0)], [(4, 2), (4, 3)]], [[(4, 0), (4, 2)]], [(4, 2)], 'J5.2')
        self.assertEqual((r['mm'], r['vias'], r['off_path_vias']), (4, 0, 1))

    def test_barrels_counted_separately(self):
        r = example([[(0, 0), (1, 0)], [(3, 0), (4, 0)]], [[(1, 0), (3, 0)]], [(1, 0), (3, 0)])
        self.assertEqual((r['mm'], r['vias']), (4, 2))
        self.assertAlmostEqual(r['outer_gap_mm'], .35)

    def test_unequal_loop_requires_review(self):
        with self.assertRaisesRegex(ValueError, 'unequal paths'):
            example([[(0, 0), (4, 0)], [(0, 0), (2, 1), (4, 0)]])

    def test_clock_includes_both_sides_of_r23_and_boundary_is_strict(self):
        data = [dict(mm=x, vias=2) for x in [20, 21, 22, 23]]
        r = sdio(data, dict(mm=25), dict(mm=1.5), dict(mm=28.5))
        self.assertEqual(r['at_least_10mm'], ['d0_ck'])
        self.assertEqual(r['clock_only_open_interval_mm'], [15, 30])
        data[3] = dict(mm=30, vias=4)
        r = sdio(data, dict(mm=25), dict(mm=1.5), dict(mm=28.5))
        self.assertIsNone(r['clock_only_open_interval_mm'])
        self.assertFalse(r['equal_data_vias'])

    def test_frozen_d3_loop(self):
        board = load(Path(__file__).with_name('revC.json'))
        pads = {'U1.52': ('SD_D3', Point(22.3012, 20.25142)), 'J3.2': ('SD_D3', Point(40.24884, 16.7005))}
        lines = {}
        for name, layer, x, y, u, v, _ in board['lines']:
            if name == 'SD_D3':
                lines.setdefault((name, layer), []).append(LineString([(x, y), (u, v)]))
        vias = {'SD_D3': [Point(x, y) for name, x, y in board['vias'] if name == 'SD_D3']}
        r = measure('SD_D3', 'U1.52', 'J3.2', pads, lines, vias, {})
        self.assertEqual((r['vias'], r['off_path_vias'], len(r['loop'])), (2, 1, 1))
        self.assertAlmostEqual(r['mm'], 25.031, places=3)
        self.assertAlmostEqual(r['mm'], r['alternative']['mm'])
