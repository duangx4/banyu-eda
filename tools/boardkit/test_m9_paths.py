"""Synthetic paths have an independent, hand-specified topology and widths."""
import random
import unittest

from .m9_paths import PathEvidence, PathPair, path_evidence


def pad(ident, x, layer=1, net='P'):
    return dict(kind='pad', id=ident, ref=ident.upper(), pin='1', x=x, y=0, net=net, layer=layer)


def line(ident, start, end, width=8, layer=1, net='P'):
    return dict(kind='trace', id=ident, net=net, start=start, end=end, width=width, layer=layer)


def via(**kwargs):
    row = dict(kind='via', id='v', net='P', layer=12, x=5, y=0,
               viaType='NORMAL', diameter=12, holeDiameter=6)
    row.update(kwargs)
    return row


def lookup(rows, start='A.1', end='B.1', layers=(1, 2)):
    result, = path_evidence(dict(objects=rows, copperLayers=layers), [PathPair(start=start, end=end)])
    return PathEvidence.model_validate(result)


class PathTest(unittest.TestCase):
    def setUp(self):
        self.rows = [pad('a', 0), pad('b', 10), line('left', (0, 0), (5, 0)),
                     line('right', (10, 0), (5, 0), width=6)]
        self.two = [pad('a', 0), pad('b', 10, 2), dict(self.rows[2]), dict(self.rows[3], layer=2)]

    def assertUnknown(self, result):
        self.assertEqual(result.status, 'unknown')
        self.assertEqual(result.steps, [])
        self.assertIsNone(result.planarLengthMil)
        self.assertIsNone(result.layerChanges)
        self.assertIsNone(result.minTraceWidthMil)
        self.assertFalse(result.electricalConnectivityVerified)

    def test_branch_reversal_and_narrowing(self):
        rows = self.rows + [line('spur', (5, 0), (5, 5), 1), line('parallel', (0, 0), (0, 5)),
                            line('return', (0, 5), (10, 0), 2)]
        path = lookup(rows)
        self.assertEqual(path.status, 'chain_found')
        self.assertEqual([s.id for s in path.steps], ['left', 'right'])
        self.assertEqual(path.steps[-1].endMil, (10, 0))
        self.assertEqual((path.planarLengthMil, path.layerChanges), (10, 0))
        self.assertEqual((path.minTraceWidthMil, path.narrowestTraceIds), (6, ['right']))
        self.assertFalse(path.electricalConnectivityVerified)

    def test_renamed_and_reordered(self):
        rng = random.Random(22)
        for i in range(20):
            rows = [dict(o, net=f'rail {i}', id=f"{i}:{o['id']}") for o in self.two + [via()]]
            rows[0]['ref'] = f'IC{i}'
            rng.shuffle(rows)
            path = lookup(rows, f'IC{i}.1', f'{i}:b')
            self.assertEqual([s.id for s in path.steps], [f'{i}:{k}' for k in ('left', 'v', 'right')])
            self.assertEqual((path.planarLengthMil, path.layerChanges), (10, 1))
            self.assertEqual((path.steps[1].fromLayer, path.steps[1].toLayer), (1, 2))
            self.assertIsNone(path.steps[1].widthMil)

    def test_no_invented_layer_change(self):
        for additions in ([], [via(net='X')], [via(viaType=None)], [via(viaType='BLIND')],
                          [via(layer=1)], [via(x=5.01)], [via(holeDiameter=13)], [via(), via(id='v2')]):
            self.assertUnknown(lookup(self.two + additions))
        self.assertUnknown(lookup(self.two + [via()], layers=(1, 2, 15, 16)))

    def test_gap_island_and_crossing(self):
        for start in ((5.00001, 0), (4, 0), (6, 0)):
            rows = self.rows[:3] + [line('x', start, (10, 0)),
                                    dict(kind='poured', net='P', id='island', filledPolygonCount=1),
                                    line('alien', (5, 0), start, net='Q')]
            self.assertUnknown(lookup(rows))

    def test_only_pad_and_via_centres_tolerate_roundoff(self):
        self.rows[0]['x'] = -0.00005
        self.assertEqual(lookup(self.rows).status, 'chain_found')
        self.assertUnknown(lookup(self.rows + [line('near', (-0.00008, 0), (0, 2))]))
        self.rows[0]['x'] = -0.0002
        self.assertUnknown(lookup(self.rows))
        self.assertEqual(lookup(self.two + [via(x=5.00005)], 'B.1', 'A.1').layerChanges, 1)

    def test_ambiguous_footprint_requires_id(self):
        rows = self.rows + [dict(pad('a2', 12), ref='A')]
        result = lookup(rows)
        self.assertUnknown(result)
        self.assertEqual(result.start.candidateIds, ['a', 'a2'])
        self.assertEqual(lookup(rows, 'a').status, 'chain_found')

    def test_missing_unsupported_and_mismatched_pads(self):
        self.assertUnknown(lookup(self.rows, 'missing'))
        self.assertUnknown(lookup(self.rows, 'A.1', 'a'))
        self.assertUnknown(lookup([pad('a', 0, 12)] + self.rows[1:]))
        self.assertUnknown(lookup([dict(row, net='') for row in self.rows]))
        self.rows[0]['net'] = 'AGND'
        self.rows[1]['net'] = 'DGND'
        path = lookup(self.rows)
        self.assertEqual(path.status, 'different_nets')
        self.assertFalse(path.steps)

    def test_equal_routes_are_stable(self):
        rows = self.rows[:2] + [line('z', (0, 0), (5, 5)), line('y', (5, 5), (10, 0)),
                                line('a', (0, 0), (5, -5)), line('b', (5, -5), (10, 0))]
        self.assertEqual(lookup(rows), lookup(rows[::-1]))
        self.assertEqual(len(lookup(rows).narrowestTraceIds), 2)

    def test_long_path_does_not_emit_partial_evidence(self):
        rows = [pad('a', 0), pad('b', 129)] + [line(str(i), (i, 0), (i+1, 0)) for i in range(129)]
        path = lookup(rows)
        self.assertUnknown(path)
        self.assertEqual(path.reason, 'step_limit')
