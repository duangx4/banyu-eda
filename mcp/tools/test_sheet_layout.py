"""Synthetic schematic layout checks. No native installation required."""
from pathlib import Path
import sys
import json
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from src.banyu.knowledge.sheet import inspect_sheet
from src.banyu.knowledge.checks import drawing, FAIL, UNKNOWN


def fixture():
    return [
        ('DOCHEAD','s',dict(docType='SYMBOL',uuid='page-frame')),
        ('TABLE','tbl',dict(startX=320,startY=80,colSizes=[90,90],rowSizes=[30,40])),
        ('DOCHEAD','p',dict(docType='SCH_PAGE',uuid='sheet')),
        ('COMPONENT','f',dict(x=0,y=0)),
        ('ATTR','symbol',dict(parentId='f',key='Symbol',value='page-frame')),
        ('ATTR','size',dict(parentId='f',key='Page Size',value='demo')),
        ('COMPONENT','a',dict(x=90,y=160)),
        ('ATTR','a1',dict(parentId='a',key='Designator',value='R1')),
        ('COMPONENT','b',dict(x=290,y=160)),
        ('ATTR','b1',dict(parentId='b',key='Designator',value='C1')),
        ('RECT','z1',dict(startX=10,startY=230,width=180,height=130)),
        ('RECTANGLE','z2',dict(startX=210,startY=230,endX=400,endY=100)),
        ('TEXT','h1',dict(value='01 输入',x=26,y=215,fontSize=10)),
        ('TEXT','h2',dict(value='02 滤波',x=226,y=215,fontSize=10))]


def review(rows, opt=None):
    raw='\n'.join(json.dumps(dict(type=k,id=i))+'||'+(json.dumps(r)+'|' if r else '') for k,i,r in rows)
    return inspect_sheet(raw.encode(),opt)


class Layout(unittest.TestCase):
    def test_structural_only(self):
        r=review(fixture())
        self.assertEqual(r['state'],UNKNOWN)
        self.assertEqual(r['layout']['frameCount'],2)
        self.assertEqual(r['layout']['functionalFrameCount'],2)
        self.assertEqual(r['facts'],[])
        self.assertEqual(r['layout']['zones'][1]['members'],['C1'])

    def test_missing_even_without_render(self):
        r=review(fixture()[:-4])
        self.assertEqual(r['state'],FAIL)
        self.assertEqual(r['layout']['sheetFrames'],1)
        self.assertEqual(len(r['facts']),2)
        self.assertEqual(drawing(True,None,[])['state'],FAIL)
        self.assertNotEqual(review(fixture()[:-4],False)['state'],FAIL)

    def test_wires_and_unrelated_lines(self):
        rows=fixture()[:-4]+[('WIRE','wire',dict(zIndex=4))]
        points=[(10,230),(190,230),(190,100),(10,100),(10,230)]
        for i,((x,y),(u,v)) in enumerate(zip(points,points[1:])):
            rows.append(('LINE',str(i),dict(startX=x,startY=y,endX=u,endY=v,lineGroup='wire')))
        self.assertEqual(review(rows)['layout']['frameCount'],0)
        for _,_,row in rows[-4:]:
            row.pop('lineGroup')
        self.assertEqual(review(rows)['layout']['frameCount'],1)
        rows[-1][2]['endX']=40
        self.assertEqual(review(rows)['layout']['frameCount'],0)

    def test_native_rect_coordinates_negative_and_rounding(self):
        rows=fixture()
        rows[10]=(rows[10][0],rows[10][1],dict(dotX1=10,dotX2=190,dotY1=230,dotY2=100,radiusX=5,radiusY=5,rotation=0))
        rows[11]=(rows[11][0],rows[11][1],dict(dotX1=210,dotX2=400,dotY1=-10,dotY2=-140,radiusX=4,radiusY=4,rotation=0))
        rows[12][2].update(y=215)
        rows[13][2].update(y=-25)
        r=review(rows)
        self.assertEqual(r['layout']['frameCount'],2)
        self.assertEqual(r['layout']['numberedChineseTitles'],2)

    def test_nine_independent_numbered_chinese_zones(self):
        rows=[('DOCHEAD','p',dict(docType='SCH_PAGE',uuid='sheet'))]
        for n in range(1,10):
            col=(n-1)%3;row=(n-1)//3
            x=col*240;y=800-row*180
            ident=f'z{n}'; ref=f'R{n}'
            rows.extend([
                ('RECT',ident,dict(dotX1=x,dotX2=x+210,dotY1=y,dotY2=y-150,radiusX=5,radiusY=5)),
                ('COMPONENT',f'c{n}',dict(x=x+80,y=y-80)),
                ('ATTR',f'a{n}',dict(parentId=f'c{n}',key='Designator',value=ref)),
                ('TEXT',f'h{n}',dict(x=x+12,y=y-18,fontSize=12,align='LEFT_BOTTOM',value=f'{n:02d} 功能区 {n}'))
            ])
        r=review(rows)
        self.assertEqual(r['state'],UNKNOWN)
        self.assertEqual(r['layout']['frameCount'],9)
        self.assertEqual(r['layout']['numberedChineseTitles'],9)
        self.assertEqual(r['layout']['functionalFrameCount'],9)
        self.assertEqual(r['layout']['unassigned'],[])

    def test_component_labels_do_not_count_as_titles(self):
        r=review([('DOCHEAD','p',dict(docType='SCH_PAGE',uuid='sheet')),
                  ('RECT','z',dict(dotX1=0,dotX2=210,dotY1=200,dotY2=0)),
                  ('COMPONENT','c',dict(x=100,y=100)),
                  ('ATTR','a',dict(parentId='c',key='Designator',value='R1')),
                  ('TEXT','label',dict(x=20,y=180,fontSize=8,value='2.54-1*3P针'))])
        self.assertEqual(r['layout']['numberedChineseTitles'],0)
        self.assertIn('无独立编号中文功能标题',r['layout']['issues'])

    def test_other_unknown_shapes_do_not_hide_missing_frames(self):
        rows=fixture()[:-4]+[('POLY','p',dict(points=[dict(x=0,y=0),dict(x=4,y=4)])),
                               ('ELE_PLACEHOLDER','e',dict())]
        r=review(rows)
        self.assertIn('无独立功能框',r['layout']['issues'])
        self.assertIn('无独立编号中文功能标题',r['layout']['issues'])

    def test_text_interference_is_not_a_confirmed_violation(self):
        rows=fixture()+[
            ('TEXT','t',dict(value='信号',x=183,y=165,fontSize=12)),
            ('WIRE','w',dict(zIndex=1)),
            ('LINE','line',dict(startX=140,startY=165,endX=210,endY=165,lineGroup='w'))]
        result=review(rows)
        self.assertEqual(result['state'],UNKNOWN)
        self.assertEqual(set(result['layout']['textReview']),{'frame','wire'})

    def test_title_block_and_tombstone(self):
        rows=fixture()+[('TEXT','h2',None),('WIRE','w',dict(zIndex=2)),
            ('LINE','wire',dict(startX=300,startY=25,endX=550,endY=25,lineGroup='w'))]
        self.assertEqual(review(rows)['layout']['titleBlockWireHits'],1)
        self.assertEqual(review(rows,False)['state'],FAIL)
        self.assertEqual(review(rows)['layout']['numberedChineseTitles'],1)

    def test_title_position_language_ownership_and_overlap(self):
        for change in [dict(value='02 FILTER'),dict(value='滤波'),dict(x=385),dict(value='01 电源')]:
            rows=fixture()
            rows[-1][2].update(change)
            self.assertEqual(review(rows)['state'],FAIL)
        rows=fixture()
        rows[8][2]['x']=420
        self.assertEqual(review(rows)['layout']['unassigned'],['C1'])
        rows=fixture()
        rows[11][2]['startX']=170
        self.assertEqual(review(rows)['state'],FAIL)
        rows=fixture()+[('TEXT','desc',dict(value='说明',x=26,y=215,fontSize=10))]
        self.assertTrue(review(rows)['layout']['visualCandidates'])


if __name__=='__main__':
    unittest.main()
