from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import runpy
import unittest

from src.banyu.verification.track_width import compare, inspect
from tools.boardkit.test_m10_tracks import board


class WidthTests(unittest.TestCase):
    def test_four_cell_counts(self):
        inactive = board()
        unused = board(minimum=3)['rules'][0]
        inactive['rules'].append(dict(unused, ruleName='inactive', ruleState='NORMAL'))
        for candidate, expected in [(board(8, 8), (2, 2, 0, 0)), (board(minimum=3), (2, 0, 2, 0)),
                                    (board(8, 4, 3), (2, 0, 1, 0)), (board(8, 4), (2, 2, 1, 1)),
                                    (inactive, (2, 2, 2, 2))]:
            result = compare(board(), candidate)
            self.assertEqual(tuple(result['counts'][k] for k in ('oldOld', 'oldNew', 'newOld', 'newNew')), expected)
            self.assertFalse(result['wholeBoardAccepted'])
            self.assertEqual(result['source'], 'saved_estimate')

    def test_raw_width_below_display_precision(self):
        result = compare(board(), board(4.999999999, 5))
        self.assertEqual(result['candidateViolations']['underOriginalLimit'], ['A'])

    def test_region_class_and_overrides(self):
        original = board()
        for reason in ('net_classes', 'region_override', 'layer_override', 'changed_path_net_or_lock'):
            candidate = deepcopy(original)
            if reason == 'net_classes':
                candidate['netClasses'] = ['power']
            elif reason == 'region_override':
                candidate['objects'].append(dict(kind='constraint'))
            elif reason == 'layer_override':
                candidate['rules'][0]['ruleContext']['track']['content'].append(dict(layerId=2))
            else:
                candidate['objects'][0]['end'][1] += .00001
            with self.assertRaisesRegex(ValueError, reason):
                compare(original, candidate)

    def test_bad_record_never_falls_back(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            generate = Path(__file__).resolve().parents[1] / 'fixtures/generate_indicators.py'
            runpy.run_path(str(generate))['generate'](root)
            current = root / 'widen-5v'
            self.assertEqual(inspect(root, current, 'baseline', None, None)['source'], 'saved_estimate')
            record = root / 'local.track-cross.json'
            for content in ('{}', '{"cells":{},"cells":{}}', 'null'):
                record.write_text(content)
                result = inspect(root, current, 'baseline', record.name, None)
                self.assertEqual(result['status'], 'unknown')
                self.assertNotIn('source', result)
