import shutil
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import j2_review as j2
from compare_j2 import check_fixture

CASES = j2.read_json(j2.HERE / 'j2_cases.json')
TEXT, ARGS, _ = CASES['ready']


class J2Tests(unittest.TestCase):
    def setUp(self):
        j2.RUNS.mkdir(exist_ok=True)
        root = self.enterContext(TemporaryDirectory(dir=j2.RUNS, prefix='omp-preview-j2-'))
        self.folder = Path(root) / 'ready'
        self.enterContext(patch.object(j2.connector, 'run', side_effect=AssertionError('Unexpected write')))
        self.doctor = self.enterContext(patch.object(j2.base, 'cli', return_value={'connected': False}))

    def ready(self):
        result = j2.prepare(self.folder, TEXT, ARGS)
        self.assertFalse(result['preview']['physicalApproval'])
        self.assertEqual(result['preview']['clearance']['signedGapMm'], 1)
        self.doctor.assert_not_called()
        return result['reviewSha256']

    def test_blocked_inputs_cannot_create_review(self):
        for name in ('clarify', 'reversed', 'interference'):
            text, args, status = CASES[name]
            result = j2.prepare(self.folder, text, args)
            self.assertEqual(status, result['status'])
            self.assertNotIn('reviewSha256', result)
            self.assertFalse(self.folder.exists())
        self.doctor.assert_not_called()

    def test_reversed_report_must_identify_both_pads_in_both_netlists(self):
        preview = j2.evaluate(*CASES['reversed'][:2])['preview']
        first = dict(pad='J2.1', expected='BAT', schematic='GND', pcb='GND')
        second = dict(pad='J2.2', expected='GND', schematic='BAT', pcb='BAT')
        case = dict(accepted=False, clearance=preview['clearance'], polarityMismatches=[first, second])
        check_fixture(case, preview, False)
        for wrong in [[first], [first, first], [dict(first, schematic='BAT'), second], [first, dict(second, pcb='GND')]]:
            with self.subTest(report=wrong), self.assertRaises(ValueError):
                check_fixture(dict(case, polarityMismatches=wrong), preview, False)

    def test_interference_report_must_preserve_wall_and_decision(self):
        preview = j2.evaluate(*CASES['interference'][:2])['preview']
        case = dict(accepted=False, clearance=preview['clearance'], polarityMismatches=[])
        check_fixture(case, preview, False)
        for wrong in [dict(case, accepted=True), dict(case, clearance=j2.evaluate(TEXT, ARGS)['preview']['clearance'])]:
            with self.assertRaises(ValueError):
                check_fixture(wrong, preview, False)

    def test_reference_and_order_independent_in_fixture(self):
        text = '构造工况，把 J2 改为侧插，PHR-2，+Y 内壁距离 Pin1 13.75 毫米，Pin2=GND，Pin1=BAT。'
        for y, expected in [(13.75, 'awaiting_confirmation'), (13.749, 'blocked'), (13.25, 'blocked')]:
            result = j2.evaluate(text.replace('13.75', str(y)), dict(ARGS, wallYmm=y))
            self.assertEqual(result['status'], expected)
            self.assertNotIn('intrusionMm', result['preview']['clearance'])

    def test_unknowns_and_contradictions_never_become_fixture_consent(self):
        for text in (TEXT.replace('测试工况，', ''), TEXT.replace('J2', 'J21'), TEXT + '直接写入',
                     TEXT.replace('+Y', '-Y'), TEXT.replace('mm', 'cm'), TEXT + '1脚接GND', CASES['clarify'][0]):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    j2.prepare(self.folder, text, ARGS)
                self.assertEqual(j2.evaluate(text, None)['status'], 'clarify')
        self.assertFalse(self.folder.exists())

    def test_raw_arguments_and_baseline_are_both_required(self):
        for args in (dict(ARGS, pin1='GND'), dict(ARGS, wallYmm=100), dict(ARGS, approve=True), None):
            with self.assertRaises(ValueError):
                j2.prepare(self.folder, TEXT, args)
        with patch.object(j2.base, 'j2_pins', side_effect=[j2.base.EXPECTED_PINS, {'J2.1': 'GND'}]):
            with self.assertRaises(ValueError):
                j2.prepare(self.folder, TEXT, ARGS)
        self.assertFalse(self.folder.exists())

    def test_wrong_digest_copy_rejection_and_replay(self):
        token = self.ready()
        other = self.folder.with_name('other')
        shutil.copytree(self.folder, other)
        for folder, signature in [(self.folder, '0'*64), (other, token)]:
            with self.assertRaises(ValueError):
                j2.decide(folder, signature, approve=True)
        self.assertEqual(j2.decide(self.folder, token, approve=False)['stage'], 'rejected')
        with self.assertRaises(FileExistsError):
            j2.decide(self.folder, token, approve=True)
        self.doctor.assert_not_called()

    def test_stale_implementation_cannot_reach_editor(self):
        token = self.ready()
        with patch.object(j2, 'inputs', return_value={}):
            report = j2.decide(self.folder, token, approve=True)
        self.assertFalse(report['passed'])
        self.assertEqual(report['stage'], 'revalidate')
        self.doctor.assert_not_called()

    def test_editor_unavailable_consumes_one_approval(self):
        token = self.ready()
        self.assertFalse(j2.decide(self.folder, token, approve=True)['passed'])
        with self.assertRaises(FileExistsError):
            j2.decide(self.folder, token, approve=True)
        self.doctor.assert_called_once_with('doctor')
