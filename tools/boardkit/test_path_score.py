"""Offline checks for the paired development exercise."""
from copy import deepcopy
import json
import unittest

from .path_cases import cases
from .path_score import parse, score
from .m9_paths import PathPair, path_evidence, summarize_paths


class PathScoreTest(unittest.TestCase):
    def setUp(self):
        self.gold = cases()[2]
        self.answer = deepcopy(self.gold)

    def test_exact_and_tolerance(self):
        self.answer[0]['length'] += .001
        self.assertEqual(score(self.answer, self.gold)['correct'], 6)
        self.answer[0]['length'] += .0001
        result = score(self.answer, self.gold)
        self.assertEqual(result['correct'], 5)
        self.assertEqual(result['rows'][0]['wrong'], ['length'])

    def test_order_ties_and_extra_fields(self):
        self.answer[0]['narrow'].reverse()
        self.answer[1]['ids'].reverse()
        self.answer[2]['note'] = 'additional assertion'
        del self.answer[3]['width']
        self.assertEqual(score(self.answer, self.gold)['correct'], 2)

    def test_invalid_json_and_counts(self):
        for invalid in ('[] trailing text', 'NaN', '{"x":1,"x":2}', 'not JSON'):
            self.assertIsNone(parse(invalid))
        for answer in (None, {}, self.answer[1:], self.answer * 2, [None] * 6):
            self.assertEqual(score(answer, self.gold)['correct'], 0)

    def test_bool_nonfinite_and_float_changes(self):
        self.answer[1]['changes'] = False
        self.answer[0]['changes'] = 2.0
        self.answer[5]['width'] = float('inf')
        self.assertEqual(score(self.answer, self.gold)['correct'], 3)

    def test_missed_and_fabricated_chains(self):
        self.answer[0], self.answer[4] = self.answer[4], self.answer[0]
        r = score(self.answer, self.gold)
        self.assertEqual((r['correct'], r['falseClaims'], r['missed'], r['decisions']), (4, 1, 1, 4))

    def test_labels_and_brief_match_geometry(self):
        for renamed in (True, False):
            snapshot, pairs, gold = cases(renamed)
            full = path_evidence(snapshot, [PathPair(**p) for p in pairs])
            brief = summarize_paths(full)
            self.assertFalse(brief['electricalConnectivityVerified'])
            self.assertNotIn('decision', json.dumps(brief))
            self.assertLess(len(json.dumps(brief)), len(json.dumps(full)))
            for row, pair, label in zip(brief['paths'], pairs, gold, strict=True):
                self.assertEqual(row['start'], pair['start'])
                self.assertEqual(row['end'], pair['end'])
                self.assertEqual(row['status'], label['status'])
                self.assertEqual(row['reason'], label['reason'])
                self.assertEqual(row['orderedIds'], label['ids'])
                self.assertEqual(row['narrowestTraceIds'], label['narrow'])
                self.assertEqual(row['layerChanges'], label['changes'])
                self.assertEqual(row['planarLengthMil'], label['length'])
                self.assertEqual(row['minTraceWidthMil'], label['width'])
                self.assertEqual(label['decision'], 'review' if label['width'] is None else
                                 'flag' if label['width'] < 8 else 'within')
