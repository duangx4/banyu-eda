"""Run using the installed bundle's venv. No live Harness settings are used."""
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

CFG = runpy.run_path(str(Path(__file__).with_name('configure.py')))
configure = CFG['configure']
split_block = CFG['split_block']


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix='banyu-test-')
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.profile = self.home / 'profiles' / 'desktop'
        self.profile.mkdir(parents=True)
        self.file = self.profile / 'cordis.patch.yml'
        self.space = self.home / '工程 (1)'
        self.space.mkdir()
        stub = patch.dict(configure.__globals__, probe=AsyncMock())
        stub.start()
        self.addCleanup(stub.stop)

    def install(self):
        configure('install', self.profile, str(self.space))

    def backups(self):
        return list(self.profile.glob('*.bak'))

    def test_reinstall_rebind_and_remove(self):
        user = '# 人工配置\r\n- id: unrelated\r\n  config:\r\n    cwd: !!js process.cwd()\r\n'.encode('utf-8-sig')
        self.file.write_bytes(user)
        self.install()
        registered = self.file.read_bytes()
        self.assertTrue(registered.startswith(user))
        self.assertEqual(self.backups()[0].read_bytes(), user)
        self.install()
        configure('check', self.profile, '')
        self.assertEqual(len(self.backups()), 1)
        self.assertEqual(self.file.read_bytes(), registered)
        configure('install', self.profile, str(self.home))
        rest, row = split_block(self.file.read_text(encoding='utf-8-sig'))
        self.assertEqual(row['config']['args'][-1], str(self.home))
        self.assertNotIn('banyu', rest)
        configure('remove', self.profile, '')
        self.assertEqual(self.file.read_bytes(), user)

    def test_new_and_empty_list(self):
        self.install()
        self.assertEqual(self.backups(), [])
        configure('remove', self.profile, '')
        self.assertEqual(self.file.read_text(), '[]\n')
        self.file.write_text('# keep this\n[]\n', encoding='utf-8')
        self.install()
        self.assertTrue(self.file.read_text(encoding='utf-8').startswith('# keep this\n'))

    def test_manual_registration_and_broken_yaml_are_untouched(self):
        for raw in (b'- insert: [{config: {serverName: banyu}}]\n', b'- id: mcp-banyu-m7\n',
                    b'- insert: [\n', b'config: {}\n', b'- id: unclosed\n...\n'):
            self.file.write_bytes(raw)
            with self.assertRaises(ValueError):
                self.install()
            self.assertEqual(self.file.read_bytes(), raw)
            self.assertEqual(self.backups(), [])

    def test_home_conflict(self):
        (self.home / 'cordis.patch.yml').write_text('- insert: [{config: {serverName: banyu}}]')
        with self.assertRaises(ValueError):
            self.install()
        self.assertFalse(self.file.exists())

    def test_on_probe_error_no_patch_is_written(self):
        with patch.dict(configure.__globals__, probe=AsyncMock(side_effect=ValueError('test failure'))):
            with self.assertRaisesRegex(ValueError, 'test failure'):
                self.install()
        self.assertFalse(self.file.exists())
        self.assertFalse(self.backups())

    def test_edited_block_is_preserved(self):
        self.install()
        raw = self.file.read_bytes().replace(b'transport: stdio', b'transport: changed')
        self.file.write_bytes(raw)
        with self.assertRaises(ValueError):
            self.install()
        with self.assertRaises(ValueError):
            configure('remove', self.profile, '')
        self.assertEqual(raw, self.file.read_bytes())


if __name__ == '__main__':
    unittest.main()
