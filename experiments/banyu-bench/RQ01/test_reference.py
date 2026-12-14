"""Synthetic two-trace fixture for RQ01. The two masks stand in for exported fills."""
import sys
import unittest
from pathlib import Path

from shapely.geometry import LineString, Point, box

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'practice/B05'))
from critical_paths import measure


def sample(target_end, neighbor_end):
    # Top traces stay fixed. Only their common bottom reference changes.
    plane = box(-1, -1, target_end, 1).union(box(-1, 1, neighbor_end, 3))
    covered = {}
    total = 0
    for name, y, length in [('target', 0, 6), ('neighbor', 2, 14)]:
        start, end = Point(0, y), Point(length, y)
        pads = {'A': (name, start), 'B': (name, end)}
        traces = {(name, 1): [LineString([start, end])]}
        path = measure(name, 'A', 'B', pads, traces, {}, {1: plane})
        covered[name] = path['mm'] - path['outer_gap_mm']
        total += path['mm']
    return covered, sum(covered.values()) / total


class ReferenceRegression(unittest.TestCase):
    def test_target_improves_while_group_loses_coverage(self):
        before, base_fraction = sample(2, 12)
        after, new_fraction = sample(5, 7)
        self.assertEqual(before, {'target': 2, 'neighbor': 12})
        self.assertEqual(after, {'target': 5, 'neighbor': 7})
        self.assertAlmostEqual(base_fraction, 0.70)
        self.assertAlmostEqual(new_fraction, 0.60)

    def test_target_improves_without_losing_neighbor_coverage(self):
        after, fraction = sample(5, 12)
        self.assertEqual(after, {'target': 5, 'neighbor': 12})
        self.assertAlmostEqual(fraction, 0.85)


if __name__ == '__main__':
    unittest.main()
