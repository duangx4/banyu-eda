from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.banyu.review import changes
from src.banyu.workspace.session import Workspace


class CopyTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        generator = Path(__file__).resolve().parents[1] / 'fixtures/generate_indicators.py'
        self.projects = runpy.run_path(str(generator))['generate'](self.root)
        self.ws = Workspace(self.root)
        self.ws.bind('widen-5v')

    def test_save_during_comparison(self):
        original = changes._diff
        for side in ('baseline', 'widen-5v'):
            def interrupt(*args):
                result = original(*args)
                with self.projects[side].open('ab') as stream:
                    stream.write(b'\n')
                return result

            with patch.object(changes, '_diff', side_effect=interrupt):
                result = changes.compare_copy(self.ws, 'baseline')
            self.assertEqual(result['status'], 'stale')
            self.assertNotIn('changes', result)
            self.assertTrue(result['pauseHandoff'])
            self.assertEqual(self.ws.invalid, None if side == 'baseline' else 'stale')

    def test_bom_changed_during_comparison(self):
        original = changes._diff

        def interrupt(*args):
            result = original(*args)
            (self.root / 'baseline/BOM.csv').write_bytes(b'new')
            return result

        with patch.object(changes, '_diff', side_effect=interrupt):
            self.assertEqual(changes.compare_copy(self.ws, 'baseline')['status'], 'stale')

    def test_history_is_not_hidden_by_a_width_change(self):
        pcb = self.root / 'widen-5v/pcb/Indicators.epcb2'
        with pcb.open('ab') as stream:
            stream.write(b'{"type":"COMMENT","id":"extra"}||{"text":"later removed"}|\n')
            stream.write(b'{"type":"COMMENT","id":"extra"}|||\n')
        self.ws.bind('widen-5v')
        result = changes.compare_copy(self.ws, 'baseline')
        self.assertEqual(result['count'], 1)
        self.assertEqual(result['unresolvedFiles'], ['pcb/Indicators.epcb2'])

    def test_different_scopes_and_truncation(self):
        pcb = self.root / 'widen-5v/pcb/Indicators.epcb2'
        with pcb.open('a', encoding='utf8') as stream:
            for i in range(104):
                stream.write('{"type":"COMMENT","id":"extra-%d"}||{"text":"x"}|\n' % i)
        self.ws.bind('widen-5v')
        result = changes.compare_copy(self.ws, 'baseline')
        self.assertEqual(result['count'], 105)
        self.assertTrue(result['truncated'])
        self.assertEqual(len(result['changes']), 100)
        self.assertEqual(result['groups']['traces']['count'], 1)
        self.assertEqual(result['groups']['other']['count'], 104)
