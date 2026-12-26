import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from shapely.geometry import Point
from src.banyu.schematic.exports import _component_map, bill, compare_exports
from src.banyu.verification.reports import _load

HEADER = 'Designator,Quantity,Manufacturer,Manufacturer Part,Supplier Part,Footprint,Value\n'
ROW = 'R1,1,M,R100,C1234,0603,100\n'


class ExportTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.bom = self.root / 'BOM.csv'
        self.bom.write_text(HEADER + ROW)
        props = {'Designator': 'R1', 'Manufacturer Part': 'R100', 'Supplier Part': 'C1234', 'FootprintName': '0603'}
        self.item = dict(props=props, pinInfoMap={1: dict(net='P'), '2': dict(net='GND')})
        self.data = dict(components={'id': self.item})
        for name in ('sch.json', 'pcb.json'):
            (self.root / name).write_text(json.dumps(self.data))
        self.board = SimpleNamespace(parts={'R1': dict(id='id', xMm=0, yMm=0, angle=0)},
                                     pads=lambda part: [('1', 'P', 1, Point(0, 0)), ('2', 'GND', 1, Point(.254, 0))])
        self.actual = dict(id='id', x=0, y=0, a=0, footprint='0603', code='C1234',
                           pads=[[1, 'P', 0, 0], ['2', 'GND', 10, 0]])

    def compare(self):
        return compare_exports(self.root, {'all': {'R1': self.actual}}, self.board)[0]

    def test_pin_aliases(self):
        self.assertEqual(self.compare()['logicalPins'], 2)
        self.assertEqual(_component_map(self.data)['R1']['pins'], {'1': 'P', '2': 'GND'})
        self.item['pinInfoMap']['1'] = dict(net='P')
        with self.assertRaises(ValueError):
            _component_map(self.data)

    def test_missing_duplicate_and_unresolved(self):
        for content in ('', HEADER, HEADER + ROW * 2, HEADER + ROW.replace('0603', ''),
                        HEADER + ROW.replace(',1,', ',2,'), HEADER + ROW.replace('R1', 'D1')):
            self.bom.write_text(content)
            with self.assertRaises(ValueError):
                self.compare()
        self.data['components']['duplicate'] = self.item
        with self.assertRaises(ValueError):
            _component_map(self.data)

    def test_duplicate_keys_and_invalid_numbers(self):
        for content in ('{"parts":{"R1":1,"R1":2}}', '{"x":NaN}'):
            path = self.root / 'test.json'
            path.write_text(content)
            with self.assertRaises(ValueError):
                _load(path)
        self.actual['pads'][1][2] = float('nan')
        with self.assertRaises(ValueError):
            self.compare()

    def test_wrong_footprint_and_network(self):
        self.bom.write_bytes((HEADER + ROW.replace('0603', '0805')).replace(',', '\t').encode('utf-16'))
        self.assertEqual(bill(self.bom)['R1']['Footprint'], '0805')
        with self.assertRaisesRegex(ValueError, '封装'):
            self.compare()
        self.bom.write_text(HEADER + ROW)
        self.item['pinInfoMap'][1]['net'] = 'OTHER'
        for name in ('pcb.json', 'sch.json'):
            (self.root / name).write_text(json.dumps(self.data))
            with self.assertRaises(ValueError):
                self.compare()
