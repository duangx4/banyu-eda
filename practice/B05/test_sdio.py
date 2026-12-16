"""Test the fixed SDIO edit against the checked-in trace fixture, without the editor."""
from collections import Counter, defaultdict
from pathlib import Path
import json
import unittest

from shapely.geometry import LineString, Point

from critical_paths import measure, sdio
from sdio import ADD, NEW_VIAS, OLD_VIAS, REMOVE, check_delta
from trace_angles import acute_junctions, introduced


class SDIOTest(unittest.TestCase):
    def setUp(self):
        board = json.loads(Path(__file__).with_name('revC.json').read_bytes())
        lines, vias = list(map(tuple, board['lines'])), list(map(tuple, board['vias']))
        for row in REMOVE:
            self.assertEqual(lines.count(row), 1)
            lines.remove(row)
        for row in OLD_VIAS:
            self.assertEqual(vias.count(row), 1)
            vias.remove(row)
        self.before = board
        self.after = dict(lines=lines + ADD, vias=vias + NEW_VIAS)
        self.index_routes(self.after)

    def index_routes(self, board):
        self.traces, self.holes = defaultdict(list), defaultdict(list)
        for net, layer, x, y, a, b, _ in board['lines']:
            self.traces[net, layer].append(LineString([(x, y), (a, b)]))
        for net, x, y in board['vias']:
            self.holes[net].append(Point(x, y))

    def route(self, net, start, end):
        pads = {'A': (net, Point(start)), 'B': (net, Point(end))}
        return measure(net, 'A', 'B', pads, self.traces, self.holes, {})

    def test_data_vias_and_pullup_stubs(self):
        d0 = self.route('SD_D0', (28.75, 16.8), (45.75, 16.7))
        d3 = self.route('SD_D3', (22.3, 20.25), (40.25, 16.7))
        for route in (d0, d3):
            self.assertNotIn('loop', route)
            self.assertEqual((route['vias'], route['off_path_vias']), (2, 1))
        self.assertAlmostEqual(d0['off_path_mm'], 1.352, places=3)
        self.assertAlmostEqual(d3['mm'], 25.031, places=3)
        self.assertAlmostEqual(d3['off_path_mm'], 3.669, places=3)

    def test_no_new_acute_branches_after_sdio_edit(self):
        before, after = [acute_junctions(b['lines'], b['vias']) for b in (self.before, self.after)]
        self.assertEqual(introduced(before, after), [])
        self.assertFalse(any(h['net'] == 'SD_D3' for h in after))

    def timing(self):
        data = [self.route(f'SD_D{i}', start, (x, 16.7)) for i, (start, x) in enumerate([
            ((28.75, 16.8), 45.75), ((28.25, 16.8), 46.85), ((22.3, 19.75), 39.15), ((22.3, 20.25), 40.25)])]
        cmd = self.route('SD_CMD', (22.3, 21.25), (41.35, 16.7))
        source = self.route('SD_CLK', (22.3, 20.75), (20.8, 20.75))
        clock = self.route('SD_CK', (19.3, 20.75), (43.55, 16.7))
        return data, sdio(data, cmd, source, clock)

    def test_d2_pullup_would_hide_clock_mismatch(self):
        self.index_routes(self.before)
        data, result = self.timing()
        d2 = data[2]
        self.assertAlmostEqual(d2['mm'], 18.857, places=3)
        self.assertAlmostEqual(d2['off_path_mm'], 10.025, places=3)
        self.assertAlmostEqual(result['delta_mm']['d2_ck'], 13.199, places=3)
        self.assertIn('d2_ck', result['at_least_10mm'])
        # Treating the branch to R19 as part of the path would clear the screen.
        whole_net = d2['mm'] + d2['off_path_mm']
        self.assertAlmostEqual(abs(result['clock_mm'] - whole_net), 3.175, places=3)

    def test_timing_screen_and_clock(self):
        data, result = self.timing()
        self.assertAlmostEqual(data[2]['off_path_mm'], 10.025, places=3)
        self.assertAlmostEqual(result['delta_mm']['d2_ck'], 9.149, places=3)
        self.assertEqual(result['at_least_10mm'], [])
        self.assertTrue(result['equal_data_vias'])
        self.assertAlmostEqual(result['clock_mm'], 30.512, places=3)
        self.assertAlmostEqual(result['delta_mm']['data_range'], 3.668, places=3)

    def test_no_added_line_crosses_another_net_or_via(self):
        for net, layer, x, y, a, b, width in ADD:
            line = LineString([(x, y), (a, b)])
            for (other, side), traces in self.traces.items():
                if layer == side and net != other:
                    self.assertTrue(all(not line.intersects(t) for t in traces), (net, other))
            for other, holes in self.holes.items():
                if net != other:
                    self.assertTrue(all(line.distance(h) > width / 2 + .26 for h in holes), (net, other))

    def test_reject_extra_geometry_and_incorrect_via(self):
        via = dict(netName='SD_CK', centerX=42/.0254, centerY=-14.25/.0254,
                   holeDiameter=.3/.0254, viaDiameter=.52/.0254)
        diff = Counter([('VIA', json.dumps(via))])
        check_delta(diff, [], NEW_VIAS[:1])
        with self.assertRaises(ValueError):
            check_delta(diff, [], OLD_VIAS[:1])
        with self.assertRaises(ValueError):
            check_delta(diff + Counter([('COMPONENT', '{}')]), [], NEW_VIAS[:1])
