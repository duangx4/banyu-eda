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
import compare_chain as chain
import review


class PCBReviewTest(unittest.TestCase):
    def setUp(self):
        pcb.RUNS.mkdir(exist_ok=True)
        folder = self.enterContext(TemporaryDirectory(prefix='omp-preview-test-', dir=pcb.RUNS))
        self.folder = Path(folder) / 'c22'
        self.frozen = self.enterContext(patch.object(pcb, 'frozen', return_value=('pcb', 'gerber')))
        self.measure = self.enterContext(patch.object(pcb, 'measure_run', return_value={'run': 'X1-C'}))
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

    def test_unapproved_parent_and_unrelated_directory_never_start_an_editor(self):
        with self.assertRaises(FileNotFoundError):
            pcb.prepare('can', '继续改 CAN', parent=self.folder)
        with self.assertRaises(ValueError):
            pcb.prepare('can', '继续改 CAN', parent=pcb.RUNS / 'X1-C')
        pcb.decide(self.folder, self.token, approve=False)
        with self.assertRaises(ValueError):
            pcb.prepare('bypass', '继续改旁路', parent=self.folder)
        self.doctor.assert_not_called()

    def test_continuation_rejects_duplicates_wrong_order_and_parent_substitution(self):
        previous = dict(operation='can', history=['sdio'], outputRevision='C.4', candidate='X1-C-4-can')
        result = dict(candidateSha256='expected', comparison={'pcbSha256': 'pcb', 'gerberSha256': 'gerber'})
        with patch.object(pcb, 'verified_history', return_value=[(self.folder, previous, result)]), \
                patch.object(pcb, 'measure_run', return_value={'run': 'X1-C-4-can'}), \
                patch.object(pcb, 'snapshot', return_value=('pcb', 'gerber')):
            for op in ('can', 'sdio', 'bypass', 'c22'):
                with self.assertRaises(ValueError):
                    pcb.prepare(op, 'again', parent=self.folder)
            folder = self.folder.with_name('next')
            step = pcb.prepare('buck', '降压', folder, parent=self.folder)
            self.assertEqual(step['preview']['baseline'], previous['candidate'])
            self.assertEqual(step['preview']['history'], ['sdio', 'can'])
            self.assertEqual(step['preview']['outputRevision'], 'C.5')
            result['candidateSha256'] = 'changed'
            blocked = pcb.decide(folder, step['reviewSha256'], approve=True)
            self.assertFalse(blocked['passed'])
            self.assertEqual(blocked['stage'], 'baseline_integrity')
            self.doctor.assert_not_called()

    def test_ancestry_rejects_cycles_changed_roots_and_substitutions(self):
        plan = self.preview['preview']
        result = dict(candidateSha256='snapshot', comparison={'pcbSha256': 'p', 'gerberSha256': 'g'})
        next_folder = self.folder.with_name('next')
        parent = dict(directory=self.folder.relative_to(pcb.RUNS).as_posix(), resultSha256=pcb.digest(result))
        child = dict(parentTask=parent, operation='bypass', history=['c22'], revision='C.1', baseline=plan['candidate'],
                     baselineSha256='snapshot', pcbSha256='p', gerberSha256='g')
        with patch.object(pcb, 'verified_task', side_effect=lambda folder: (plan if folder == self.folder else child, result)):
            self.assertEqual(len(pcb.verified_history(next_folder)), 2)
            for target, key in ((parent, 'resultSha256'), (plan, 'baseline'), (child, 'gerberSha256'),
                                (child, 'history'), (child, 'revision'), (child, 'pcbSha256')):
                with patch.dict(target, {key: 'changed'}), self.assertRaises(ValueError):
                    pcb.verified_history(next_folder)
            parent['directory'] = next_folder.relative_to(pcb.RUNS).as_posix()
            with self.assertRaisesRegex(ValueError, '循环'):
                pcb.verified_history(next_folder)

    def test_chain_selection_matches_local_review(self):
        args = {'operation': 'c22'}
        rnd = dict(modelReturned='astra', httpStatus=200, status='completed', tools=['banyu_preview_pcb'],
                   reviewArgs=args, inputTokens=15, outputTokens=5)
        plan = self.preview['preview']
        trace = dict(which='c22', request='预览 C22', status='awaiting_confirmation', directory=str(self.folder),
                     modelRequested='astra', passed=True, rounds=[rnd], reviewSha256=self.token, localEvidence=plan,
                     calls=[dict(args=args, result=dict(status='queued', **args))])
        record = dict(task='pcb', source='pcb-archive', omp='19.6.0', bun='1.4.5', results=[trace])
        def select():
            pcb.save(self.folder.parent / 'result.json', record)
            return chain.selection(self.folder, plan, self.preview)
        self.assertEqual(select()['model'], 'astra')
        for target, key, value in ((rnd, 'reviewArgs', {'operation': 'buck'}), (rnd, 'inputTokens', 0),
                                   (trace, 'reviewSha256', 'other'), (trace, 'request', 'other'), (rnd, 'resultReturned', True)):
            with patch.dict(target, {key: value}), self.assertRaises(ValueError):
                select()

    def test_reopen_receives_each_operation_measurement(self):
        records = []
        for op in ('can', 'sdio'):
            plan = dict(operation=op, revision='previous', outputRevision='current')
            result = dict(comparison={'result': {'after': {'value': op}}}, source='agent-test', sessionsClosed=5,
                          archiveSha256='hash', verification=dict.fromkeys(('components', 'models', 'pins', 'nets',
                          'vias', 'erc', 'strictDrc', 'hardwareTested'), 0))
            records.append((self.folder, plan, result))
        with patch.object(chain, 'verified_history', return_value=records), patch.object(chain, 'selection', return_value={}), \
                patch.object(chain, 'rereview', return_value={'local': {}}), patch.object(chain, 'reopen_package') as reopen:
            chain.compare(self.folder, reopen=True)
            reopen.assert_called_once_with(records, {'sdio': {'value': 'sdio'}, 'can': {'value': 'can'}})

    def test_corrupt_or_missing_rereview_is_not_a_valid_parent(self):
        plan = self.preview['preview']
        plan['beforeAudit'] = {'run': 'X1-C'}
        run = pcb.read_json(self.folder / 'review.json')['runId']
        review = pcb.binding(self.folder, run, '预览 C22', plan)
        token = pcb.digest(review)
        decision = dict(reviewSha256=token, runId=run, approved=True, source='agent-test')
        result = dict(**decision, candidate=plan['candidate'], operation='c22', stage='verified',
                      passed=True, baselineUnchanged=True, candidateSha256='digest', auditSha256='invalid')
        for name, data in [('plan', plan), ('review', dict(review, sha256=token)), ('decision', decision), ('result', result)]:
            pcb.save(self.folder / (name + '.json'), data)
        with patch.object(pcb, 'verify_candidate', return_value={}), patch.object(pcb, 'snapshot'):
            with self.assertRaises(FileNotFoundError):
                pcb.verified_task(self.folder)
            pcb.save(self.folder / 'audit.json', {'local': {}})
            with self.assertRaisesRegex(ValueError, '复审'):
                pcb.verified_task(self.folder)


@unittest.skipUnless(all((pcb.RUNS / spec[1] / 'verification.json').is_file() for spec in pcb.SPECS.values()),
                     'local X1 revision archives required')
class FrozenTest(unittest.TestCase):
    @unittest.skipUnless((pcb.RUNS / pcb.ARCHIVES['C.3'][0]).is_dir(), 'local C.3')
    def test_refinement_scope_and_baseline(self):
        for op, refs in [('can', {'R29'}), ('buck', {'C4', 'C5'}), ('crystal', {'C15'})]:
            plan = pcb.build_plan(op, '0' * 32)
            self.assertEqual(plan['beforeAudit']['pcb'], plan['pcbSha256'])
            self.assertEqual(set(plan['changes']['moves']), refs)
            self.assertEqual(plan['changes']['sdio']['outliers'], [])
            self.assertIsNone(plan['parentTask'])
            self.assertFalse((pcb.RUNS / plan['candidate']).exists())

    def test_plans_from_actual_archives_and_no_promotion(self):
        plans = [pcb.build_plan(op, '0' * 32) for op in pcb.SPECS]
        self.assertEqual([p['revision'] for p in plans], ['C', 'C.1', 'C.2'])
        for plan in plans:
            self.assertNotEqual(plan['baseline'], plan['candidate'])
            self.assertEqual(plan['beforeAudit']['pcb'], plan['pcbSha256'])
            self.assertEqual(json.loads(json.dumps(plan)), plan)
        self.assertEqual(plans[0]['changes']['before']['clearance_mm'], -.18)
        self.assertEqual(plans[1]['changes']['before'], {'C1_to_U3_6': 14.61, 'C2_to_U3_3': 4.561})
        self.assertEqual(plans[2]['changes']['before']['outliers'], ['d0_ck', 'd2_ck'])
