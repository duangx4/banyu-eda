"""Public offline checks. No EDA, model account or private archive required."""
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import banyu as app

REQUEST = '检查电源线的直角，给我一个改法'


def measurements(plan, tools):
    result = dict(pcbSha256='base', gerberSha256='exports')
    if 'angles' in tools:
        result['angles'] = dict(right=[1, 2, 3] if plan['board'] == 'C.10' else [], acute=[])
        result['recipe'] = dict(baseline='base')
    if 'mask' in tools:
        result['mask'] = dict(vias=208, sides={s: dict(overlaps=0) for s in ('top', 'bottom')}, pasteHits=0)
    if 'reference' in tools:
        result['reference'] = [dict(net=f'N{i}', layer=1, gapMm=0, gapMm2=0) for i in range(107)]
    return result


class BoardTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        for module in (app, app.review):
            self.enterContext(patch.object(module, 'RUNS', self.root))
        self.read = self.enterContext(patch.object(app, 'inspect', side_effect=measurements))
        self.worker = self.enterContext(patch.object(app, 'worker', side_effect=AssertionError('unexpected edit')))

    def test_missing_or_unsupported_input_stops_before_inspection(self):
        for board, text, status in [(None, REQUEST, 'clarify'), ('C.10', '帮我改一下', 'clarify'),
                ('C.10', '在 C.11 上' + REQUEST, 'clarify'), ('555-B', '检查参考铜', 'unsupported'),
                ('C.10', '覆盖原工程' + REQUEST, 'unsupported'), ('C.10', '只改 USB_5V 电源线直角', 'unsupported')]:
            self.assertEqual(app.assess(board, text)['status'], status)
        self.read.assert_not_called()

    def test_no_hits_and_read_only_have_no_approval(self):
        for board, text in [('C.10', '只读，' + REQUEST), ('C.11', REQUEST), ('555-B', '查一下锐角')]:
            folder, result = app.prepare(board, text)
            self.assertEqual(result['status'], 'reviewed')
            self.assertEqual([s['tool'] for s in result['steps']], ['angles'])
            self.assertFalse((folder/'review.json').exists())
            self.assertNotIn('plan', result)

    def test_reordered_checks_and_no_repeats_or_omissions(self):
        def choose(*names):
            return lambda plan, call: [call(n) for n in names]
        result = app.assess('C.10', REQUEST, choose('angles', 'mask', 'reference'))
        self.assertEqual(result['status'], 'awaiting_confirmation')
        for args in [(), ('angles',), ('mask',), ('angles', 'angles'), ('approve',),
                     ('angles', 'mask', 'reference', 'mask')]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                app.assess('C.10', REQUEST, choose(*args))

    def test_baseline_switch_mid_check(self):
        self.read.side_effect = [measurements(dict(board='C.10'), ['angles']), {'pcbSha256': 'changed'}]
        with self.assertRaisesRegex(ValueError, '基线'):
            app.assess('C.10', REQUEST)

    def test_reject_once_and_reject_tampered_review(self):
        folder, report = app.prepare('C.10', REQUEST)
        code = report['reviewSha256'][:12]
        self.assertEqual(app.confirm(code, reject=True)['stage'], 'rejected')
        with self.assertRaises(FileExistsError):
            app.confirm(code, reject=True)
        record = app.read_json(folder/'review.json')
        app.save(folder/'review.json', dict(record, request='改动'))
        with self.assertRaises(ValueError):
            app.confirm(code, reject=True)

    def test_changed_implementation_and_incomplete_delivery(self):
        folder, report = app.prepare('C.10', REQUEST)
        with patch.object(app, 'implementation', return_value='changed'):
            result = app.confirm(report['reviewSha256'], test=True)
            self.assertEqual(result['stage'], 'revalidate')
            self.worker.assert_not_called()
        folder, report = app.prepare('C.10', REQUEST)
        self.worker.side_effect = None
        result = app.confirm(report['reviewSha256'], test=True)
        self.assertFalse(result['passed'])
        self.assertEqual(result['stage'], 'verify')
        self.assertEqual(result['source'], 'agent-test')

    def test_wrong_net_or_added_gap_blocks_delivery(self):
        before = measurements(dict(board='C.10'), app.TOOLS)
        after = dict(deepcopy(before), angles=dict(right=[]), pcbSha256='new')
        candidate = self.root/'candidate'
        candidate.mkdir()
        archive = candidate/'BanyuX1-RevC.11.zip'
        archive.write_bytes(b'fixture')
        reopened = self.root/('X1-C-unpacked-'+'a'*32)
        reopened.mkdir()
        audit = dict(archiveSha256=app.sha256(archive.read_bytes()).hexdigest(), sessionsClosed=4,
                     nativeFilesMatched=True, bomMatched=True, manufacturingFilesMatched=16, pasteViaOverlaps=0)
        checks = dict(pins=356, components=99, nets=73, vias=208, erc=0, strictDrc=0, groups=[dict(count=0)]*8,
                      files={'PCB1.epcb2': 'new'})
        app.save(reopened/'reopen.json', audit)
        app.save(reopened/'verification.json', checks)
        app.save(candidate/'power-bends-result.json', dict(pcbSha256='new', baselinePcbSha256='base', newAcute=0,
                 adjacent=dict(comparedNetLayers=107), fullWidth=dict(comparedNetLayers=107)))
        for change in [{}, {'net':'wrong'}, {'gapMm':.01}, {'gapMm2':.0001}]:
            evidence = deepcopy(after)
            evidence['reference'][0].update(change)
            app.save(candidate/'cycle.json', dict(after=evidence, checks=checks, audit=audit, reopened=reopened.name))
            if change:
                with self.assertRaisesRegex(ValueError, '参考铜'):
                    app.verify_delivery(candidate, before)
            else:
                self.assertEqual(app.verify_delivery(candidate, before)['rightAfter'], 0)
