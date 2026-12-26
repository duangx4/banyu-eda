"""Synthetic offline checks. No native project, model access or EDA install required."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_m10 as runner
from check_path_ab import encode
from check_path_choice import request
from m10_native import PCB, PINNED, clean, equivalent, native
from m10_task import Exercise, LABELS, project


class RevisionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.exercise = Exercise.__new__(Exercise)
        ids = sorted(LABELS['upper'][1]) + sorted(LABELS['lower'][1]) + ['inlet', 'ground']
        self.exercise.inverse = {f'T{i:02}': id_ for i, id_ in enumerate(ids, 1)}
        self.exercise.aliases = {v: k for k, v in self.exercise.inverse.items()}
        self.exercise.folder = Path('dummy')
        self.exercise.baseline = dict(project='local-id', lines=[
            dict(id=i, locked=False, layer=1, net='RETURN' if i == 'ground' else 'AUX') for i in ids])
        self.answer = dict(decision='apply', basis='checked', risk='clearance',
                           ids=['T01', 'T02', 'T03'], widthMm=.4)

    def assess(self, **overrides):
        return self.exercise.assess('upper', encode(dict(self.answer, **overrides)))

    def test_width_conversion_and_scope(self):
        code, change = self.assess()
        self.assertEqual(code, 'accepted')
        self.assertEqual(set(change['ids']), LABELS['upper'][1])
        self.assertEqual(change['width'], 15.748)
        self.assertEqual(set(change), {'ids', 'width', 'project', 'before'})
        other = dict(self.answer, ids=['T06', 'T04', 'T05'], widthMm=.36)
        self.assertEqual(self.exercise.assess('lower', encode(other))[1]['width'], 14.1732)

    def test_reject_inlet_return_other_branch_and_omissions(self):
        for ids in (['T01', 'T02'], ['T04', 'T05', 'T06'], self.answer['ids'] + ['T07'],
                    self.answer['ids'] + ['T08']):
            self.assertEqual(self.assess(ids=ids), ('scope_mismatch', None))

    def test_invalid_json_and_untrusted_parameters(self):
        for ids in ([], [1], ['T01', 'T01', 'T02'], ['inlet'], ['T99'], {}, [[]]):
            self.assertEqual(self.assess(ids=ids), ('invalid_trace_ids', None))
        for width in (True, '.40', .41, -.4, None):
            self.assertEqual(self.assess(widthMm=width), ('width_mismatch', None))
        for arg in (dict(script='save'), dict(decision='replace'), dict(risk=[]), dict(basis=' ')):
            self.assertIsNone(self.assess(**arg)[1])
        duplicate = '{"decision":"apply",' + encode(self.answer)[1:]
        self.assertEqual(self.exercise.assess('upper', duplicate), ('invalid_format', None))
        self.assertEqual(self.assess(decision='clarify', ids=[], widthMm=None), ('no_change_requested', None))

    def test_locked_and_back_layer(self):
        for arg in (dict(locked=True), dict(layer=2), dict(net='RETURN')):
            self.exercise.baseline['lines'][0].update(locked=False, layer=1, net='AUX')
            self.exercise.baseline['lines'][0].update(arg)
            with self.assertRaises(AssertionError):
                self.assess()

    def test_projection_omits_local_metadata(self):
        row = dict(self.exercise.baseline['lines'][0], kind='trace', path='local-path',
                   start=[1, 2], end=[2, 3], width=9, project='local-id')
        view = project([row], self.exercise.aliases)
        self.assertEqual(view['lines'][0]['id'], 'T01')
        for text in ('local-path', 'local-id', row['id']):
            self.assertNotIn(text, encode(view))

    async def test_tool_access_and_stale_input(self):
        fn = dict(name='banyu_pcb_context', arguments='{}')
        self.assertIn('error', await self.exercise.query(fn, None))
        client = SimpleNamespace(call_tool=AsyncMock())
        for arguments in ('{"kind":"trace"}', '{"path":"a"}', '{"path_pairs":[]}'):
            self.assertIn('error', await self.exercise.query(dict(fn, arguments=arguments), client))
        with patch('m10_task.snapshot', return_value={}):
            with self.assertRaises(ValueError):
                await self.exercise.query(fn, client)
        client.call_tool.assert_not_awaited()

    async def test_reject_truncated_or_changed_sdk_result(self):
        ctx = dict(status='available', pcbSha256=PINNED[PCB], applied=False, objects=[], total=0,
                   next_offset=None, savedEvidence=dict(freshness='unknown'))
        with patch('m10_task.snapshot', return_value=PINNED):
            for delta in (dict(next_offset=100), dict(pcbSha256='changed'), dict(applied=True)):
                reply = SimpleNamespace(isError=False, structuredContent=dict(ctx, **delta))
                client = SimpleNamespace(call_tool=AsyncMock(return_value=reply))
                with self.assertRaises(AssertionError):
                    await self.exercise.query(dict(name='banyu_pcb_context', arguments='{}'), client)

    def test_no_writes_outside_lab(self):
        with TemporaryDirectory() as root:
            with self.assertRaises(AssertionError):
                native(Path(root).resolve() / 'RailCheck', 'write', {'ids': ['x']})
            self.assertFalse(list(Path(root).iterdir()))

    async def test_correct_guess_without_reads_cannot_write(self):
        async def guess(*args):
            return encode(self.answer), [], dict(tokens=dict(total_tokens=1), elapsed=.1)

        with TemporaryDirectory() as root, patch('check_m10.exchange', guess), \
                patch('check_m10.clone') as clone, patch('check_m10.native') as native_call:
            result = await runner.trial(Path(root), 'upper-raw', self.exercise, None, True, 'test')
            self.assertEqual(result['attempts'], ['no_evidence_read'] * 2)
            self.assertFalse(result['verified'])
            clone.assert_not_called()
            native_call.assert_not_called()

    async def test_replay_rejects_changed_request(self):
        with TemporaryDirectory() as root:
            folder = Path(root) / 'upper-raw'
            folder.mkdir()
            runner.save(folder / 'plan0-0.json', dict(request='changed'))
            with patch('check_m10.native') as native_call, self.assertRaisesRegex(ValueError, 'request mismatch'):
                await runner.trial(Path(root), 'upper-raw', self.exercise, None, None, 'test')
            native_call.assert_not_called()

    def test_pairing(self):
        main, diagnostic = runner.manifest(), runner.manifest(diagnostic=True)
        self.assertEqual(main['order'], ['upper-raw', 'upper-mcp', 'lower-mcp', 'lower-raw'])
        self.assertEqual(diagnostic['order'], main['order'][2:])
        self.assertTrue(diagnostic['system'].startswith(main['system']))
        for name in ('tasks', 'keep', 'tools', 'settings', 'attempts', 'rounds', 'calls'):
            self.assertEqual(main[name], diagnostic[name])
        for _, ids in LABELS.values():
            for id_ in ids:
                self.assertNotIn(id_, encode(diagnostic))

    def test_tolerance(self):
        self.assertTrue(equivalent([12.598400000000002], [12.5984]))
        self.assertFalse(equivalent([12.5985], [12.5984]))
        self.assertFalse(equivalent([True], [1]))
        self.assertFalse(equivalent({'id': 1, 'extra': 'x'}, {'id': 1}))

    def test_review(self):
        self.assertNotIn('tools', request([], None, True))
        answer = dict(decision='stop', risk='bench test', basis='checks')
        self.assertTrue(runner.verdict(encode(answer), True))
        self.assertFalse(runner.verdict(encode(answer), False))
        self.assertTrue(runner.verdict(encode(dict(answer, decision='review')), False))
        self.assertFalse(runner.verdict(encode(dict(answer, risk='')), True))

    def test_clean_requires_completed_checks(self):
        detail = dict(state='passed', totalCount=0, failedItems=0, groups=[dict(count=0)] * 8, violations=[])
        record = dict(erc=[], drc=[], detailed=detail)
        self.assertTrue(clean(record))
        for delta in (dict(failedItems=1), dict(violations=[1]), dict(totalCount=1), dict(groups=[])):
            self.assertFalse(clean(dict(record, detailed=dict(detail, **delta))))
        self.assertFalse(clean(dict(record, erc=['issue'])))
        self.assertFalse(clean(dict(record, drc=['issue'])))
