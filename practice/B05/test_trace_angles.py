import json
from pathlib import Path
import unittest

from trace_angles import acute_junctions, compare_junctions, native_junctions
from trim import candidate_score


def segment(x, y, u, v, layer=16, net='A'):
    return [net, layer, x, y, u, v, .14]


class JunctionTests(unittest.TestCase):
    def test_screenshot_regression(self):
        board = json.loads(Path(__file__).with_name('revC.json').read_bytes())
        lines = [r for r in board['lines'] if r[0] == 'ADC_B']
        vias = [r for r in board['vias'] if r[0] == 'ADC_B']
        hit, = acute_junctions(lines, vias)
        self.assertEqual(hit, dict(net='ADC_B', layer=16, xy_mm=[46.9, 29.25], at_via=True,
                                   rays_deg=[135, 180], angle_deg=45, arms=2))
        self.assertIsNone(candidate_score(lines, vias, [], 4, 26.348))
        self.assertEqual(compare_junctions([], [hit])['blocked'], [hit])
        self.assertEqual(compare_junctions([hit], [hit])['blocked'], [])

    def test_normal_turns_and_unrelated_tracks(self):
        base = segment(-2, 0, 0, 0)
        for other in [segment(0, 0, 1, 1), segment(0, 0, 0, 1), segment(0, 0, -1, 0),
                      segment(0, 0, -1, 1, layer=1), segment(0, 0, -1, 1, net='B')]:
            self.assertEqual(acute_junctions([base, other], [('A', 0, 0)]), [])

    def test_midpoint_and_retraced_line(self):
        lines = [segment(-2, 0, 2, 0), segment(-1, 1, 0, 0), segment(1, 0, -1, 0)]
        hits = acute_junctions(lines, [])
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]['arms'], 3)
        self.assertEqual(compare_junctions([], hits)['review'], hits)
        via = acute_junctions(lines, [('A', 0, 0)])
        self.assertEqual(compare_junctions(hits, via)['blocked'], via)
        self.assertEqual(hits, acute_junctions(lines[::-1], [('B', 0, 0)]))

    def test_wraparound_and_equal_count_replacement(self):
        lines = [segment(0, 0, 2, 1), segment(2, -1, 0, 0)]
        hits = acute_junctions(lines, [])
        self.assertAlmostEqual(hits[0]['angle_deg'], 53.1301, places=4)
        new = acute_junctions([segment(1, 0, 3, 1), segment(3, -1, 1, 0)], [])
        self.assertEqual(compare_junctions(hits, new)['blocked'], new)

    def test_native_mil_conversion_and_downward_y(self):
        lines = [('LINE', dict(netName='A', layerId=16, startX=x, startY=y, endX=100,
                               endY=-100, width=5.5)) for x, y in [(0, -100), (0, -200)]]
        via = ('VIA', dict(netName='A', centerX=100, centerY=-100))
        hit, = native_junctions([*lines, via])
        self.assertTrue(hit['at_via'])
        self.assertEqual(hit['xy_mm'], [2.54, 2.54])
        self.assertEqual(hit['rays_deg'], [135, 180])

    def test_via_saving_still_requires_bounded_length_and_prefers_outer_layers(self):
        def score(layer, length, vias=()):
            return candidate_score([segment(0, 0, length, 0, layer)], vias, [], 1, 10)
        self.assertIsNone(score(1, 12))
        self.assertIsNone(score(1, 8, [('A', 0, 0)]))
        self.assertLess(score(1, 10), score(16, 9))
