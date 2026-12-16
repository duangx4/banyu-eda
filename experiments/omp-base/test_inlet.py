'''Inlet preview, scope checks and optional read-only replay of local synthetic deliveries.'''
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from shapely.geometry import box

sys.path.insert(0,str(Path(__file__).resolve().parent))
from exercise_task import ELECTRICAL, MECHANICAL, REVISION, REQUEST
from tools.boardkit import inlet, intake, tasks, task_cli
from tools.boardkit.design import breakout_rows, connections
from tools.boardkit.native import RUNS, load
from tools.boardkit.operations import checked_run


class InletTests(unittest.TestCase):
    def test_retained_tracks_include_the_shared_input_stub(self):
        other = [['PA12'],['PA12'],['GND']]
        with patch.object(inlet,'copper',side_effect=[(other+[['V12']]*3,[1]),(other+[['V12']]*5,[1])]):
            counts = inlet.native_counts(None,None,dict(remove=[1,2],add=[4,5,6,7]))
        self.assertEqual(counts,dict(lines=4,otherLines=3,vias=1))

    def test_mechanical_limits_are_required(self):
        inlet.constraints(MECHANICAL,REVISION)
        for bad in [dict(side='left'),dict(freeMm=18),dict(reachMm=0),dict(plugWidthMm=True),
                    dict(plugDepthMm=float('inf')),dict(approve=True),dict(pin1='ground')]:
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                inlet.constraints(MECHANICAL,dict(REVISION,**bad))
        with self.assertRaises(ValueError):
            inlet.constraints(MECHANICAL,{'side':'right'})

    def test_motion_does_not_change_header_table_or_nets(self):
        plan = dict(supply=dict(vin=12,stages='K7805-500R3 AP2112K-3.3',output=True),
                    indicators=dict(volts='5 3.3',ohms=1000),controller=dict(part='STM32F103C8T6',pins='all'),
                    layout=dict(side='left',turn=0,pitch=18,margin=0))
        data = intake.design(plan,{**ELECTRICAL,**MECHANICAL})
        moved = inlet.relocate(data,[71.5,5.75])
        self.assertEqual(data['parts']['J1'][2:4],[5,10.5])
        self.assertEqual(moved['parts']['J1'][2:4],[71.5,5.75])
        self.assertEqual(connections(moved),connections(data))
        self.assertEqual(breakout_rows(moved),breakout_rows(data))
        self.assertEqual([k for k in data['parts'] if data['parts'][k]!=moved['parts'][k]],['J1'])
        for ref,pin,net,label,x,y in moved['terminalMarks'][:2]:
            self.assertEqual((ref,net,label,x),('J1','V12','+',72.5) if pin=='1' else ('J1','GND','-',70.5))

    def test_sweep_is_centered_on_housing_and_checks_neighbours_and_board(self):
        part = dict(footprint='housing')
        board = SimpleNamespace(edge=box(0,0,40,25),parts={'J1':part,'J2':dict(footprint='other')},
                                footprints={'housing':box(3,3,9,7),'other':box(11,3,12,5)},pads=lambda p:[])
        with patch.object(inlet,'body',lambda shape,p:shape):
            self.assertEqual(inlet.envelope(board,part,REVISION),dict(boundsMm=[2.5,2,9.5,8],gapMm=1.5))
            self.assertIsNone(inlet.envelope(board,part,dict(REVISION,plugWidthMm=10)))
            self.assertIsNone(inlet.envelope(board,part,dict(REVISION,plugDepthMm=12)))
            with self.assertRaisesRegex(ValueError,'本体'):
                inlet.envelope(board,part,dict(REVISION,plugWidthMm=4))

    def test_no_revisions_of_unverified_or_superseded_tasks(self):
        with TemporaryDirectory() as root,patch.object(tasks,'RUNS',Path(root)),patch.object(inlet,'execute') as run:
            first = tasks.submit(REQUEST,'agent')
            payload = dict(action='revise',id=first['id'],revision=1,limits=REVISION,source='ME')
            with self.assertRaisesRegex(ValueError,'已复验'):
                task_cli.dispatch(payload)
            with self.assertRaises(ValueError):
                task_cli.dispatch(dict(payload,approve=True))
            old = dict(parent=dict(id=first['id'],revision=1,sha256=first['sha256']))
            tasks.answer(first['id'],1,ELECTRICAL,'test')
            with self.assertRaisesRegex(ValueError,'版本'):
                tasks.parent_folder(old)
            run.assert_not_called()

    def test_local_replay_and_negative_geometry(self):
        found = 0
        for path in RUNS.glob('task-*/00000003.json'):
            state = load(path)
            if not (state.get('status')=='verified' and state.get('approval',{}).get('source')=='fixture'
                    and state.get('limits')==REVISION and 'parent' in state):
                continue
            parent = tasks.current(state['parent']['id'])
            if (parent['sha256']!=state['parent']['sha256'] or parent['request']!=REQUEST
                    or parent['answers']!={**ELECTRICAL,**MECHANICAL}):
                continue
            base = tasks.parent_folder(state)
            after = tasks.local(state['outcome']['folder'],'boardkit-')
            proposal = state['proposal']['inlet']
            kept = tasks.result(state['id'])['retained']
            self.assertEqual(kept['positions'],48)
            self.assertEqual(inlet.preview(base,REVISION)[0],proposal)
            with self.assertRaises(ValueError):
                inlet.preview(base,dict(REVISION,reachMm=50))
            with self.assertRaises(ValueError):
                inlet.preview(base,dict(REVISION,plugWidthMm=16))
            _,a,_,_ = checked_run(base)
            _,b,_,_ = checked_run(after)
            change = proposal['change']
            same = [row for (kind,key),row in a.pcb.items() if kind=='LINE' and row['layerId'] in (1,2)
                    and b.pcb.get((kind,key))==row]
            self.assertEqual(kept['lines'],len(same))
            self.assertEqual(kept['otherLines'],sum(row['netName']!='V12' for row in same))
            for key,field in [(('COMPONENT',b.parts['J4']['id']),'x'),(('STRING',change['labels'][1]['id']),'y'),
                              (next(k for k,v in b.pcb.items() if k[0]=='LINE' and v['netName']!='V12'),'startX')]:
                tampered = deepcopy(b)
                tampered.pcb[key][field] += 1
                with self.assertRaises(ValueError):
                    inlet.compare(a,tampered,change,REVISION)
            found += 1
        if not found:
            self.skipTest('没有本机固定试题的换边工程')
