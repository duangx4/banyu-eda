import json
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

    def _native_save(self, *, append=False, geometry=False, source=False, unknown=False):
        pcb_name = 'pcb/Indicators.epcb2'
        for name, stamp, client in (('baseline', 1700000000000, 'a' * 16),
                                    ('widen-5v', 1700000000001, 'b' * 16)):
            changed = name != 'baseline'
            pcb = self.root / name / pcb_name
            profile = self.projects[name]
            data = json.loads(profile.read_bytes())
            pcb_entry = data['profile']['pcbs']['m11-pcb']
            pcb_entry.update(version=str(stamp), updateTime=stamp)
            if changed and unknown:
                data['profile']['unknown'] = True
            profile.write_bytes((json.dumps(data, indent=2) + '\n').encode())

            def encode(header, body):
                return f'{json.dumps(header)}||{json.dumps(body)}|\n'

            lines = pcb.read_text(encoding='utf-8').splitlines(keepends=True)
            for index, line in enumerate(lines):
                head, body = line.rstrip('\n').removesuffix('|').split('||', 1)
                header, obj = json.loads(head), json.loads(body)
                if obj.get('docType') == 'PCB':
                    obj.update(client=client, version=str(stamp), updateTime=stamp)
                    lines[index] = encode(header, obj)
                if changed and append and header.get('id') == 'trace-5v-feed':
                    update = encode(dict(header, ticket=1002), obj)
                    # Keep the original historical bytes, including field order and spacing.
                    lines[index] = line.replace('"width":10', '"width":6')
            lines.append(encode(dict(type='POUR', id='fill-source', ticket=1000),
                                dict(layerId=2 if changed and source else 1)))
            lines.append(encode(dict(type='POURED', id='["POURED","fill-source"]', ticket=1001),
                                dict(pourFill=[dict(id=client, strokeWidth=1, fill=False,
                                                    path=[[0, 0, 'L', 2 if changed and geometry else 1, 1]])])))
            if changed:
                if append:
                    lines.append(update)
                else:
                    lines[-1] = lines[-1].removesuffix('|\n')
            pcb.write_bytes(''.join(lines).encode())
        self.ws.bind('widen-5v')
        return changes.compare_copy(self.ws, 'baseline')

    def test_native_save_separates_copper_geometry_from_generated_ids(self):
        result = self._native_save(geometry=True)
        self.assertEqual(result['unresolvedFiles'], [])
        self.assertEqual([row['group'] for row in result['changes']], ['traces', 'copper'])
        copper = result['changes'][1]
        self.assertNotEqual(copper['before']['sha256'], copper['after']['sha256'])
        self.assertTrue(copper['geometryChanged'])
        self.assertEqual({row['kind'] for row in result['saveEffects']},
                         {'DOCHEAD', 'POURED', 'pcb_profile', 'final_record_terminator'})
        pcb = self.root / 'widen-5v/pcb/Indicators.epcb2'
        raw = pcb.read_bytes()
        pcb.write_bytes(raw.replace(b'"id": "bbbbbbbbbbbbbbbb"', b'"id": "cccccccccccccccc"'))
        self.assertNotEqual(raw, pcb.read_bytes())
        self.ws.bind('widen-5v')
        resaved = changes.compare_copy(self.ws, 'baseline')
        self.assertEqual(resaved['unresolvedFiles'], [])
        self.assertEqual(resaved['changes'], result['changes'])
        self.assertNotEqual(resaved['saveEffects'], result['saveEffects'])

    def test_native_save_can_append_one_width_update(self):
        result = self._native_save(append=True)
        self.assertEqual(result['unresolvedFiles'], [])
        self.assertEqual([row['group'] for row in result['changes']], ['traces'])
        self.assertIn('width_history', [row['kind'] for row in result['saveEffects']])
        pcb = self.root / 'widen-5v/pcb/Indicators.epcb2'
        with pcb.open('ab') as stream:
            stream.write(b'{"type":"COMMENT","ticket":1003,"id":"x"}||{"text":"new"}|\n'
                         b'{"type":"COMMENT","ticket":1004,"id":"x"}|||\n')
        self.ws.bind('widen-5v')
        self.assertEqual(changes.compare_copy(self.ws, 'baseline')['unresolvedFiles'],
                         ['pcb/Indicators.epcb2'])

    def test_native_save_does_not_mask_changed_pour_source(self):
        result = self._native_save(source=True)
        self.assertEqual(result['unresolvedFiles'], ['pcb/Indicators.epcb2'])
        self.assertNotIn('copper', [row['group'] for row in result['changes']])

    def test_native_save_does_not_mask_other_project_metadata(self):
        result = self._native_save(unknown=True)
        self.assertEqual(result['unresolvedFiles'], ['Indicators.eprj3', 'pcb/Indicators.epcb2'])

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
