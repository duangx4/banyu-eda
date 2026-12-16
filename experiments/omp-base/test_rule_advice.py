'''Exercise project rule reviews without editor sessions or private archives.'''
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import tomllib
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from tools.boardkit import command
from tools.boardkit.design import read_design, revise
from tools.boardkit.native import load, save
from tools.boardkit.rule_advice import advise, assess, read_profile


class RuleAdviceTests(unittest.TestCase):
    def setUp(self):
        self.cases = ROOT/'cases/boardkit'
        self.data = read_design(self.cases/'indicator.toml')
        self.raw = (self.cases/'indicator-rules.toml').read_bytes()
        self.profile = read_profile(self.raw,self.data)
        self.lines = [['AUX',1,i,1,i+1,1,.30] for i in range(4)]
        self.vias = [['RETURN',4,4,.30,.60]]
        self.dfm = {'silkToMaskMm':.07249}

    def test_recommends_only_the_verified_eco(self):
        self.lines.append(['LOGIC',1,1,5,4,5,.30])
        before = assess(self.data,self.profile,self.lines,self.vias,self.dfm)
        self.assertEqual(before['status'],'conflict')
        row, = [r for r in before['checks'] if r['status']=='conflict']
        self.assertEqual((row['scope'],row['below'],row['segments']),('AUX',4,4))
        self.assertEqual(row['affected'][0],dict(layer=1,startMm=[0,1],endMm=[1,1],widthMm=.30))
        with (self.cases/'widen.toml').open('rb') as f:
            self.assertEqual(before['suggestedChanges'],tomllib.load(f)['changes'])
        updated = revise(self.data,before['suggestedChanges'])
        for line in self.lines[:4]:
            line[-1] = updated['widths']['AUX']
        after = assess(updated,self.profile,self.lines,self.vias,self.dfm)
        self.assertEqual((after['status'],after['suggestedChanges']),('met',[]))

    def test_stricter_manufacturing_floor_and_mixed_widths(self):
        self.profile['fabrication']['minTrackMm'] = .5
        self.lines[-1][-1] = .6
        result = assess(self.data,self.profile,self.lines,self.vias,self.dfm)
        self.assertEqual(result['checks'][0]['limitMm'],.5)
        self.assertEqual(result['checks'][0]['below'],3)
        self.assertEqual(result['suggestedChanges'],[dict(op='width',net='AUX',mm=.6)])
        self.profile['minWidthMm']['AUX'] = 2.5
        result = assess(self.data,self.profile,self.lines,self.vias,self.dfm)
        self.assertEqual((result['status'],result['suggestedChanges']),('conflict',[]))

    def test_explicit_limits_are_inclusive_and_use_actual_geometry(self):
        self.profile['minWidthMm']['AUX'] = .3
        self.profile['maxLengthMm'] = {'AUX':4}
        self.profile['fabrication'].update(minDrillMm=.30,minAnnularRingMm=.15,minSilkToMaskMm=.07249)
        result = assess(self.data,self.profile,self.lines,self.vias,self.dfm)
        self.assertEqual(result['status'],'met')
        self.profile['maxLengthMm']['AUX'] = 3.9
        self.vias.append(['AUX',3,4,.28,.56])
        result = assess(self.data,self.profile,self.lines,self.vias,{'silkToMaskMm':.04})
        failed = {r['field']:r for r in result['checks'] if r['status']=='conflict'}
        self.assertEqual(set(failed),{'maxLengthMm','minDrillMm','minAnnularRingMm','minSilkToMaskMm'})
        self.assertEqual(failed['maxLengthMm']['excessMm'],.1)
        self.assertEqual(failed['minAnnularRingMm']['actualMm'],.14)
        self.assertEqual(result['suggestedChanges'],[])

    def test_missing_trace_or_missing_dfm_never_passes(self):
        self.profile['maxLengthMm']['AUX'] = 10
        result = assess(self.data,self.profile,[],[],{})
        self.assertEqual(result['status'],'review')
        self.assertEqual(result['suggestedChanges'],[])
        states = {r['field']:r['status'] for r in result['checks']}
        self.assertEqual(states['minDrillMm'],'notApplicable')
        for key in ('minWidthMm','maxLengthMm','minSilkToMaskMm','minTrackMm'):
            self.assertEqual(states[key],'unknown')

    def test_unknown_fields_wrong_targets_and_invalid_limits(self):
        head = b'board="RailCheck"\nsource="fixture"\n'
        for extra in ('','voltage=2','minWidthMm={MISSING=0.3}','maxLengthMm=4','fabrication={minRing=1}',
                      'minWidthMm={AUX=true}','maxLengthMm={AUX=inf}','minWidthMm={AUX=nan}',
                      'fabrication={minDrillMm=0}','minWidthMm={AUX=-1}'):
            with self.subTest(extra=extra),self.assertRaises(ValueError):
                read_profile(head+extra.encode(),self.data)
        with self.assertRaisesRegex(ValueError,'工程名'):
            read_profile((self.cases/'inlet-rules.toml').read_bytes(),self.data)
        with self.assertRaisesRegex(ValueError,'来源'):
            read_profile(b'board="RailCheck"\nminWidthMm={AUX=0.4}',self.data)

    def test_review_cannot_start_a_build_or_call_a_model(self):
        for extra in (['--build'],['--report'],['--library','C123'],['--model','deepseek'],
                      ['--changes','other.toml'],['--nets','AUX'],['--use','rules']):
            with self.subTest(extra=extra),patch.object(command,'Toolbox') as box,redirect_stderr(StringIO()),self.assertRaises(SystemExit):
                try:
                    command.main(['--run','unused','--rule-profile','rule.toml',*extra],self.fail)
                finally:
                    box.assert_not_called()

    def test_cli_keeps_native_and_project_results_separate(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        save(folder/'design.json',self.data)
        native = dict(erc=0,strictDrc=0,groups=8)
        board = SimpleNamespace(pcb={('RULE_TEMPLATE','RULE_TEMPLATE'):{'name':'test'}},digest='abc')
        info = dict(checks=dict(native,pcbSha256='abc',dfm=self.dfm),archiveSha256='def')
        box = SimpleNamespace(previous=True,data=self.data,original=self.data,board=board,report=info,
                              options={'rules'},read=lambda name:dict(native))
        args = ['--run',str(folder),'--rule-profile',str(self.cases/'indicator-rules.toml')]
        with patch.object(command,'RUNS',folder), patch.object(command,'Toolbox',return_value=box), \
             patch('tools.boardkit.delivery.copper',return_value=(self.lines,self.vias)),redirect_stdout(StringIO()):
            self.assertEqual(command.main(args,self.fail),1)
            report, = folder.glob('kit-report-*/report.json')
            saved = load(report)
            self.assertEqual(saved['results']['rules'],native)
            result = saved['ruleAdvice']
            self.assertEqual(result['native']['template'],'test')
            self.assertEqual(result['schematic']['rails']['AUX']['marginMa'],17)
            self.assertFalse(result['applied'] or result['approved'])
            self.assertEqual(result['project']['status'],'conflict')
            for line in self.lines:
                line[-1] = .45
            self.assertEqual(command.main(args,self.fail),0)
            with self.assertRaisesRegex(ValueError,'摘要不符'):
                advise(box,self.raw,dict(native,groups=7))
            box.data = revise(self.data,[dict(op='width',net='AUX',mm=.45)])
            with self.assertRaisesRegex(ValueError,'未变更'):
                advise(box,self.raw,native)
