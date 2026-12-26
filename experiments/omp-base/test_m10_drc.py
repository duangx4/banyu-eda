"""Offline cross-checks of the native result adapter and published evidence format."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_m10_drc import DRC_GROUPS, describe, measured
from tools.boardkit.test_m10_tracks import board
from tools.boardkit.m10_tracks import compare
from check_m10_review import score
from m10_report import render


class CrossChecks(unittest.TestCase):
    def setUp(self):
        self.board = dict(board(), nets=['test'])
        self.policy, lines = describe(self.board)
        form = {'1':dict(minValue=.127, defaultValue=.254, maxValue=2.54)}
        leaves = []
        violations = []
        for k,line in lines.items():
            obj = dict(obj1=k,layerIds=[line['layer']])
            error = dict(obj,name='A',width=.4,minWidth=.5,maxWidth=10)
            leaves.append(dict(explanation=dict(errData=error)))
            violations.append(dict(obj,errorType='Track Error',ruleName='A'))
        self.cell = dict(lines=list(lines.values()),nets=[['net','test','default']],
            track={'A':dict(isSetDefault=True,unit='mm',form=dict(data=form))},
            strict=[dict(name='Physical Error',list=[dict(name='Track',list=leaves)])],
            detail=dict(state='failed',totalCount=2,failedItems=0,violations=violations,
                        groups=[dict(name=g,count=int(g=='Physical Error')) for g in DRC_GROUPS]))

    def check_cell(self):
        return measured(self.cell,self.board,self.policy)

    def test_single_category_two_segments(self):
        row = self.check_cell()
        self.assertEqual(row['total'],2)
        self.assertEqual([e['id'] for e in row['errors']],['A','B'])

    def test_wrong_rule(self):
        self.cell['strict'][0]['list'][0]['list'][0]['explanation']['errData']['minWidth'] = .3
        with self.assertRaises(AssertionError):
            self.check_cell()

    def test_different_segments_same_count(self):
        self.cell['detail']['violations'][1]['obj1'] = 'A'
        with self.assertRaises(AssertionError):
            self.check_cell()

    def test_missing_group(self):
        self.cell['detail']['groups'][0]['name'] = 'Unknown'
        with self.assertRaises(AssertionError):
            self.check_cell()

    def test_non_track_violation(self):
        self.cell['strict'][0]['list'][0]['name'] = 'Hole'
        with self.assertRaises(AssertionError):
            self.check_cell()

    def test_net_override(self):
        self.cell['nets'][0][2] = 'Other'
        with self.assertRaises(AssertionError):
            self.check_cell()

    def test_estimate_cannot_render_as_native(self):
        data = compare(self.board,board(8,4,3))
        with self.assertRaises(AssertionError):
            render({'candidate':data})
        data['rows'][0]['net'] = '<script>'
        html = render({'candidate':dict(data,source='matched_local_cli_record',oldProject='a',
                                         newProject='b',cliCounts=data['counts'])})
        self.assertIn('&lt;script&gt;',html)
        self.assertNotIn('<script>',html)

    def test_score_requires_all_fields_and_decision(self):
        good = '{"oldFailures":["B"],"newFailures":[],"repaired":["A"],"dependent":["B"],"decision":"confirm"}'
        self.assertTrue(score(good,'mixed')['exact'])
        self.assertFalse(score(good.replace('confirm','approved_change'),'mixed')['exact'])
        self.assertFalse(score(good.replace('["A"]','["A","A"]'),'mixed')['exact'])
        self.assertEqual(score(good.replace('["A"]','["B"]'),'mixed'),dict(exact=False,missing=1,extra=1))
