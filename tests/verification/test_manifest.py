import json
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.banyu.reader import Reader
from src.banyu.verification import manifest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'fixtures/verification'))
from sample import delivery, write


class ManifestTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.original = self.root / 'original'
        delivery(self.original)
        self.folder = self.root / '交付 副本'
        copytree(self.original, self.folder)
        self.reader = Reader(self.root)
        self.bind()

    def bind(self):
        self.assertEqual(self.reader.open_project(self.folder / 'project')['status'], 'bound')

    def check(self, expected='unverified', stage=None, *, rebuild=True):
        if rebuild:
            write(self.folder / 'manifest.json', manifest.build_manifest(self.folder))
        result = self.reader.inspect_verification(None, None, None, self.folder.name + '/manifest.json')
        self.assertEqual(result['status'], expected, result)
        if stage:
            self.assertEqual(result['stage'], stage, result)
        if 'stage' in result:
            self.assertFalse(result['fabricationApproved'] or result['sourceAuthenticated'] or result['applied'])
            self.assertEqual(result['polarity'], 'unknown')
        return result

    def edit(self, file, *keys, value):
        path = self.folder / file
        row = data = json.loads(path.read_bytes())
        for key in keys[:-1]:
            row = row[key]
        row[keys[-1]] = value
        write(path, data)

    def test_relocated_revision_and_design(self):
        result = self.check('consistent', 'complete', rebuild=False)
        self.assertEqual(result['scope'], 'matched_saved_changes')
        for value in result['rounds'].values():
            self.assertEqual(value['exports']['logicalPins'], 11)
        self.folder = self.root / 'new'
        delivery(self.folder, create=True)
        self.bind()
        self.assertEqual(self.check('consistent')['scope'], 'design_exports_only')

    def test_no_reopen_and_missing_delivery_files(self):
        for key in sorted(manifest.FILES):
            with self.subTest(key=key):
                path = self.folder / key
                path.unlink()
                self.assertIn(key, self.check('unavailable', 'evidence', rebuild=False)['message'])
                path.write_bytes((self.original / key).read_bytes())

    def test_reused_session_and_conflicting_clock(self):
        for key in ('session', 'report'):
            self.edit('checks/reopen/' + key + '.json', 'sessionId', value='test-first')
        self.assertIn('独立重开', self.check(stage='reopen')['message'])
        self.edit('checks/first/session.json', 'closedAt', value=1800000003000)
        for key in ('session', 'report'):
            self.edit('checks/reopen/' + key + '.json', 'sessionId', value='other')
        self.check(stage='reopen')

    def test_failed_missing_skipped_or_replaced_checks(self):
        name = 'checks/reopen/report.json'
        for keys, value in [(('detailed', 'groups'), []), (('detailed', 'groups', 0, 'name'), 'Physical Error'),
                            (('detailed', 'groups', 1, 'count'), 1), (('detailed', 'skippedItems'), ['Connection']),
                            (('detailed', 'failedItems'), 1), (('erc',), [{}]), (('passed',), False),
                            (('runId',), 'another'), (('pcbSha256',), '1'*64), (('detailed', 'checkedAt'), 3)]:
            with self.subTest(keys=keys):
                self.edit(name, *keys, value=value)
                self.check(stage='reopen')
                (self.folder / name).write_bytes((self.original / name).read_bytes())

    def test_stale_and_transplanted(self):
        self.edit('checks/first/report.json', 'phase', value='reopen')
        self.assertEqual(self.check('stale', rebuild=False)['mismatches'], ['checks/first/report.json'])
        self.check(stage='first')
        self.edit('manifest.json', 'identity', 'sheetId', value='another')
        self.check('unavailable', 'manifest', rebuild=False)
        next((self.folder / 'project').rglob('*.esch2')).write_bytes(b'changed')
        self.check('stale', rebuild=False)

    def test_same_exports_cannot_override_spec_or_saved_value(self):
        for name in ('reports/BOM.csv', 'checks/first/BOM.csv', 'checks/reopen/BOM.csv'):
            path = self.folder / name
            path.write_bytes(path.read_bytes().replace(b'680 ', b'820 '))
        self.check(stage='design')
        self.edit('spec.json', 'parts', 'R2', 'bom', 'Value', value='820 Ω')
        self.assertIn('R2', self.check(stage='design')['message'])

    def test_bad_net_quantity_footprint_and_part(self):
        self.edit('checks/first/sch.json', 'components', 'D1', 'pinInfoMap', '1', 'net', value='GND')
        self.check(stage='first')
        name = 'checks/first/sch.json'
        (self.folder / name).write_bytes((self.original / name).read_bytes())
        name = 'checks/reopen/BOM.csv'
        for old, new in [(b'R1,1,', b'R1,2,'), (b'fixture-resistor', b'0603'), (b'test-D1', b'wrong')]:
            (self.folder / name).write_bytes((self.original / name).read_bytes().replace(old, new))
            self.check(stage='reopen')

    def test_netlist_parameter_and_disk_substitution(self):
        self.edit('checks/reopen/pcb.json', 'components', 'R1', 'props', 'Value', value='10k')
        self.assertIn('R1', self.check(stage='reopen')['message'])
        path = next((self.folder / 'project').rglob('*.esch2'))
        path.write_bytes(path.read_bytes() + b'\n')
        self.bind()
        self.check('stale', 'manifest')

    def test_timeout_and_stale_save(self):
        self.edit('checks/first/session.json', 'outcome', value='timeout')
        self.check(stage='first')
        self.edit('checks/first/session.json', 'outcome', value='completed')
        self.edit('changes.json', 'baseProjectSha256', value=self.reader.bound.plan['projectSha256'])
        self.check(stage='scope')

    def test_wrong_branch_even_with_zero_reported_errors(self):
        self.folder = self.root / 'wrong'
        delivery(self.folder, wrong=True)
        self.bind()
        result = self.check(stage='scope')
        self.assertEqual(result['rounds']['reopen']['drcTotal'], 0)
        self.assertIn('实际差异', result['message'])

    def test_missing_or_changed_baseline(self):
        self.edit('spec.json', 'baseline', value=None)
        self.assertEqual(self.check()['scope'], 'missing_baseline')
        self.edit('spec.json', 'baseline', value='original')
        path = next((self.folder / 'original').rglob('*.esch2'))
        path.write_bytes(path.read_bytes() + b'\n')
        self.check(stage='scope')

    def test_paths_and_duplicate_fields(self):
        for value in ('../original/original', 'C:/board', '/outside', './project', 'project'):
            self.edit('spec.json', 'baseline', value=value)
            self.check(stage='scope')
        self.edit('manifest.json', 'evidence', '../outside.json', value='1'*64)
        self.check('stale', rebuild=False)
        write(self.folder / 'manifest.json', '{"schema":1,"schema":2}')
        self.check('unavailable', 'manifest', rebuild=False)

    def test_optional_track_only_indexes_bytes(self):
        record = self.folder / 'reports/width.track-cross.json'
        write(record, {'format': 'not-a-track-report'})
        self.assertEqual(self.check('consistent')['track'], 'separate_check')
        self.assertEqual(self.reader.inspect_verification('交付 副本/original',
                         '交付 副本/reports/width.track-cross.json', None)['reason'], 'record_format')
        write(record, {})
        self.check('stale', rebuild=False)

    def test_change_during_inspection(self):
        original = manifest.compare_exports
        def replace(*args, **kwargs):
            result = original(*args, **kwargs)
            write(self.folder / 'reports/review.md', 'replaced')
            return result
        with patch.object(manifest, 'compare_exports', replace):
            self.check('stale', 'recheck')
