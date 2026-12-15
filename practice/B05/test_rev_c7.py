"""Exercise the two C.7 edits without a local editor or a private project."""
from collections import defaultdict
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from shapely.geometry import LineString, Point
from shapely.ops import unary_union

import rev_c7 as c7
import revision
import sdio
from c7_audit import compare_gaps
from critical_paths import measure
from trace_angles import acute_junctions


class JunctionEditTest(unittest.TestCase):
    def setUp(self):
        board = json.loads(Path(__file__).with_name('revC.json').read_bytes())
        names = ('ADC_B', 'SD_D3')
        self.lines = [tuple(r) for r in board['lines'] if r[0] in names]
        self.vias = [tuple(r) for r in board['vias'] if r[0] in names]
        # The archived C.6 D3 branch predates the vertical stub in today's SDIO replay.
        for row in sdio.REMOVE:
            if row[0] == 'SD_D3':
                self.lines.remove(row)
        self.lines.extend(r for r in sdio.ADD if r[0] == 'SD_D3' and r[2:4] != (31.6, 14.15))
        self.lines.extend(sdio.path('SD_D3', 2, (33.7, 14.9), (32.95, 14.15), (31.6, 14.15)))
        self.after = self.lines.copy()
        for row in c7.REMOVE:
            self.assertEqual(self.after.count(row), 1)
            self.after.remove(row)
        self.after.extend(c7.ADD)
        self.assertEqual(c7.OLD_VIAS, [])
        self.assertEqual(c7.NEW_VIAS, [('ADC_B', 34.25, 33.75)])
        self.holes = defaultdict(list)
        for net, x, y in self.vias + c7.NEW_VIAS:
            self.holes[net].append(Point(x, y))

    def route(self, lines, net, start, end):
        traces = defaultdict(list)
        for n, layer, x, y, a, b, _ in lines:
            traces[n, layer].append(LineString([(x, y), (a, b)]))
        pads = {'A': (net, Point(start)), 'B': (net, Point(end))}
        return measure(net, 'A', 'B', pads, traces, self.holes, {}), traces

    def test_two_target_junctions_removed(self):
        before = acute_junctions(self.lines, self.vias)
        self.assertEqual([(r['net'], r['layer'], r['xy_mm']) for r in before],
                         [('ADC_B', 16, [46.9, 29.25]), ('SD_D3', 2, [33.7, 14.9])])
        self.assertEqual(acute_junctions(self.after, self.vias + c7.NEW_VIAS), [])
        self.assertEqual((len(c7.REMOVE), len(c7.ADD)), (6, 7))

    def test_adc_connects_all_three_pads_and_shortens_l3(self):
        for end in [(40.55, 35.1), (48.05, 28.1)]:
            route, traces = self.route(self.after, 'ADC_B', (28.25, 28.2), end)
            self.assertNotIn('loop', route)
            self.assertEqual(route['vias'] + route['off_path_vias'], 4)
            self.assertAlmostEqual(route['mm'] + route['off_path_mm'], 26.348, places=3)
            self.assertAlmostEqual(unary_union(traces['ADC_B', 16]).length, 7.212, places=3)

    def test_d3_main_stays_while_r20_branch_shrinks(self):
        for lines, length in [(self.lines, 5.330), (self.after, 3.669)]:
            route, _ = self.route(lines, 'SD_D3', (22.3, 20.25), (40.25, 16.7))
            self.assertNotIn('loop', route)
            self.assertEqual((route['vias'], route['off_path_vias']), (2, 1))
            self.assertAlmostEqual(route['mm'], 25.031, places=3)
            self.assertAlmostEqual(route['off_path_mm'], length, places=3)


class VerificationTest(unittest.TestCase):
    def test_no_missing_group_or_increased_reference_gap(self):
        old = {('USER_N', 2): LineString([(0, 0), (.56104, 0)])}
        with self.assertRaisesRegex(ValueError, 'missing'):
            compare_gaps(old, {})
        with self.assertRaisesRegex(ValueError, 'increased'):
            compare_gaps(old, {('USER_N', 2): LineString([(0, 0), (1.15, 0)])})

    def test_equal_length_at_different_location_requires_review(self):
        a, b = LineString([(0, 0), (1, 0)]), LineString([(1, 0), (2, 0)])
        for key in [('USER_N', 2), ('UART_TX', 1), ('OTHER', 2)]:
            with self.assertRaisesRegex(ValueError, 'new gap'):
                compare_gaps({key: a}, {key: b})
        shifts = compare_gaps({('USER_N', 2): a}, {('USER_N', 2): LineString([(.1, 0), (1.00158, 0)])})
        self.assertAlmostEqual(shifts['changed'][0]['newPortionMm'], .00157)

    def test_project_ignores_only_consistent_save_metadata(self):
        def project(stamp, version, name):
            pcb = dict(version=version, updateTime=stamp, name=name)
            with patch.object(revision, 'load', return_value={'profile': {'pcbs': {'a': pcb}}}):
                return revision.project_structure(Path('.'))
        self.assertEqual(project(1, '1', 'A'), project(2, '2', 'A'))
        self.assertNotEqual(project(1, '1', 'A'), project(1, '1', 'B'))
        with self.assertRaisesRegex(ValueError, 'timestamp'):
            project(1, '2', 'A')

    def test_plan_or_session_corruption_blocks_packaging(self):
        plan = json.loads(json.dumps(c7.PLAN))
        sessions = [{'sessions': [dict(closed=True, sessionId=str(i))]} for i in range(5)]
        with patch.object(revision, 'load', side_effect=[plan, *sessions]):
            revision.check_run('routeJunctions', c7.PLAN)
        with patch.object(revision, 'load', return_value=dict(plan, newVias=[])), self.assertRaisesRegex(ValueError, 'plan'):
            revision.check_run('routeJunctions', c7.PLAN)
        with patch.object(revision, 'load', side_effect=[plan, *sessions[:4], sessions[0]]), self.assertRaisesRegex(ValueError, 'reuse'):
            revision.check_run('routeJunctions', c7.PLAN)
        sessions[-1]['sessions'][0]['closed'] = False
        with patch.object(revision, 'load', side_effect=[plan, *sessions]), self.assertRaisesRegex(ValueError, 'model session'):
            revision.check_run('routeJunctions', c7.PLAN)
