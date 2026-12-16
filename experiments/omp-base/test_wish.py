'''No account, CLI, board fixtures or archived designs required.'''
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from tools.boardkit import wish
from tools.boardkit.assembly import check_request, compose
from tools.boardkit.delivery import check_terminals
from tools.boardkit.design import analyze, breakout_rows, connections
from tools.boardkit.router import MIL, RouteError, Router


class DesignTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory()))
        self.request = 'STM32C8T6 12V 转 5V 和 3.3V LED 显示 所有针脚引出并标丝印'
        self.plan = dict(supply=dict(vin=12,stages='K7805-500R3 AP2112K-3.3',output=True),
                         indicators=dict(volts='5 3.3',ohms=1000),controller=dict(part='STM32F103C8T6',pins='all'),
                         layout=dict(side='left',turn=0,pitch=20,margin=2))

    def agent(self,build=False):
        agent = wish.Designer(self.request,build,self.path)
        for key,args in self.plan.items():
            self.assertIn(agent.step(key,args)['status'],('selected','ready'))
        return agent

    def test_planning_continuation_is_bound_to_a_valid_local_step_and_the_budget(self):
        steps = [dict(name='supply',result={'status':'selected'}),dict(name='trial',result={'status':'planned'})]
        done = dict(model=wish.MODEL,omp='19.6.0',tools=['supply','trial'],continuedAfter=1)
        self.assertEqual(wish.checked_trace(done,steps,False),done)
        for invalid in [0,True,2,3,1.0]:
            with self.assertRaises(ValueError):
                wish.checked_trace(dict(done,continuedAfter=invalid),steps,False)
        with self.assertRaises(ValueError):
            wish.checked_trace(done,steps,True)
        with self.assertRaises(ValueError):
            wish.checked_trace(dict(done,tools=['supply']*15),steps[:1]*15,False)

    def test_rotations_and_power_sides(self):
        for turn in (0,90,180,270):
            for side in ('left','right'):
                self.plan['layout'].update(turn=turn,side=side)
                data = compose(self.plan)
                check_request(self.request,data)
                pins = breakout_rows(data)
                self.assertEqual(len({(p['xMm'],p['yMm']) for p in pins}),48)
                self.assertEqual({p['label'] for p in pins if p['net']=='V33'}, {'VBAT','VDDA','VDD1','VDD2','VDD3'})
                self.assertEqual(len(analyze(data)['led']),2)
                self.assertEqual(data['parts'][pins[0]['header']][-1],turn)

    def test_single_direct_indicator(self):
        data = compose(dict(supply=dict(vin=5,stages='',output=False),indicators=dict(volts='5',ohms=10000),
                            layout=self.plan['layout']))
        check_request('5V 直供 LED，不需要主控',data)
        with self.assertRaisesRegex(ValueError,'不需要主控'):
            check_request('12V 转 5V 和 3.3V，不需要主控',compose(self.plan))
        self.assertFalse(breakout_rows(data))
        self.assertEqual(analyze(data)['rails']['V5']['loadMa'],.3)
        self.assertEqual(len(connections(data)),4)
        self.assertEqual(len({tuple(p[2:4]) for p in data['parts'].values()}),4)

    def test_missing_breakout_and_wrong_supply(self):
        self.plan['controller']['pins']='swd'
        with self.assertRaisesRegex(ValueError,'逐个'):
            check_request(self.request,compose(self.plan))
        self.plan['supply']['stages']='AP2112K-3.3'
        with self.assertRaisesRegex(ValueError,'稳压器'):
            compose(self.plan)

    def test_missing_led_rail_and_input(self):
        self.plan['indicators']['volts']='3.3'
        data = compose(self.plan)
        with self.assertRaisesRegex(ValueError,'分别指示'):
            check_request(self.request,data)
        with self.assertRaisesRegex(ValueError,'电压'):
            check_request('做块指示板',data)

    def test_polarity_checked_against_actual_holes(self):
        data = compose(self.plan)
        data['terminalMarks'] = data['terminalMarks'][:2]
        pads,strings = [],{}
        for ref,pin,net,label,x,y in data['terminalMarks']:
            pads.append(dict(xMm=x,yMm=y+3.6,pin=pin,net=net))
            strings['STRING',pin] = dict(layerId=3,x=x/MIL,y=-y/MIL,text=label,mirror=False,reverse=False)
        board = SimpleNamespace(pcb=strings,parts={'J1':{}},describe=lambda _:dict(pads=pads))
        self.assertEqual(check_terminals(data,board),2)
        pads[0]['xMm'],pads[1]['xMm'] = pads[1]['xMm'],pads[0]['xMm']
        with self.assertRaisesRegex(ValueError,'位置'):
            check_terminals(data,board)

    def test_never_build_without_local_flag(self):
        agent = self.agent()
        with patch.object(wish,'attempt',side_effect=AssertionError):
            self.assertEqual(agent.step('trial',{})['status'],'planned')
            with self.assertRaisesRegex(ValueError,'重复'):
                agent.step('trial',{})

    def test_repair_requires_failure_and_is_bounded(self):
        agent = self.agent(True)
        self.assertEqual(agent.step('repair',dict(action='spread',net=''))['status'],'invalid')
        with patch.object(wish,'attempt',return_value=dict(status='failed',issue='routing',net='X',actions=['spread'])) as execute:
            for i in range(wish.ATTEMPTS):
                if i:
                    self.assertEqual(agent.step('repair',dict(action='spread',net=''))['status'],'ready')
                result = agent.step('trial',{})
            self.assertEqual(result['status'],'blocked')
            with self.assertRaises(ValueError):
                agent.step('trial',{})
            self.assertEqual(execute.call_count,wish.ATTEMPTS)

    def test_ground_repair_keeps_original(self):
        agent = self.agent(True)
        before = deepcopy(agent.data)
        def ground(data,record):
            record['links']=[['A.2','B.2',2]]
            return dict(status='failed',issue='ground',actions=['bridge'])
        with patch.object(wish,'attempt',ground):
            agent.step('trial',{})
        self.assertEqual(agent.step('repair',dict(action='first',net='V5'))['status'],'invalid')
        agent.step('repair',dict(action='bridge',net=''))
        self.assertEqual(agent.data.pop('groundLinks'),[['A.2','B.2',2]])
        self.assertEqual(agent.data,before)

    def test_priority_search_stops_on_cycle(self):
        data = dict(priority=['X'])
        with patch.object(wish,'Router') as router:
            router.return_value.route.side_effect = [RouteError('blocked','B',(),()),None]
            self.assertEqual(wish.route_order(data,{},'A'),['A','B'])
            self.assertEqual(data['priority'],['B','A','X'])
            router.return_value.route.side_effect = RouteError('blocked','B',(),())
            with self.assertRaisesRegex(ValueError,'调整布局'):
                wish.route_order(data,{},'B')

    def test_join_branch_respects_other_copper(self):
        router = Router(dict(size=[8,8]),{})
        xy = lambda x,y:x+y*router.w
        trunk = {xy(x,x) for x in range(48,81)}
        route = [xy(x,56) for x in range(80,55,-1)]
        mask = router.mask[0]
        new = router.attach(route,trunk,mask,'P')
        self.assertIn(new[-1],trunk)
        self.assertNotEqual(new[-1],route[-1])
        mask[:] = -1
        self.assertEqual(router.attach(route,trunk,mask,'P'),route)

    def test_disconnected_requires_confirmed_ground(self):
        error = dict(net='GND',pos=dict(x=100,y=-100))
        group = dict(name='Connection Error',list=[dict(list=[error])])
        actual = {ref:dict(pads=[['2','GND',x,-100,0,['RECT',20,20],False]])
                  for ref,x in [('A',100),('B',190),('C',500)]}
        report = {'erc':[],'errors':[group],'all':actual}
        with patch.object(wish,'load',return_value=report):
            self.assertEqual(wish.disconnected(self.path,'GND'),[['A.2','B.2',2]])
            error['net']='V5'
            self.assertEqual(wish.disconnected(self.path,'GND'),[])

    def test_unknown_action_and_early_trial(self):
        agent = wish.Designer(self.request,True,self.path)
        for name in ('trial','shell','confirm'):
            with self.assertRaises(ValueError):
                agent.call(name,{})
        self.assertFalse(agent.attempts)
