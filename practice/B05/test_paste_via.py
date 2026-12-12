import unittest

from paste_via import measure


PASTE = '''%FSLAX45Y45*%
%MOMM*%
%ADD12R,0.8X0.9*%
G54D12*
G01X3795002Y-2418000D03*
'''


def fixture(y):
    return f'METRIC,LZ,0000.00000\nT01C0.30000\nG90\nT01\nX37.95Y-{y}\nM30'


class PasteViaTest(unittest.TestCase):
    def test_c22(self):
        hit, = measure(PASTE, fixture(24.6))['hits']
        self.assertEqual(hit['clearance_mm'], -.18)
        self.assertEqual(measure(PASTE, fixture(25.1))['hits'], [])

    def test_drill_edge_not_center(self):
        hit, = measure(PASTE, fixture(24.7))['hits']
        self.assertEqual(hit['clearance_mm'], -.08)

    def test_oval(self):
        hit, = measure(PASTE.replace('12R', '12O'), fixture(24.6))['hits']
        self.assertEqual(hit['kind'], 'oval')

    def test_wrong_units(self):
        with self.assertRaises(ValueError):
            measure(PASTE.replace('MOMM', 'MOIN'), fixture(24.6))
