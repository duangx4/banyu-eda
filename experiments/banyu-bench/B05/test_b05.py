import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch

from check import check, parse
import run


class Probes(unittest.TestCase):
    def test_isolated(self):
        q, r = run.requests().values()
        self.assertEqual(set(q), {'model', 'input', 'store', 'max_output_tokens'})
        self.assertEqual(set(q), set(r))
        self.assertEqual(q['input'], (run.HERE / 'prompt.txt').read_text(encoding='utf-8').strip())
        self.assertNotIn('CAN', q['input'])
        self.assertIn('CAN', r['input'])
        self.assertFalse(q['store'] or r['store'])

    @patch('run.HTTPSConnection')
    def test_receipts(self, connection):
        response = connection.return_value.getresponse.return_value
        response.status = 200
        for model, tokens, outcome in [(run.MODEL, 2400, 'received'), (run.MODEL, 4470, 'over_budget'),
                                       (run.MODEL, None, 'budget_unverified'), ('other', 200, 'unavailable')]:
            response.read.return_value = json.dumps(dict(model=model, status='completed',
                usage=dict(output_tokens=tokens), output=[dict(type='message',
                content=[dict(type='output_text', text='sample')])]))
            with TemporaryDirectory() as temp:
                folder = Path(temp)
                self.assertEqual(run.call(folder, 'Q', run.requests()['Q'], 'dummy'), outcome == 'received')
                self.assertEqual(json.loads((folder / 'Q.call.json').read_bytes())['result'], outcome)


class Budget(unittest.TestCase):
    def setUp(self):
        self.data = dict(mcu='test', package='test', parts={'test': 'part'}, notes={'x': 'mock'},
                         pins=[['A', 'PA0', 1, 'out'], ['B', 'PA1', '2', 'in']], dma=[],
                         fps=1000, buffer_bytes=8512, other_ram_bytes=2048, usable_ram_bytes=10560)

    def test_baseline(self):
        report = check(parse(json.dumps(json.dumps(self.data))))
        self.assertEqual(report['screen'], 'needs_review')
        self.assertEqual(report['payload_bytes'], 57_600_000)
        self.assertEqual(report['ram_margin_bytes'], 0)

    def test_margins(self):
        for change, issue in [({'buffer_bytes': 8511}, 'buffer'), ({'fps': 1001}, 'buffer'),
                              ({'fps': 999}, 'fps'), ({'usable_ram_bytes': 10559}, 'ram'),
                              ({'fps': 6145}, 'throughput'), ({'fps': 20000}, 'capacity')]:
            self.assertIn(issue, check(self.data | change)['issues'])

    def test_conflicts(self):
        self.data['pins'][1][1:3] = ['pa0', '01']
        self.data['dma'] = [['rx', 'DMA1_Stream0 CH2'], ['tx', 'DMA1 Stream0 CH4']]
        self.assertEqual(check(self.data)['issues'], ['pad:1:A:B', 'gpio:PA0:A:B', 'dma:DMA1STREAM0:rx:tx'])

    def test_bad_data(self):
        for change in [dict(fps=True), dict(pins=[]), dict(pins=[['bad']]), dict(dma='n/a')]:
            with self.assertRaises(ValueError):
                check(self.data | change)
        with self.assertRaises(ValueError):
            parse('{"fps": 1, "fps": 1000}')

    def test_xml_pin_swap(self):
        xml = self.mock_xml()
        self.assertFalse(check(self.data, xml)['issues'])
        self.data['pins'][0][2], self.data['pins'][1][2] = 2, 1
        self.assertEqual(check(self.data, xml)['issues'], ['pinout:2:PA0', 'pinout:1:PA1'])

    def test_xml_wrong_af(self):
        self.data['pins'][0][3] = 'AF1 FOO'
        self.assertEqual(check(self.data, self.mock_xml())['af_matched'], 1)
        self.data['pins'][0][3] = 'AF2 FOO'
        self.assertEqual(check(self.data, self.mock_xml())['issues'], ['af:PA0:AF2:FOO'])

    @staticmethod
    def mock_xml():
        return (ET.fromstring('''<Mcu RefName="test" Package="test"><IP Name="GPIO" Version="v"/>
                <Pin Position="1" Name="PA0"><Signal Name="FOO"/></Pin><Pin Position="2" Name="PA1"/></Mcu>'''),
                ET.fromstring('''<IP Version="v"><GPIO_Pin Name="PA0"><PinSignal Name="FOO">
                <SpecificParameter Name="GPIO_AF"><PossibleValue>GPIO_AF1_FOO</PossibleValue>
                </SpecificParameter></PinSignal></GPIO_Pin></IP>'''))


if __name__ == '__main__':
    unittest.main()
