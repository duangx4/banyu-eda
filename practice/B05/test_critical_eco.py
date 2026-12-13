"""Layer 9 artwork must follow the requested part without moving a neighbouring frame."""
import json
import unittest

from critical_eco import legend, line_coverage, update_assembly
from reopen_eco import plot_commands


class PlotTest(unittest.TestCase):
    def test_only_renumbering_and_unused_apertures_are_ignored(self):
        original = b'%ADD10C,1.2*%\n%ADD11C,1.3*%\nG54D10*\nX1Y2D03*'
        other = b'%ADD18C,1.1*%\n%ADD19C,1.2*%\nG54D19*\nX1Y2D03*'
        self.assertEqual(list(plot_commands(original)), list(plot_commands(other)))
        for key, value in [(b'1.2', b'1.21'), (b'D10*', b'D11*'), (b'X1', b'X2'), (b'D03', b'D02')]:
            self.assertNotEqual(list(plot_commands(original)), list(plot_commands(original.replace(key, value))))

    def test_rejects_unsupported_or_ambiguous_apertures(self):
        for raw in (b'G54D10*', b'%ADD10C,1*%\n%ADD10C,2*%', b'D10*', b'%ADD10*%'):
            with self.assertRaises(ValueError):
                list(plot_commands(raw))


class CoverageTest(unittest.TestCase):
    def test_collinear_split_at_pad(self):
        line = ('CAN_H', 1, 3.2, 21.3, 6.5, 18, .14)
        pieces = [('CAN_H', 1, 3.2, 21.3, 4.00168, 20.49832, .14),
                  ('CAN_H', 1, 6.5, 18, 4.00168, 20.49832, .14)]
        self.assertEqual(line_coverage([line]), line_coverage(pieces))
        for bad in (pieces[:1], pieces + pieces, [], [('CAN_L', *line[1:])],
                    [('CAN_H', 2, *line[2:])], [(*line[:-1], .15)],
                    [(*pieces[0][:4], 4.00169, 20.49832, .14), pieces[1]]):
            self.assertNotEqual(line_coverage([line]), line_coverage(bad))


def record(kind, data):
    return (json.dumps({'type': kind}) + '||' + json.dumps(data) + '|\n').encode()


class ArtworkTest(unittest.TestCase):
    def setUp(self):
        self.label = {'layerId': 9, 'text': 'R29', 'x': 10, 'y': 8}
        self.box = {'layerId': 9, 'path': [8, 10, 'L', 12, 10, 12, 6, 8, 6, 8, 10]}
        self.mark = legend([('STRING', self.label), ('POLY', self.box)], 'R29', [4, 21.25, 270])
        self.prefix = record('DOCHEAD', {'docType': 'FOOTPRINT'}) + record('POLY', self.box)
        self.prefix += record('DOCHEAD', {'docType': 'PCB'}) + record('POLY', {**self.box, 'layerId': 11})
        self.body = record('STRING', self.label) + record('POLY', self.box)
        self.suffix = record('POLY', {'layerId': 9, 'path': [1, 2, 'L', 3, 4]})

    def test_exact_records_only(self):
        data = update_assembly(self.prefix + self.body + self.suffix, {'R29': self.mark})
        self.assertTrue(data.startswith(self.prefix) and data.endswith(self.suffix))
        label, box = [json.loads(s.split(b'||')[1].removesuffix(b'|'))
                      for s in data[len(self.prefix):-len(self.suffix)].splitlines()]
        self.assertEqual(label['angle'], 90)
        self.assertEqual(label['text'], 'R29')
        self.assertEqual(box['path'], self.mark['path'])

    def test_missing_or_ambiguous_source_stops(self):
        for body in (b'', self.body * 2, record('STRING', self.label)):
            with self.assertRaises(ValueError):
                update_assembly(self.prefix + body + self.suffix, {'R29': self.mark})
