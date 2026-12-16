'''Small native log fixtures exercise copy-only edits without an editor or project archive.'''
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import banyu as app
import pcb_spacing
from layout_edit import verify_geometry, verify_pads
from pcb_layout import Layout, MIL, at_position


def row(kind, ident, **value):
    return json.dumps(dict(type=kind,id=ident))+'||'+(json.dumps(value) if value else '')+'|\n'


def fixture(root, **properties):
    pcb = root/'pcb'/'Example.epcb2'
    pcb.parent.mkdir(parents=True)
    sch = root/'sch'/'Main'/'Sheet.esch2'
    sch.parent.mkdir(parents=True)
    sch.write_bytes(b'fixture')
    profile = dict(boards={'B':{}},pcbs={'pcb':dict(uuid='pcb',title='Example',board='B')},
                   schematics={'sch':dict(uuid='sch',name='Main',board='B')},
                   sheets={'s':dict(uuid='s',schematic_uuid='sch',title='Sheet')})
    app.save(root/'Example.eprj3',dict(format='folder',profile=profile))
    rows = [row('DOCHEAD',None,docType='FOOTPRINT',uuid='fp'),row('META','META',title='Test'),
            row('POLY','body',layerId=48,path=[-30,-20,'L',30,-20,30,20,-30,20,-30,-20]),
            row('PAD','a',centerX=20,centerY=0,padAngle=0,num='1',layerId=1,
                defaultPad=dict(padType='RECT',width=16,height=14)),
            row('DOCHEAD',None,docType='PCB',uuid='pcb'),
            row('POLY','edge',layerId=11,path=[0,0,'L',400,0,400,-300,0,-300,0,0]),
            row('LINE','deleted',layerId=1),row('LINE','deleted'),
            row('LINE','line',layerId=1,startX=120,startY=-100,endX=120,endY=-160,width=4,netName='BUS')]
    for ref, x in [('ABC19',100),('Z6',200)]:
        props = dict(layerId=1,locked=False,x=x,y=-100,angle=0)
        if ref=='ABC19':
            props.update(properties)
        rows.extend([row('COMPONENT',ref,**props),row('ATTR',ref+'d',parentId=ref,key='Designator',value=ref),
                     row('ATTR',ref+'f',parentId=ref,key='Footprint',value='fp'),
                     row('PAD_NET',json.dumps(['PAD_NET',ref,'1','a']),padNet='BUS')])
    pcb.write_text(''.join(rows),encoding='utf-8')
    return pcb


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.path = fixture(self.root/'project')
        for module in (app,app.review):
            self.enterContext(patch.object(module,'RUNS',self.root))
        self.execute = self.enterContext(patch.object(app.layout_edit,'execute',side_effect=AssertionError('unexpected edit')))

    def test_rotated_asymmetric_filled_body(self):
        path = [-10,-20,'L',50,-20,50,10,-10,10,-10,-20]
        part = dict(xMm=2,yMm=3,angle=90)
        for kind,value in [('FILL',[path]),('POLY',path)]:
            body = pcb_spacing.body({(kind,'layer'):dict(layerId=48,path=value)},part)
            for actual,expected in zip(body.bounds,(2-10*MIL,3-50*MIL,2+20*MIL,3+10*MIL)):
                self.assertAlmostEqual(actual,expected)

    def test_missing_open_and_unsupported_outlines_never_pass(self):
        from tools.boardkit.delivery import check_spacing
        board = Layout(self.path)
        master = board.footprints['fp']
        del master['POLY','body']
        for kind in (None,'POLY','ARC'):
            if kind:
                master[kind,'body'] = dict(layerId=48,path=[0,1,'L',2,3])
            with self.assertRaises(pcb_spacing.SpacingError) as caught:
                check_spacing(board,dict(parts=board.parts),self.root/'test.json')
            self.assertEqual(caught.exception.report['status'],'incomplete')
            self.assertEqual(app.read_json(self.root/'test.json')['missing'],['ABC19','Z6'])
            if kind:
                del master[kind,'body']

    def test_body_gap_policy_cannot_be_relaxed(self):
        board = Layout(self.path)
        report = pcb_spacing.inspect(board,limits={'Test':1.1})
        self.assertEqual(report['pairs'],1)
        self.assertEqual(report['neighbors']['ABC19'],dict(ref='Z6',mm=1.016,limitMm=1.1))
        self.assertEqual(pcb_spacing.inspect(board,limits={'Test':.01}),pcb_spacing.inspect(board))
        for limits in ({'wrong':1},{'Test':0},{'Test':True},{'Test':float('nan')}):
            with self.assertRaises(ValueError):
                pcb_spacing.inspect(board,limits=limits)

    def test_body_pad_and_edge_collisions(self):
        board = Layout(self.path)
        for shift,expected in [(1.,{'body','pad'}),(-2.,{'edge'})]:
            trial = at_position(board.parts['ABC19'],shift,0,0)
            report = pcb_spacing.inspect(board,'ABC19',trial)
            self.assertEqual({v['kind'] for v in report['violations']},expected)
            self.assertEqual(report['pairs'],1)
        self.assertEqual(pcb_spacing.inspect(board)['status'],'clear')

    def test_body_only_violation_prevents_edit(self):
        baseline = self.path.read_bytes()
        result = app.assess(self.path,'Z6 左移 0.6 mm')
        impact = result['evidence']['impact']
        self.assertEqual(impact['lostContacts']+impact['conflicts'],[])
        self.assertEqual(impact['spacing']['pairs'],1)
        self.assertEqual(result['status'],'blocked')
        self.assertNotIn('plan',result)
        self.assertEqual(self.path.read_bytes(),baseline)
        self.execute.assert_not_called()

    def test_pre_route_block_and_local_repair_keep_baseline(self):
        from tools.boardkit import wish
        from tools.boardkit.delivery import check_spacing
        from tools.boardkit.native import Job
        baseline = self.path.read_bytes()
        data = dict(parts={'C1':['test','BUS',2.54,2.54,0],'J1':['test','BUS',5.08,2.54,0]},
                    refs={'C1':[2.54,4]},devices={'test':['C123','Test','Test','TEST']},sections={'A':['C1','J1']},
                    name='Example',size=[10.16,7.62],ground='BUS',bodyGaps={'Test':1.4})
        copy = self.root/data['name']/'pcb'/self.path.name
        copy.parent.mkdir(parents=True)
        copy.write_bytes(baseline.replace(b'ABC19',b'C1').replace(b'Z6',b'J1'))
        job = Job.__new__(Job)
        job.data,job.folder,job.pcb,job.spec,job.log = data,self.root,copy,dict(expected={}),{}
        with patch.object(job,'stage',return_value={'all':{},'errors':[]}),patch.object(job,'check_layout'):
            with self.assertRaises(pcb_spacing.SpacingError) as caught:
                job.place()
        self.assertFalse((self.root/'routing.json').exists())
        report = caught.exception.report
        record = dict(pcbSha256=Layout(copy).digest,result=wish.spacing_failure(report))
        layout,checked = wish.failed_layout(self.root,data,record)
        layout.pcb.pop(('LINE','line'))
        moves = wish.separate(data,layout,checked)
        self.assertEqual(moves,{'C1':[-.5,0]})
        self.assertEqual(data['refs']['C1'],[2.04,4])
        self.assertEqual(check_spacing(layout,data)['status'],'clear')
        self.assertEqual(self.path.read_bytes(),baseline)
        self.assertEqual(Layout(copy).digest,record['pcbSha256'])
        with self.assertRaisesRegex(ValueError,'变化'):
            wish.failed_layout(self.root,data,dict(record,pcbSha256='bad'))
        self.assertEqual(wish.spacing_failure(dict(missing=['C1']))['status'],'blocked')

    def test_spacing_requires_layout_and_rechecks_positions(self):
        for request in ['检查全板封装间距','检查 ABC19 的装配净距','Z6 贴太近']:
            result = app.assess(self.path,request)
            self.assertEqual([s['tool'] for s in result['steps']],['layout','spacing'])
            self.assertEqual(result['status'],'reviewed')
        with self.assertRaises(ValueError):
            app.assess(self.path,'检查间距',lambda plan,call:call('spacing'))

    def test_local_log_replay_and_rotation(self):
        board = Layout(self.path)
        self.assertNotIn(('LINE','deleted'),board.pcb)
        part = board.parts['ABC19']
        new = board.describe(at_position(part,1,-1,90))
        self.assertEqual(new['pads'],[dict(pin='1',net='BUS',layer=1,xMm=3.54,yMm=1.032)])
        self.assertEqual(board.inventory()['components'],2)
        self.assertEqual(part['angle'],0)

    def test_legacy_and_layout_requests(self):
        self.assertEqual(app.intent('C.11','检查过孔孔环与阻焊开口间距')[1]['checks'],['mask'])
        self.assertEqual(app.intent(self.path,'预览 ABC19 顺时针旋转 90 度')[1]['turn'],-90)
        self.assertEqual(app.intent(self.path,'ABC19 转 90 度')[0],'clarify')
        self.assertEqual(app.intent(self.path,'ABC19 向下移动 0 mm')[0],'clarify')
        self.assertEqual(app.intent(self.path,'覆盖原工程 ABC19 左移 1 mm')[0],'unsupported')

    def test_preview_is_read_only_and_ordered(self):
        request = '预览 ABC19 向右移动 0.1 mm'
        result = app.assess(self.path,request)
        self.assertEqual(result['status'],'reviewed')
        self.assertNotIn('plan',result)
        for steps in (['move'],['layout','impact'],['layout','move'],['layout','layout']):
            with self.subTest(steps=steps), self.assertRaises(ValueError):
                app.assess(self.path,request,lambda plan,call:[call(k) for k in steps])

    def test_outside_pad_overlap_and_lost_contact(self):
        for mm,key in [(20,'conflicts'),(2.54,'conflicts'),(1,'lostContacts')]:
            with self.subTest(mm=mm):
                result = app.assess(self.path,f'ABC19 向右移动 {mm} mm')
                self.assertEqual(result['status'],'blocked')
                self.assertTrue(result['evidence']['impact'][key])
                self.assertNotIn('plan',result)

    def test_locked_grouped_unsupported(self):
        for i,prop in enumerate([dict(locked=True),dict(groupId='pair'),dict(layerId=2)]):
            with self.subTest(prop=prop),self.assertRaises(ValueError):
                app.assess(fixture(self.root/str(i),**prop),'ABC19 左移 0.1 mm')

    def test_approval_integrity(self):
        folder,report = app.prepare(self.path,'ABC19 左移 0.1 mm')
        token = report['reviewSha256']
        record = app.read_json(folder/'review.json')
        record['plan']['target']['angle'] = 90
        app.save(folder/'review.json',record)
        with self.assertRaises(ValueError):
            app.decide_layout(folder,token,approve=True)
        self.assertFalse((folder/'decision.json').exists())

    def test_changed_input_and_one_use_only(self):
        folder,report = app.prepare(self.path,'ABC19 左移 0.1 mm')
        token = report['reviewSha256']
        next((self.root/'project').rglob('*.esch2')).write_bytes(b'changed')
        result = app.decide_layout(folder,token,approve=True)
        self.assertFalse(result['baselineUnchanged'])
        self.assertFalse(result['passed'])
        with self.assertRaises(FileExistsError):
            app.decide_layout(folder,token,approve=False)
        self.execute.assert_not_called()

    def test_changed_implementation(self):
        folder,report = app.prepare(self.path,'ABC19 左移 0.1 mm')
        with patch.object(app,'layout_implementation',return_value='changed'):
            result = app.decide_layout(folder,report['reviewSha256'],approve=True)
        self.assertFalse(result['passed'])
        self.assertTrue(result['baselineUnchanged'])

    def test_editor_pin_identity_and_unrelated_geometry(self):
        board = Layout(self.path)
        data = {ref:dict(id=ref,x=x,y=-100,a=0,pads=[['1','BUS',x+20,-100]]) for ref,x in [('ABC19',100),('Z6',200)]}
        self.assertEqual(verify_pads(board,data)['pads'],2)
        data['Z6']['pads'][0][1] = 'OTHER'
        with self.assertRaises(ValueError):
            verify_pads(board,data)
        plan = app.assess(self.path,'ABC19 左移 0.1 mm')['plan']
        after = Layout(self.path)
        after.parts['ABC19'] = plan['target']
        after.pcb['COMPONENT','ABC19']['x'] -= .1/MIL
        verify_geometry(board,after,plan)
        after.pcb['LINE','line']['width'] = 8
        with self.assertRaisesRegex(ValueError,'图元'):
            verify_geometry(board,after,plan)
