import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch

from build import spec
from cli import save
from conventions import NETS, Net, contract, marker
from sheet import drawing
from verify import pins


class NativeTests(unittest.TestCase):
    def test_marker(self):
        self.assertEqual(marker('GND',0,0)['kind'],'Ground')
        self.assertEqual(marker('CHG_BAT',0,0)['kind'],'Power')
        self.assertEqual(marker('TIM',0,0)['kind'],'label')
        self.assertEqual(marker('CLK',0,0,adjacent=True)['kind'],'wire')
        with self.assertRaises(ValueError): marker('GND',0,0,direction='IN')
        with patch.dict(NETS,TEST=Net('LONG_SIGNAL_NAME','signal')):
            self.assertEqual(marker('TEST',0,0,direction='OUT')['kind'],'label')

    def test_direction(self):
        ports=[(s['kind'],s['name']) for s in drawing()['signs'] if s['kind'] in ('OUT','IN','BI')]
        self.assertEqual(ports,[('OUT','555_OUT'),('IN','555_OUT')])

    def test_polarity_and_shell(self):
        expected=contract(spec)
        self.assertEqual(expected['D1'],{'1':'LED_A','2':'LED_ISENSE'})
        self.assertEqual(expected['J2'],{'1':'BAT_POS','2':'GND'})
        self.assertEqual([expected['J1'][n] for n in ('1','2')],['GND','GND'])

    def test_reject_stale_and_reversed(self):
        expected=contract(spec)
        with TemporaryDirectory() as tmp:
            out=Path(tmp)
            for ref,pin,value in [('U2','2','TIM'),('D1','1','LED_ISENSE'),('J2','1','GND')]:
                fixture={r:{'props':{'Designator':r},'pinInfoMap':{k:{'net':v} for k,v in p.items()}}
                         for r,p in expected.items()}
                fixture[ref]['pinInfoMap'][pin]['net']=value
                save(out/'pcb.json',{'components':fixture})
                with self.assertRaises(ValueError):pins(out,expected,'pcb')


if __name__=='__main__':unittest.main()
