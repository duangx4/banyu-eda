'''Offline tests for two task transports, the local consent boundary and native delivery checks.'''
from copy import deepcopy
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
from exercise_task import REQUEST, ELECTRICAL, MECHANICAL
from tools.boardkit import intake, task_cli, tasks, wish
from tools.boardkit.native import load, save

FACTS = {**ELECTRICAL,**MECHANICAL}
PLAN = dict(supply=dict(vin=12,stages='K7805-500R3 AP2112K-3.3',output=True),
            indicators=dict(volts='5 3.3',ohms=1000),controller=dict(part='STM32F103C8T6',pins='all'),
            layout=dict(side='left',turn=0,pitch=20,margin=1))


class ContractTests(unittest.TestCase):
    def test_power_uses_answers_not_sample_loads(self):
        data = intake.design(PLAN,FACTS)
        table = intake.interface(data,FACTS)
        rails = table['power']['rails']
        self.assertEqual([rails[n]['loadMa'] for n in ('V12','V5','V33')],[127.24,244.3,131.3])
        self.assertEqual([rails[n]['lossMw'] for n in ('V5','V33')],[305.375,223.21])
        self.assertEqual(table['plugMarginMm'],5)
        self.assertEqual(len(table['pinout']),48)
        self.assertEqual(table['connectors']['J1']['pins'],{'1':'V12','2':'GND'})
        self.assertEqual(table['connectors']['J2']['pins'],{'1':'V5','2':'GND','3':'V33'})

    def test_conflicts_are_not_sample_defaults(self):
        for key,value in dict(vin=24,pin1='ground',widthMm=75,heightMm=47,freeMm=18,harness='other',
                              mcu='STM32',mcuMa=0,side='top',supplyMa=1,load5Ma=500,load33Ma=-1,
                              ldoMw=110,buckMw=120,headers=False,outputs='none').items():
            with self.subTest(key=key):
                self.assertTrue(intake.issues({**FACTS,key:value},REQUEST)[1])
        for request in ('STM32F407VGT6','24 V 输入','不要主控','给 VBAT 外接电池'):
            self.assertIn('request',intake.issues(FACTS,request)[1])

    def test_selected_led_and_mechanical_constraints_are_rechecked(self):
        for changes in [dict(widthMm=81),dict(heightMm=53),dict(side='right'),dict(ldoMw=222),dict(buckMw=302)]:
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                intake.design(PLAN,{**FACTS,**changes})
        for key,change in [('supply',dict(output=False)),('indicators',dict(volts='5')),('controller',dict(pins='swd'))]:
            plan = deepcopy(PLAN)
            plan[key].update(change)
            with self.assertRaises(ValueError):
                intake.design(plan,FACTS)

    def test_explicit_source_voltage_is_not_an_output(self):
        for text in ('用 5 V 输入做 STM32 主控板','直流输入：3.3伏','VIN=5V','5 V 直供','STM32F407'):
            with self.subTest(text=text):
                self.assertIn('request',intake.issues(FACTS,text)[1])
        for text in ('STM32F103，12 V 输入，5 V 和 3.3 V 输出',intake.brief(FACTS),'输入电压为 DC 12 V'):
            self.assertEqual(intake.issues(FACTS,text),([],{}))


class TaskTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(tasks,'RUNS',self.root))
        self.entry = tasks.submit(REQUEST,'terminal')
        self.task = self.entry['id']

    def filled(self):
        return tasks.answer(self.task,1,FACTS,'local evidence')

    def proposal(self):
        self.filled()
        def planning(bun,request,build,*,facts,approved):
            self.assertFalse(build)
            self.assertIsNone(approved)
            self.assertNotIn(self.task,request)
            self.assertNotIn('local evidence',request)
            self.assertNotIn(REQUEST,request)
            folder = self.root/'wish-12345678'
            folder.mkdir()
            save(folder/'design.json',intake.design(PLAN,facts))
            return dict(session=folder.name,model=wish.MODEL,omp='19.6.0',status='planned',attempts=[],
                        inputSha256=wish.digest(request),interfaceSha256=wish.digest(facts),tools=['trial'],
                        sourceSha256=wish.digest(wish.implementation()),elapsedSec=1,plan=PLAN)
        with patch.object(wish,'run',planning):
            state = tasks.plan(self.task,2,'mock')
        self.assertEqual(state['status'],'awaiting_confirmation')
        return state['proposal']

    def test_cross_round_sources_and_consistent_entry_points(self):
        self.assertEqual(self.entry['status'],'clarify')
        first = task_cli.dispatch(dict(action='answer',id=self.task,revision=1,answers=ELECTRICAL,source='EE'))
        self.assertEqual({q['field'] for q in first['questions']},MECHANICAL.keys())
        self.assertEqual(tasks.current(self.task),first)
        second = tasks.answer(self.task,2,MECHANICAL,'ME')
        self.assertEqual(second['status'],'ready')
        self.assertEqual(second['sources']['pin1'],dict(source='ME',revision=3))
        self.assertEqual(second['sources']['vin'],dict(source='EE',revision=2))
        self.assertEqual(task_cli.dispatch(dict(action='status',id=self.task)),second)

    def test_local_review_shows_live_power_and_harness_values(self):
        proposal = self.proposal()
        with redirect_stdout(StringIO()) as text:
            task_cli.review_summary(tasks.current(self.task),proposal)
        for value in ('1 脚 V12','2 脚 GND','127.24 mA','305.375 mW','223.21 mW','余量 5 mm','48 脚','VBAT'):
            self.assertIn(value,text.getvalue())

    def test_host_records_one_resume_and_blocks_unfinished_plans(self):
        self.filled()
        with patch.object(wish,'RUNS',self.root),patch.object(wish.subprocess,'Popen') as spawn,\
                patch.object(wish,'attempt') as attempt,redirect_stdout(StringIO()):
            worker = spawn.return_value.__enter__.return_value
            worker.wait.return_value = 0
            worker.poll.return_value = 0
            def respond(actions):
                worker.stdin = StringIO()
                steps = [dict(model=wish.MODEL,omp='19.6.0',round=i,name=name,args=args)
                         for i,(name,args) in enumerate(actions.items(),1)]
                done = dict(model=wish.MODEL,omp='19.6.0',tools=list(actions),continuedAfter=1)
                worker.stdout = StringIO(''.join(json.dumps(msg)+'\n' for msg in [*steps,dict(done=done)]))
            respond({'supply':PLAN['supply']})
            with self.assertRaisesRegex(ValueError,'续问后'):
                tasks.plan(self.task,2,'mock')
            stopped = tasks.current(self.task)
            self.assertEqual(stopped['status'],'blocked')
            self.assertNotIn('proposal',stopped)
            respond({**PLAN,'trial':{}})
            complete = tasks.plan(self.task,stopped['revision'],'mock')
            self.assertEqual(complete['status'],'awaiting_confirmation')
            self.assertEqual(complete['planning']['continuedAfter'],1)
            self.assertEqual(complete['planning']['tools'],[*PLAN,'trial'])
            self.assertEqual(complete['proposal']['plan'],PLAN)
            attempt.assert_not_called()

    def test_missing_conflicting_and_unknown_inputs_do_not_call_model(self):
        with patch.object(wish,'run') as model:
            with self.assertRaises(ValueError):
                tasks.plan(self.task,1,'mock')
            with self.assertRaises(ValueError):
                tasks.answer(self.task,1,{'approve':True},'x')
            bad = tasks.answer(self.task,1,dict(FACTS,pin1='ground',freeMm=10),'bad')
            self.assertEqual(set(bad['conflicts']),{'pin1','freeMm'})
            with self.assertRaises(ValueError):
                tasks.plan(self.task,2,'mock')
            self.assertEqual(tasks.answer(self.task,2,dict(pin1='positive',freeMm=24),'ME')['status'],'ready')
            model.assert_not_called()

    def test_agent_cannot_approve_inject_or_start_unauthorised_model(self):
        self.filled()
        for body in [dict(action='review'),dict(action='build'),dict(action='answer',revision=2,answers=FACTS,
                     source='ME',approve=True),dict(action='plan',revision=2),dict(action='status',path='override'),
                     dict(action='answer',revision=None,source='ME',answers=MECHANICAL)]:
            with self.subTest(body=body),self.assertRaises(ValueError):
                task_cli.dispatch(dict(id=self.task,**body))
        with self.assertRaises(ValueError):
            task_cli.parse_fields(['vin=12','vin=5'])
        with self.assertRaises(ValueError):
            json.loads('{"id":1,"id":2}',object_pairs_hook=task_cli.pairs)

    def test_stale_writer_and_record_drift(self):
        self.filled()
        with self.assertRaisesRegex(ValueError,'版本'):
            tasks.answer(self.task,1,MECHANICAL,'late')
        with self.assertRaisesRegex(ValueError,'版本'):
            tasks.record(self.entry,'ready')
        for bad in ('../'+self.task,self.task+'/..','task-invalid'):
            with self.assertRaises(ValueError):
                tasks.current(bad)
        path = self.root/self.task/'00000002.json'
        state = load(path)
        state['answers']['load5Ma'] = 25
        save(path,state)
        with self.assertRaisesRegex(ValueError,'记录已变化'):
            tasks.current(self.task)

    def test_changed_load_and_wrong_code_invalidate_consent(self):
        proposal = self.proposal()
        with patch.object(wish,'run') as run:
            with self.assertRaises(ValueError):
                tasks.build(self.task,4,'wrong','mock',source='fixture')
            with patch.object(wish,'implementation',return_value={}):
                with self.assertRaises(ValueError):
                    tasks.build(self.task,4,proposal['code'],'mock',source='fixture')
            update = tasks.answer(self.task,4,{'load5Ma':120},'changed')
            self.assertNotIn('proposal',update)
            for rev in (4,5):
                with self.assertRaises(ValueError):
                    tasks.build(self.task,rev,proposal['code'],'mock',source='fixture')
            run.assert_not_called()

    def test_failure_consumes_confirmation_and_prevents_duplicate_build(self):
        proposal = self.proposal()
        with patch.object(wish,'run',side_effect=RuntimeError('interrupted')) as run:
            with self.assertRaisesRegex(RuntimeError,'interrupted'):
                tasks.build(self.task,4,proposal['code'],'mock',source='fixture')
            self.assertEqual(tasks.current(self.task)['status'],'blocked')
            with self.assertRaises(ValueError):
                tasks.build(self.task,4,proposal['code'],'mock',source='fixture')
            run.assert_called_once()
        with self.assertRaises(ValueError):
            tasks.result(self.task)

    def test_model_cannot_change_confirmed_geometry_or_repair_scope(self):
        proposal = self.proposal()
        agent = wish.Designer(intake.brief(FACTS),True,self.root,facts=FACTS,approved=proposal)
        self.assertEqual(agent.step('layout',PLAN['layout'])['status'],'invalid')
        agent.data['parts']['J3'][2] += .1
        with patch.object(wish,'attempt') as trial:
            with self.assertRaisesRegex(ValueError,'超出'):
                agent.step('trial',{})
            trial.assert_not_called()
        agent.data = intake.design(PLAN,FACTS)
        with patch.object(wish,'attempt',return_value=dict(status='failed',issue='spacing',actions=['spread','separate'])):
            self.assertEqual(agent.step('trial',{})['status'],'blocked')

    def test_only_routing_can_change_after_failed_attempt(self):
        proposal = self.proposal()
        agent = wish.Designer(intake.brief(FACTS),True,self.root,facts=FACTS,approved=proposal)
        with patch.object(wish,'attempt',return_value=dict(status='failed',issue='routing',net='PA12',actions=['spread','first'])):
            self.assertEqual(agent.step('trial',{})['actions'],['first'])
        self.assertEqual(agent.step('repair',dict(action='spread',net=''))['status'],'invalid')
        agent.data['priority'].insert(0,'PA12')
        intake.check_scope(agent.data,proposal,FACTS)
        agent.data['parts']['J1'][1]='GND V12'
        with self.assertRaises(ValueError):
            intake.check_scope(agent.data,proposal,FACTS)
