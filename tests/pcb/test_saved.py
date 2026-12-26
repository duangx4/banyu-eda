"""Independent saved geometry expectations for the public 555 and synthetic boards."""
from math import dist
from pathlib import Path
from tempfile import TemporaryDirectory
import runpy
import unittest

from src.banyu.pcb.extract import extract
from src.banyu.pcb.paths import PathPair, path_evidence, summarize_paths

ROOT = Path(__file__).resolve().parents[2]


class PublicPaths(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = extract(ROOT / 'practice/555-breathing/native-checked/v1/Breathe/Breathe.eprj3')

    def test_lengths_from_raw_segments(self):
        pairs = [PathPair(start='U2.8', end=end) for end in ('C5.1', 'C7.1')]
        rows = path_evidence(self.data, pairs)
        traces = {t['id']: t for t in self.data['objects'] if t['kind'] == 'trace'}
        for row, summary, length, changes in zip(rows, summarize_paths(rows)['paths'],
                                                (2.75, 18.72), (0, 2), strict=True):
            ids = [s['id'] for s in row['steps']]
            raw = [traces[key] for key in ids if key in traces]
            total = sum(dist(t['start'], t['end']) for t in raw)
            self.assertEqual(summary['orderedIds'], ids)
            self.assertEqual(summary['status'], 'chain_found')
            self.assertAlmostEqual(total, row['planarLengthMil'], places=10)
            self.assertEqual(round(total * .0254, 2), length)
            self.assertAlmostEqual(min(t['width'] for t in raw) * .0254, .27)
            self.assertEqual(summary['layerChanges'], changes)
            for key in ('planarLengthMil', 'layerChanges', 'minTraceWidthMil'):
                self.assertEqual(summary[key], row[key])
            self.assertFalse(row['electricalConnectivityVerified'])

    def test_nearby_ground_endpoints(self):
        row, = path_evidence(self.data, [PathPair(start='U2.1', end='C7.2')])
        self.assertEqual((row['status'], row['reason']), ('unknown', 'no_supported_chain'))
        self.assertAlmostEqual(row['endpointComparison']['separationMil'], .002783885, places=8)
        self.assertIsNone(row['planarLengthMil'])
        self.assertFalse(row['electricalConnectivityVerified'])


class SavedTransforms(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = runpy.run_path(str(ROOT / 'tests/fixtures/generate_indicators.py'))[
            'write_project'](Path(temp.name) / 'board', None)
        self.pcb = self.project.parent / 'pcb/Indicators.epcb2'

    def append(self, text):
        with self.pcb.open('a', encoding='utf8') as stream:
            stream.write(text + '\n')

    def test_rotation_mirror_hole_and_inner_signal(self):
        self.append('{"type":"COMPONENT","id":"pcb-R1"}||{"layerId":1,"x":200,"y":80,"angle":90,"locked":false}|')
        self.append('{"type":"STRING","id":"label"}||{"layerId":3,"text":"X","mirror":true}|')
        self.append('{"type":"PAD","id":"h"}||{"layerId":12,"plated":false,"centerX":50,"centerY":65,'
                    '"defaultPad":{"padType":"ELLIPSE","width":16,"height":16},'
                    '"hole":{"holeType":"ROUND","width":16,"height":16}}|')
        self.append(r'{"type":"LAYER","id":"[\"LAYER\",15]"}||{"layerType":"SIGNAL","use":true,"layerName":"Inner"}|')
        data = extract(self.project)
        rows = {r['id']: r for r in data['objects']}
        self.assertIn(15, data['copperLayers'])
        self.assertTrue(rows['label']['mirror'])
        self.assertEqual((rows['h']['kind'], rows['h']['diameter']), ('hole', 16))
        self.assertAlmostEqual(rows['pcb-R1:pad-1']['x'], 200)
        self.assertAlmostEqual(rows['pcb-R1:pad-1']['y'], 60)

    def test_unsupported_geometry_is_explicit(self):
        self.append('{"type":"ARC","id":"unhandled"}||{"layerId":1}|')
        with self.assertRaisesRegex(ValueError, 'ARC'):
            extract(self.project)
