"""Synthetic contract tests plus optional local reference-PDF checks. No model or EDA required."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from tools.boardkit.datasheet import electrical, extract, orderable, pin_rows, thermal_pad, top_view
from tools.boardkit.land_pattern import compare_pads, pattern_pads, read_land
from tools.boardkit.native import save
from tools.boardkit.part_native import source
from tools.boardkit.part_report import render
from tools.boardkit.part_review import citations, exact, review


class SheetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.mpn = 'SAMPLEABCX'
        self.hit = ['C987',self.mpn,'DFN-6_P0.5',True,'Test']
        self.land = dict(page=11,outlinePage=10,count=6,units='mm',maxHeight=.9,
                         size=[.45,.2],pitch=.5,span=2,thermal=[.75,1.2])
        self.pins = dict(zip('123456','VIN EN AGND FB OUT PG'.split()))
        self.pads = [[n,'',x/.0254,-y/.0254,0,['RECT',w/.0254,h/.0254],None]
                     for n,(x,y,w,h) in pattern_pads(self.land).items()]
        self.report = dict(mpn=self.mpn,approved=False,issues=[],review=[],land=self.land,
                           part=dict(page=8,mpn=self.mpn,drawing='ABC',package='DFN',count=6),
                           table=dict(page=2,tableTop=200,pins=self.pins,thermalNote='Must be connected to AGND.'),
                           view=dict(pins=self.pins.copy(),exposed=True),thermalPad=dict(number='7',connectTo='AGND'))
        self.symbol = [[k,v] for k,v in dict(self.pins,**{'7':'EP'}).items()]

    def snapshot(self):
        save(self.tmp/'search.json',{self.mpn:[self.hit]})
        save(self.tmp/'devices.json',dict(picks=dict(U2=self.hit[:3]),parts=dict(U2=dict(mpn=self.mpn,pins=self.symbol))))
        save(self.tmp/'sync.json',dict(U2=dict(code='C987',footprint=self.hit[2],pads=self.pads)))
        return review(self.report,folder=self.tmp,draft=True,output=self.tmp)

    def test_exact_suffix_and_code(self):
        text = 'PACKAGE OPTION ADDENDUM\nSAMPLEABCX.A Active DFN (ABC) | 6 2500'
        with self.assertRaises(ValueError):
            orderable({6:text},self.mpn)
        self.assertEqual(orderable({6:text},self.mpn+'.A')['drawing'],'ABC')
        for hits,code in [([self.hit],'C001'),([self.hit,self.hit],None),([['C987','other']]*30,None)]:
            with self.assertRaises(ValueError):
                exact(hits,self.mpn,code)

    def test_shared_names_and_duplicate_or_missing_numbers(self):
        table = [['NO.','NAME'],['1, 3','VOUT'],['2','GND']]
        self.assertEqual(pin_rows(table,3)[0],{'1':'VOUT','2':'GND','3':'VOUT'})
        for bad in [table[:-1],table+[table[1]]]:
            with self.assertRaises(ValueError):
                pin_rows(bad,3)

    def test_pin_picture_disagrees_with_table(self):
        def word(label,x,y):
            return dict(text=label,x0=x,x1=x+9,top=y)
        words = [word('ABC',40,0),word('Package',50,0),word('6-Pin',20,10),word('DFN',30,10),word('Top',40,20)]
        for k,label in self.pins.items():
            i = int(k)
            y = min(i,7-i)*25+20
            words += [word(k,23 if i<=3 else 68,y),word(label,5 if i<=3 else 83,y)]
        self.assertEqual(top_view(words,self.report['part'],self.report['table'])['pins'],self.pins)
        words[-1]['text'] = 'GND'
        with self.assertRaisesRegex(ValueError,'冲突'):
            top_view(words,self.report['part'],self.report['table'])

    def test_pad_scope_and_ground_are_mandatory(self):
        part,table,view = [self.report[k] for k in ['part','table','view']]
        note = 'Thermal pad is available with the ABC package only, not with DEF package.'
        self.assertEqual(thermal_pad(part,note,table,view,self.land)['connectTo'],'AGND')
        for header,description in [(dict(part,drawing='DEF'),table),(part,dict(table,thermalNote=''))]:
            with self.assertRaises(ValueError):
                thermal_pad(header,note,description,view,self.land)

    def test_supply_max_is_not_a_recommended_input(self):
        text = '6.1 Absolute Maximum Ratings\nVIN -0.3 22 V\n6.2 Recommended Operating Conditions\nSupply Voltage, V 2.5 15 V'
        fields = electrical({4:text},'ABC')
        self.assertEqual(fields['absolute']['vinV'],[-.3,22])
        self.assertEqual(fields['recommended']['vinV'],[2.5,15])
        self.assertNotIn('recommended',electrical({4:text.split('6.2')[0]},'ABC'))

    def test_rotation_allowed_mirroring_rejected(self):
        for row in self.pads:
            row[2],row[3],row[4] = -row[3]+55,row[2]-25,90
        self.assertEqual(compare_pads(self.land,self.pads)['maxOffsetMm'],0)
        for row in self.pads:
            row[2] *= -1
        with self.assertRaises(ValueError):
            compare_pads(self.land,self.pads)

    def test_bad_pads(self):
        for kind in ('missing','duplicate','displaced','invalid'):
            pads = deepcopy(self.pads)
            if kind=='missing':
                pads.pop()
            elif kind=='duplicate':
                pads[-1][0] = '1'
            elif kind=='displaced':
                pads[-1][2] += 12
            else:
                pads[1][2] = float('nan')
            with self.assertRaises(ValueError):
                compare_pads(self.land,pads)

    def test_matching_part_never_generates_a_replacement(self):
        self.assertEqual(self.snapshot(),'compared')
        self.assertFalse(self.report['library']['requiredSameNet']['verified'])
        self.assertFalse(self.report['approved'])
        self.assertFalse((self.tmp/'BanyuReview.pretty').exists())

    def test_no_model_retains_pins_and_requires_review(self):
        self.hit[3] = False
        self.assertEqual(self.snapshot(),'review')
        self.assertEqual(self.report['library']['pins']['3'],'AGND')
        self.assertNotIn('draft',self.report)

    def test_other_side_pitch_error(self):
        next(row for row in self.pads if row[0]=='5')[3] += 1
        with self.assertRaisesRegex(ValueError,'脚距'):
            compare_pads(self.land,self.pads)

    def test_reject_foreign_symbol_pin_and_wrong_thermal_net(self):
        self.symbol[0][1] = 'PG'
        with self.assertRaisesRegex(ValueError,'预期 VIN'):
            self.snapshot()
        self.symbol[0][1] = 'VIN'
        by_number = {pad[0]:pad for pad in self.pads}
        by_number['3'][1],by_number['7'][1] = 'GND','VCC'
        with self.assertRaisesRegex(ValueError,'不同网'):
            self.snapshot()
        by_number['7'][1] = 'GND'
        self.assertEqual(self.snapshot(),'compared')
        self.assertTrue(self.report['library']['requiredSameNet']['verified'])

    def test_draft_requires_real_query_and_consistent_evidence(self):
        self.report['issues'] = ['不完整']
        with patch('tools.boardkit.part_review.probe') as probe:
            self.assertEqual(review(self.report,live=True,draft=True,output=self.tmp),'blocked')
            probe.assert_not_called()
        self.report['issues'] = []
        save(self.tmp/'search.json',{'other':[]})
        with self.assertRaises(ValueError):
            review(self.report,folder=self.tmp,draft=True,output=self.tmp)
        save(self.tmp/'search.json',{self.mpn:[]})
        self.assertEqual(review(self.report,folder=self.tmp,draft=True,output=self.tmp),'draft')
        draft = self.report['draft']
        self.assertEqual((self.tmp/draft['symbol']).read_text().count('(pin unspecified'),7)
        self.assertEqual((self.tmp/draft['footprint']).read_text().count('(pad "'),7)

    def test_no_drawing_no_candidate(self):
        with self.assertRaises(ValueError):
            read_land(None,{1:'PACKAGE OUTLINE'},self.report['part'])

    def test_native_source_only_consumes_empty_page(self):
        blank = '{"type":"DOCHEAD"}||{"docType":"SCH_PAGE"}|\n{"type":"META"}||{}'
        raw,pins = source(blank,self.report)
        with self.assertRaises(ValueError):
            source(raw,self.report)
        rows = [tuple(json.loads(s) for s in line[:-1].split('||',1)) for line in raw.splitlines()]
        pads = {item['num'] for header,item in rows if header['type']=='PAD'}
        self.assertEqual(set(pins),pads)
        self.assertEqual(pins['7'],'EP')
        self.assertEqual([item['value'] for _,item in rows if item.get('key')=='Add into BOM'],['no'])
        self.assertEqual([item['docType'] for h,item in rows if h['type']=='DOCHEAD'],
                         ['SYMBOL','FOOTPRINT','DEVICE','SCH_PAGE'])

    def test_pdf_without_text_or_broken(self):
        from pypdf import PdfWriter
        pdf = self.tmp/'test.pdf'
        writer = PdfWriter()
        writer.add_blank_page(400,500)
        writer.write(pdf)
        self.assertIn('纯扫描件',extract(pdf,self.mpn)['issues'][0])
        pdf.write_bytes(b'%PDF-1.5\ntruncated')
        with self.assertRaises(ValueError):
            extract(pdf,self.mpn)

    def test_model_cannot_invent_or_mislabel_evidence(self):
        notes = [dict(page=9,topic='Layout Guidelines',text='Example')]
        answer = dict(layout='1',feedback='',passives='',thermal='')
        self.assertEqual(citations(notes,answer)['layout'],[1])
        for bad in [dict(feedback='1'),dict(layout='2'),dict(layout='1,1'),dict(layout='0'),dict(layout='guess')]:
            with self.assertRaises(ValueError):
                citations(notes,{**answer,**bad})

    def test_html_escapes_input(self):
        self.report.update(status='blocked',issues=['<b>test</b>'])
        render(self.report,self.tmp,self.tmp/'data.pdf')
        html = (self.tmp/'index.html').read_text('utf8')
        self.assertIn('&lt;b&gt;',html)
        self.assertIn('#page=11',html)
        self.assertNotIn('<b>test',html)

    @unittest.skipUnless((ROOT/'native-replay/X1/tps62162.pdf').is_file(),'本机 TI 手册未归档')
    def test_real_package_variants(self):
        for label,ep,pitch,rth in [('DSG',True,.5,61.8),('DGK',False,.65,184.3)]:
            report = extract(ROOT/'native-replay/X1/tps62162.pdf','TPS62160'+label+'R')
            self.assertFalse(report['issues'] or report['review'], report['issues'])
            self.assertEqual(bool(report['thermalPad']),ep)
            self.assertEqual(report['land']['pitch'],pitch)
            self.assertEqual(report['electrical']['thermal']['junctionAmbientCPerW'],rth)
            self.assertEqual(report['electrical']['recommended']['vinV'],[3,17])
            self.assertEqual(report['table']['pins'],report['view']['pins'])
            self.assertIn('L1',[r['ref'] for r in report['application']['exampleComponents']])

    @unittest.skipUnless((ROOT/'native-replay/X1/sht.pdf').is_file(),'本机传感器手册未归档')
    def test_foreign_format_does_not_invent_geometry(self):
        report = extract(ROOT/'native-replay/X1/sht.pdf','SHT40-AD1B-R3')
        self.assertEqual(report['table']['pins']['3'],'VDD')
        self.assertEqual(report['electrical']['supplyTable']['vinV'],[1.08,3.6])
        self.assertIn('no copper',report['application']['notes'][0]['text'])
        self.assertEqual(review(report,draft=True),'blocked')
        self.assertNotIn('land',report)
