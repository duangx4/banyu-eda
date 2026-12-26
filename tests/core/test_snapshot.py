"""M11.2 saved-project boundaries using only self-authored, temporary inputs."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.banyu.core.values import canonical_zeros, project_fingerprint
from src.banyu.easyeda.board import xy
from src.banyu.workspace import discovery, project
from src.banyu.workspace.session import Workspace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests/fixtures'))
from generate_indicators import write_project


class ValuesTest(unittest.TestCase):
    def test_m10_non_ascii_vector(self):
        files = {'pcb/灯.epcb2': '0' * 64, 'A.eprj3': 'f' * 64}
        expected = '3c49dffafdae0997520b8e04ae6f650aaf2b64812f22957be643222c14996298'
        self.assertEqual(project_fingerprint(files), expected)
        self.assertEqual(project_fingerprint(dict(reversed(files.items()))), expected)
        for invalid in ({}, None, {'A': 'F'*64}, {'b': '0'*63}):
            with self.assertRaises(ValueError):
                project_fingerprint(invalid)

    def test_units_keep_precision_and_json_normalizes_negative_zero(self):
        self.assertEqual(xy(1000, -1), (25.4, .0254))
        self.assertAlmostEqual(xy(0.1234567, 0)[0] / .0254, 0.1234567, places=14)
        data = canonical_zeros({'origin': xy(-0., 0.), 'points': [(-0., -0.000001)]})
        self.assertNotIn('-0.0,', json.dumps(data))
        self.assertEqual(json.dumps(data['origin']), '[0.0, 0.0]')
        self.assertEqual(data['points'][0][1], -0.000001)
        with self.assertRaises(ValueError):
            xy(1, float('nan'))


class ProjectTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root / '中文 测试'
        self.path = write_project(self.folder, None)
        self.sheet = next(self.folder.rglob('*.esch2'))
        self.pcb = next(self.folder.rglob('*.epcb2'))
        self.ws = Workspace(self.root)

    def test_copy_and_independent_file_changes(self):
        base = self.ws.bind(self.folder)
        twin = shutil.copytree(self.folder, self.root / 'copy')
        self.assertEqual(base['projectSha256'], self.ws.bind(twin)['projectSha256'])
        for path in (self.sheet, self.pcb):
            original = path.read_bytes()
            path.write_bytes(original + b'\n')
            changed = self.ws.bind(self.path)
            self.assertNotEqual(base['projectSha256'], changed['projectSha256'])
            self.assertEqual(base['pcbSha256'] == changed['pcbSha256'], path == self.sheet)
            path.write_bytes(original)

    def test_invalidation_latches_until_rebind(self):
        first = self.ws.bind(self.path)
        extra = self.folder / 'extra.ecfg'
        extra.write_bytes(b'{}')
        self.assertEqual(self.ws.issue()['status'], 'stale')
        extra.unlink()
        self.assertEqual(self.ws.issue()['status'], 'stale')
        self.assertEqual(first, self.ws.bind(self.path))
        self.assertIsNone(self.ws.issue())
        self.ws.clear()
        self.assertEqual(self.ws.issue()['status'], 'unbound')

    def test_missing_and_ambiguous_project(self):
        self.ws.bind(self.path)
        duplicate = self.folder / 'other.eprj3'
        duplicate.write_bytes(self.path.read_bytes())
        for selection in (self.folder, self.path):
            with self.assertRaisesRegex(ValueError, 'eprj3'):
                self.ws.bind(selection)
            self.assertIsNone(self.ws.plan)
        duplicate.unlink()
        self.sheet.unlink()
        with self.assertRaisesRegex(ValueError, 'esch2'):
            self.ws.bind(self.path)

    def test_page_header_must_match_project_even_when_filenames_match(self):
        content = self.sheet.read_text(encoding='utf8')
        self.sheet.write_text(content.replace('m11-sheet', 'other-page'), encoding='utf8')
        with self.assertRaisesRegex(ValueError, '页身份'):
            self.ws.bind(self.path)

    def test_conflicting_profile_and_unsupported_multiplicity(self):
        original = self.path.read_bytes()
        for key in ('boards', 'schematics', 'sheets', 'pcbs'):
            for multiple in (False, True):
                with self.subTest(key=key, multiple=multiple):
                    doc = json.loads(original)
                    items = doc['profile'][key]
                    if multiple:
                        items['extra'] = {'uuid': 'extra'}
                    else:
                        next(iter(items.values()))['uuid'] = 'other'
                    self.path.write_text(json.dumps(doc), encoding='utf8')
                    with self.assertRaisesRegex(ValueError, key):
                        self.ws.bind(self.path)
                    self.assertIsNone(self.ws.project)

    def test_schematic_config_cross_check(self):
        self.assertEqual(project.observation_snapshot(self.path)[0]['schematicSource'], 'profile_only')
        config = self.sheet.with_suffix('.ecfg')
        valid = ('{"type":"DOCHEAD"}||{"docType":"SCH","uuid":"m11-schematic"}|\n'
                 '{"type":"META","id":"META"}||{"board":"m11-board"}|')
        config.write_text(valid, encoding='utf8')
        self.assertEqual(project.observation_snapshot(self.path)[0]['schematicSource'], 'profile_and_config')
        for field in ('m11-schematic', 'm11-board'):
            config.write_text(valid.replace(field, 'other'), encoding='utf8')
            with self.assertRaisesRegex(ValueError, '原理图配置'):
                self.ws.bind(self.path)

    def test_mid_read_save_rejected(self):
        read = project.read_observation

        def during_parse(data):
            self.sheet.write_bytes(self.sheet.read_bytes() + b'\n')
            return read(data)

        with patch.object(project, 'read_observation', during_parse):
            with self.assertRaisesRegex(ValueError, '改变|变化'):
                self.ws.bind(self.path)
        self.assertIsNone(self.ws.project)

    def test_scope_and_traversal(self):
        self.ws.bind(self.folder)
        for path in (self.root.parent, self.folder / '..' / self.folder.name):
            with self.assertRaises(ValueError):
                self.ws.bind(path)
            self.assertEqual(self.ws.issue()['status'], 'unbound')

    def test_link_rejected(self):
        link = self.folder / 'outside'
        outside = self.root / 'other'
        outside.mkdir()
        try:
            link.symlink_to(outside, target_is_directory=True)
        except OSError:
            if sys.platform != 'win32':
                raise
            # Directory junctions work without the Windows symlink privilege.
            subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
                            'New-Item -ItemType Junction -Path $env:TEST_LINK -Target $env:TEST_TARGET'],
                           env=dict(os.environ, TEST_LINK=str(link), TEST_TARGET=str(outside)),
                           check=True, capture_output=True)
            self.assertTrue(link.is_junction())
        with self.assertRaisesRegex(ValueError, '链接'):
            self.ws.bind(self.path)
        self.assertEqual(discovery.overview(self.root)['skippedLinks'], 1)

    def test_scan_errors_are_not_empty_workspaces(self):
        def restricted(root, onerror, **kwargs):
            onerror(PermissionError('test'))
            return iter(())

        with patch.object(discovery.os, 'walk', restricted):
            info = discovery.overview(self.root)
        self.assertEqual((info['workspaceState'], info['scanErrors']), ('partial', 1))

    def test_only_core_and_declared_geometry_dependency(self):
        minimal = self.root / 'standalone'
        shutil.copytree(ROOT / 'src/banyu', minimal / 'banyu', ignore=shutil.ignore_patterns('__pycache__'))
        code = """
import sys
sys.path.insert(0, '.')
from banyu.workspace.session import Workspace
from banyu.workspace.discovery import overview
ws = Workspace(sys.argv[1])
assert overview(ws.root)['count'] == 1
assert ws.bind(ws.root)['parts'] == 5
assert ws.issue() is None
assert not any(k.startswith(('tools.', 'pcb_layout', 'pcb_spacing', 'numba', 'mcp.')) for k in sys.modules)
"""
        before = {p: sha256(p.read_bytes()).digest() for p in self.folder.rglob('*') if p.is_file()}
        subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', '-c', code, str(self.folder)],
                       cwd=minimal, check=True, timeout=30)
        self.assertEqual(before, {p: sha256(p.read_bytes()).digest()
                                  for p in self.folder.rglob('*') if p.is_file()})
