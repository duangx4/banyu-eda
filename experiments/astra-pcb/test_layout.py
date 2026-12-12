import json
import unittest

from task import EVIDENCE, read
from layout import FIXED, inside, issues, metrics, parse, refine, transform


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.text = read(EVIDENCE / 'a63/answer.json')
        self.raw = parse(self.text)

    def test_bad_contracts(self):
        for data in [self.raw | FIXED, {k:p for k,p in self.raw.items() if k != 'U1'},
                     self.raw | {'R1':[100,90,45]}, self.raw | {'C1':[True,90,0]},
                     self.raw | {'R1':[float('nan'),90,0]}]:
            with self.subTest(refs=list(data)), self.assertRaises(ValueError):
                parse(json.dumps(data))
        with self.assertRaises(ValueError):
            parse('{"R1":[100,90,0],'+self.text.lstrip()[1:])

    def test_geometry(self):
        self.assertEqual(transform([1,2,270],3,4),(-3,5))
        self.assertFalse(inside((100.1,80.1,102,82)))
        self.assertIn('outside: R1', issues(self.raw | {'R1':[100,80,0]}))
        self.assertIn('overlap: J1 R1', issues(self.raw | {'R1':FIXED['J1']}))

    def test_replay(self):
        self.assertEqual(issues(self.raw),[])
        improved = refine(self.raw)
        self.assertEqual(issues(improved),[])
        self.assertEqual(metrics(improved)['hpwl_mm'],187.7875)
        self.assertEqual({r for r in improved if self.raw[r]!=improved[r]}, {'C7','R1','R2','D1'})


if __name__ == '__main__':
    unittest.main()
