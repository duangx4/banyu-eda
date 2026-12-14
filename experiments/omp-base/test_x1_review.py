"""Offline archive integrity, read-only review and model evidence checks."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare_x1
import x1_review as x1


class ArchiveTest(unittest.TestCase):
    @unittest.skipUnless(all((x1.RUNS / x1.ARCHIVES[r][0]).is_dir() for r in ('C.2', 'C.3')), 'local C.3')
    def test_sdio_diff_does_not_reuse_old_findings(self):
        result = x1.review('sdio_diff')
        self.assertEqual(list(result['local']), ['C.2', 'C.3'])
        current = result['summary']['boards']['C.3']
        self.assertEqual(current['clockOutliers'], [])
        self.assertEqual(current['dataLoops'], [])
        self.assertEqual(current['dataVias'], [2]*4)
        self.assertIn('3.668', result['answer'])
        self.assertIn('参考铜缺口', result['answer'])
        original = deepcopy(result['local'])
        x1.attach_angles(result)
        self.assertEqual(result['local'], original)
        self.assertIn('L3 ADC_B 在 (46.9, 29.25) mm', result['answer'])
        self.assertEqual([h['angle_deg'] for h in result['angles']['C.3'] if h['layer'] == 16], [45])
        result['local']['C.2']['pcb'] = 'other'
        with self.assertRaisesRegex(ValueError, 'PCB 不一致'):
            x1.attach_angles(result)

    def test_unknown_versions_never_start_checker(self):
        with patch.object(x1, 'measure') as measure:
            for rev in ('C', 'C.1', '../X1-B', None):
                with self.assertRaises(ValueError):
                    x1.review(rev)
            measure.assert_not_called()

    def test_missing_or_changed_export_stops_before_checker(self):
        with TemporaryDirectory() as tmp, patch.object(x1, 'RUNS', Path(tmp)), patch.object(x1.subprocess, 'run') as run:
            with self.assertRaises(FileNotFoundError):
                x1.review('B')
            folder = Path(tmp) / 'X1-B'
            folder.mkdir()
            for name in x1.EXPORTS:
                (folder / name).write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, '冻结记录'):
                x1.review('B')
            run.assert_not_called()

    def test_changed_or_ambiguous_native_project_is_rejected(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'X1-B'
            project = folder / 'BanyuX1-B'
            project.mkdir(parents=True)
            original = sha256(b'board').hexdigest()
            for name in x1.EXPORTS:
                (folder / name).write_bytes(b'')
            files = {'PCB1.epcb2': original}
            (folder / 'verification.json').write_text(json.dumps({'files': files}), encoding='utf-8')
            hashes = ''.join(sha256((folder / name).read_bytes()).hexdigest() for name in x1.EXPORTS)
            expected = sha256(hashes.encode('ascii')).hexdigest()
            board = project / 'PCB1.epcb2'
            board.write_bytes(b'board')
            self.assertEqual(x1.snapshot(folder, expected)[0], original)
            board.write_bytes(b'other')
            with self.assertRaisesRegex(ValueError, '原生工程'):
                x1.snapshot(folder, expected)
            board.write_bytes(b'board')
            (project / 'copy').mkdir()
            (project / 'copy' / board.name).write_bytes(b'board')
            with self.assertRaisesRegex(ValueError, '原生工程'):
                x1.snapshot(folder, expected)

    def test_mismatched_version_pin_count_or_post_read_hash_stops_review(self):
        valid = {'run': 'X1-B', 'pins': 356, 'pcb': 'pcb', 'gerber': 'gerber'}
        with patch.object(x1.subprocess, 'run') as run, patch.object(x1, 'snapshot') as snapshot:
            for change in [{'run': 'C'}, {'pins': 355}, {'pcb': 'other'}, {'gerber': 'other'}, {}]:
                snapshot.side_effect = [('pcb', 'gerber'), ('pcb', 'gerber' if change else 'other')]
                run.return_value.stdout = json.dumps({**valid, **change})
                with self.assertRaisesRegex(ValueError, '摘要不一致'):
                    x1.measure('B')

    @unittest.skipUnless(all((x1.RUNS / run / 'verification.json').is_file() for run, _ in x1.ARCHIVES.values()),
                         'requires both local X1 archives')
    def test_native_reports_distinguish_remaining_problems_from_improvements(self):
        result = x1.review('compare')
        b, c = result['summary']['boards'].values()
        self.assertTrue(b['dataSpreadOverLimit'])
        self.assertFalse(c['dataSpreadOverLimit'])
        self.assertTrue(b['hseOutGap'])
        self.assertFalse(c['hseOutGap'])
        self.assertEqual(b['dataLoops'], [])
        self.assertEqual(c['dataLoops'], ['D3'])
        for board in (b, c):
            self.assertEqual(board['shorterThanClock'], ['D0', 'D2'])
            self.assertFalse(board['equalDataVias'])
            self.assertFalse(board['canMainVias'])
            self.assertTrue(board['canTerminationVias'])
        self.assertIn('先调整时钟换层点', result['answer'])
        self.assertNotIn('先缩小数据组内长度差', result['answer'])
        self.assertIn('未做实板验证', result['answer'])


class CompareTest(unittest.TestCase):
    def setUp(self):
        self.model = compare_x1.ALIASES['gpt']['astra']
        self.expected = {}
        self.report = {'profile': 'gpt', 'task': 'x1', 'source': 'x1-archive', 'results': []}
        for name, (request, target) in compare_x1.CASES.items():
            rnd = {'httpStatus': 200, 'status': 'completed', 'modelReturned': self.model,
                   'tools': ['banyu_review_x1'], 'inputTokens': 10, 'outputTokens': 5}
            trace = {'which': name, 'request': request, 'passed': True, 'modelRequested': self.model,
                     'rounds': [rnd], 'calls': [], 'status': 'reply_only', 'answer': '请问要看哪版？'}
            if target:
                rnd['reviewArgs'] = {'revision': target}
                trace['calls'].append({'args': {'revision': target}, 'result': {'revision': target, 'status': 'queued'}})
                trace.update(status='reviewed', answer='local text', localEvidence={'private': name}, summary={'version': target})
                self.expected[target] = deepcopy({'answer': trace['answer'], 'local': trace['localEvidence'],
                                                  'summary': trace['summary']})
            self.report['results'].append(trace)

    def test_summary_does_not_contain_local_reports(self):
        rows = compare_x1.inspect_run(self.report, self.model, self.expected)
        self.assertEqual([r['calls'] for r in rows], [1, 1, 1, 0])
        self.assertNotRegex(json.dumps(rows), 'private|local text|answer|summary|request')

    def test_rejects_substitutions_and_partial_runs(self):
        for change in [{'answer': 'other'}, {'localEvidence': {}}, {'summary': {}}, {'modelRequested': 'sol'},
                       {'editor': {}}, {'request': 'other'}, {'passed': False}, {'calls': []}]:
            report = deepcopy(self.report)
            report['results'][0].update(change)
            with self.assertRaises(ValueError):
                compare_x1.inspect_run(report, self.model, self.expected)
        self.report['results'].pop()
        with self.assertRaises(ValueError):
            compare_x1.inspect_run(self.report, self.model, self.expected)

    def test_rejects_mismatched_wire_arguments_or_returned_model(self):
        for change in [{'reviewArgs': {'revision': 'C.2'}}, {'resultReturned': True}, {'inputTokens': 0},
                       {'tools': ['banyu_preview_555']}, {'modelReturned': 'other'}]:
            report = deepcopy(self.report)
            report['results'][0]['rounds'][0].update(change)
            with self.assertRaises(ValueError):
                compare_x1.inspect_run(report, self.model, self.expected)

    def test_clarification_cannot_include_an_audit(self):
        self.report['results'][-1]['localEvidence'] = {'B': {}}
        with self.assertRaises(ValueError):
            compare_x1.inspect_run(self.report, self.model, self.expected)


if __name__ == '__main__':
    unittest.main()
