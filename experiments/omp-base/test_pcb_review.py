"""PCB authorization and fail-closed checks. No editor or network needed."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pcb_review as pcb
import review


class PCBReviewTest(unittest.TestCase):
    def setUp(self):
        pcb.RUNS.mkdir(exist_ok=True)
        folder = self.enterContext(TemporaryDirectory(prefix='omp-preview-test-', dir=pcb.RUNS))
        self.folder = Path(folder) / 'c22'
        self.frozen = self.enterContext(patch.object(pcb, 'frozen', return_value=('pcb', 'gerber')))
        self.worker = self.enterContext(patch.object(pcb, 'worker', side_effect=self.process))
        self.doctor = self.enterContext(patch.object(pcb.timing, 'cli', return_value={
            'connected': True, 'versionMatch': True, 'bridgeVersion': pcb.EDITOR}))
        self.preview = pcb.prepare('c22', '预览 C22', self.folder)
        self.token = self.preview['reviewSha256']

    @staticmethod
    def process(stage, *args):
        if stage != 'preview':
            raise AssertionError('unexpected editor invocation')
        return subprocess.CompletedProcess([], 0, stdout=b'{"before":{}}')

    def decide(self):
        return pcb.decide(self.folder, self.token, approve=True)

    def test_no_editor_or_candidate_on_preview_and_reject(self):
        self.assertFalse((pcb.RUNS / self.preview['preview']['candidate']).exists())
        self.assertFalse((self.folder / 'decision.json').exists())
        with self.assertRaises(ValueError):
            pcb.decide(self.folder, 'wrong', approve=True)
        with self.assertRaises(ValueError):
            review.decide(self.folder, self.token, approve=True)
        self.assertEqual(pcb.decide(self.folder, self.token, approve=False)['stage'], 'rejected')
        with self.assertRaises(FileExistsError):
            self.decide()
        self.doctor.assert_not_called()

    def test_clone_cannot_consume_the_same_review(self):
        clone = self.folder.with_name('other')
        shutil.copytree(self.folder, clone)
        with self.assertRaises(ValueError):
            pcb.decide(clone, self.token, approve=True)
        self.assertFalse((clone / 'decision.json').exists())

    def test_foreign_task_and_unknown_operation(self):
        for op in ['other', '../X1-C', '555']:
            with self.assertRaises(ValueError):
                pcb.prepare(op, 'test')
        pcb.save(self.folder / 'review.json', {'task': '555'})
        with self.assertRaises(ValueError):
            self.decide()
        self.doctor.assert_not_called()

    def test_modified_request_plan_implementation_or_candidate(self):
        for name in ('request', 'plan', 'implementation', 'candidate'):
            with self.subTest(name=name):
                folder = self.folder.with_name(name)
                preview = pcb.prepare('c22', '预览 C22', folder)
                if name in ('request', 'plan'):
                    pcb.save(folder / (name + '.json'), {'candidate': 'X1-C'})
                if name == 'candidate':
                    candidate = pcb.RUNS / preview['preview']['candidate']
                    candidate.mkdir()
                    self.addCleanup(candidate.rmdir)
                with patch.object(pcb, 'implementation', return_value='changed' if name == 'implementation'
                                  else pcb.implementation()):
                    result = pcb.decide(folder, preview['reviewSha256'], approve=True)
                self.assertEqual(result['stage'], 'revalidate')
                self.assertFalse(result['passed'])
        self.doctor.assert_not_called()

    def test_changed_baseline_fails_before_editor(self):
        self.frozen.side_effect = ValueError('changed')
        result = self.decide()
        self.assertFalse(result['baselineUnchanged'])
        self.assertEqual(result['stage'], 'baseline_integrity')
        self.doctor.assert_not_called()

    def test_changed_editor_blocks_write_and_consumes_token(self):
        self.doctor.return_value['bridgeVersion'] = 'changed'
        self.assertEqual(self.decide()['stage'], 'revalidate')
        with self.assertRaises(FileExistsError):
            self.decide()

    def test_timeout_claims_before_edit(self):
        def timeout(stage, *args):
            if stage == 'preview':
                return self.process(stage, *args)
            self.assertTrue(pcb.read_json(self.folder / 'decision.json')['approved'])
            raise subprocess.TimeoutExpired('worker', 900)
        self.worker.side_effect = timeout
        result = self.decide()
        self.assertEqual(result['stage'], 'editing')
        self.assertFalse(result['passed'])
        with self.assertRaises(FileExistsError):
            self.decide()

    def test_unclosed_or_reused_sessions_fail(self):
        plan = {'candidate': self.folder.relative_to(pcb.RUNS), 'operation': 'c22'}
        for closed in (False, True):
            with patch.object(pcb, 'read_json', return_value={'sessions': [{'closed': closed, 'sessionId': 'same'}]}):
                with self.assertRaises(ValueError):
                    pcb.verify_candidate(plan)


@unittest.skipUnless(all((pcb.RUNS / spec[1] / 'verification.json').is_file() for spec in pcb.SPECS.values()),
                     'local X1 revision archives required')
class FrozenTest(unittest.TestCase):
    def test_plans_from_actual_archives_and_no_promotion(self):
        plans = [pcb.build_plan(op, '0' * 32) for op in pcb.SPECS]
        self.assertEqual([p['revision'] for p in plans], ['C', 'C.1', 'C.2'])
        for plan in plans:
            self.assertNotEqual(plan['baseline'], plan['candidate'])
            self.assertEqual(json.loads(json.dumps(plan)), plan)
        self.assertEqual(plans[0]['changes']['before']['clearance_mm'], -.18)
        self.assertEqual(plans[1]['changes']['before'], {'C1_to_U3_6': 14.61, 'C2_to_U3_3': 4.561})
        self.assertEqual(plans[2]['changes']['before']['outliers'], ['d0_ck', 'd2_ck'])
