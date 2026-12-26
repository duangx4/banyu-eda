"""TRACK cross-check contract. Synthetic examples, no native installation or model."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from .m10_tracks import CELLS, compare, evaluate, local_path, inspect


def board(top=4,bottom=4,minimum=5):
    rule = dict(ruleName='A',ruleState='DEFAULT',ruleType='TRACK',
                ruleContext=dict(unit='mm',track=dict(isOpen=True,content=[
                    dict(layerId=1,stroMin=minimum,stroDef=10,stroMax=100)])))
    return dict(identity=dict(boardId='test',sheetId='s',schematicId='sch',pcbId='p'),
                pcbSha256='a'*64,units='mil',copperLayers=[1,2],netClasses=[],ruleSelectors=[],
                excludedPanelCount=0,rules=[rule],objects=[
                    dict(kind='trace',id=key,layer=i,net='test',start=[0,0],end=[i,1],width=w,locked=False)
                    for i,(key,w) in enumerate([('A',top),('B',bottom)],1)])


class TrackTests(unittest.TestCase):
    def setUp(self):
        self.base = board()
        self.new = board(8,4,3)
        self.pair = ((self.base,{'a':'a'*64}),(self.new,{'b':'b'*64}))

    def test_three_zeros(self):
        for candidate,expected,failures in [(board(8,8),'fixed_under_original',[]),
                (board(minimum=3),'depends_on_relaxation',['A','B']),(self.new,'mixed',['B'])]:
            row = compare(self.base,candidate)
            self.assertEqual(row['result'],expected)
            self.assertEqual(row['candidateViolations']['underOriginalLimit'],failures)
            self.assertEqual(row['candidateViolations']['underCurrentLimit'],[])
            self.assertEqual(row['source'],'saved_estimate')
            self.assertFalse(row['wholeBoardAccepted'])

    def test_equality_is_not_a_failure(self):
        self.assertEqual(compare(board(5,5),board(5,5))['result'],'no_initial_violation')
        self.assertEqual(compare(self.base,board(5,5))['counts']['newOld'],0)

    def test_tightening(self):
        row = compare(board(5,6),board(5,6,6))
        self.assertEqual(row['result'],'violations_remain')
        self.assertEqual(row['rows'][0]['cause'],'new_violation')

    def test_masked_regression(self):
        row = compare(board(6,6),board(4,6,3))
        self.assertEqual(row['rows'][0]['cause'],'newly_masked')
        self.assertEqual(row['result'],'depends_on_relaxation')

    def test_unused(self):
        rule = dict(deepcopy(self.new['rules'][0]),ruleState='NORMAL',ruleName='idle')
        new = board()
        new['rules'].append(rule)
        row = compare(self.base,new)
        self.assertEqual(row['counts'],dict.fromkeys(CELLS,2))
        self.assertTrue(row['unusedTrackChanged'])

    def test_approval_never_changes_cause(self):
        for value,status in [(3,'caller_declared_new_limit'),(5,'different_from_declared_limit'),
                             (None,'not_inferred')]:
            row = evaluate(self.pair,approved_min_mil=value)
            self.assertEqual(row['approval'],status)
            self.assertEqual(row['result'],'mixed')
            self.assertFalse(row['wholeBoardAccepted'])
        for invalid in (True,-1,0,float('nan'),float('inf')):
            with self.assertRaises(ValueError):
                evaluate(self.pair,approved_min_mil=invalid)

    def test_no_guessing(self):
        for delta in (dict(netClasses=['c']),dict(excludedPanelCount=1),dict(copperLayers=[1,2,15]),
                      dict(units='mm'),dict(ruleSelectors=[dict(ruleSelect=['NET','n'],ruleKeyValue={'TRACK':'other'})])):
            with self.assertRaises(ValueError):
                compare(self.base,dict(self.new,**delta))
        self.new['rules'][0]['ruleContext']['track']['content'].append(dict(layerId=2))
        with self.assertRaisesRegex(ValueError,'layer_override'):
            compare(self.base,self.new)

    def test_changed_identity_or_geometry(self):
        for delta in (dict(net='other'),dict(start=[0,.01]),dict(layer=2),dict(locked=True),
                      dict(id='C'),dict(width=float('nan')),dict(width=120)):
            other = deepcopy(self.new)
            other['objects'][0].update(delta)
            with self.assertRaises(ValueError):
                compare(self.base,other)
        self.new['identity']['pcbId']='other'
        with self.assertRaisesRegex(ValueError,'different_board'):
            compare(self.base,self.new)

    def test_unrecognized_rules_are_not_defaults(self):
        for key,value in [('unit','mil'),('priority',1)]:
            new = deepcopy(self.new)
            new['rules'][0]['ruleContext'][key] = value
            with self.assertRaises(ValueError):
                compare(self.base,new)
        self.new['rules'][0]['ruleState'] = 'UNKNOWN'
        with self.assertRaisesRegex(ValueError,'ambiguous_default'):
            compare(self.base,self.new)

    def test_unsupported_objects(self):
        for kind in ('arc','bezier','polyline','constraint'):
            new = deepcopy(self.new)
            new['objects'].append(dict(kind=kind))
            with self.assertRaises(ValueError):
                compare(self.base,new)

    def test_no_initial_violation_is_not_a_repair(self):
        result = compare(board(6,7), board(8,7))
        self.assertEqual(result['result'],'no_initial_violation')
        self.assertEqual(result['rows'][0]['cause'],'width_changed')
        self.assertEqual(result['counts'],dict.fromkeys(CELLS,0))

    def test_stale_and_malformed_records(self):
        result = evaluate(self.pair)
        record = {k:result[k] for k in ('oldProject','newProject','oldPcb','newPcb')}
        record.update(format='banyu.track/1',cli='4.1.128.eafc08c8',cells={})
        for k,ids in zip(CELLS,['AB','','B',''],strict=True):
            errors = [dict(id=x,layer=1 if x=='A' else 2,widthMil=4) for x in ids]
            record['cells'][k] = dict(minMil=5 if k.endswith('Old') else 3,name='A',
                                    total=len(ids),failedItems=0,groups=8,errors=errors)
        self.assertEqual(evaluate(self.pair,record)['source'],'matched_local_cli_record')
        with self.assertRaisesRegex(ValueError,'record_format'):
            evaluate(self.pair,dict(record,cli='another'))
        with self.assertRaisesRegex(ValueError,'incomplete_matrix'):
            evaluate(self.pair,dict(record,cells={}))
        for key in ('oldProject','newProject','oldPcb','newPcb'):
            with self.assertRaisesRegex(ValueError,'stale_report'):
                evaluate(self.pair,dict(record,**{key:'changed'}))
        for delta in (dict(total=0),dict(failedItems=1),dict(groups=7),dict(minMil=3),dict(errors=[])):
            bad = deepcopy(record)
            bad['cells']['newOld'].update(delta)
            with self.assertRaisesRegex(ValueError,'record_mismatch'):
                evaluate(self.pair,bad)

    def test_workspace_boundaries(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for path in ('..','x/../y',str(root),'C:outside',''):
                with self.assertRaises(ValueError):
                    local_path(root,path)
            self.assertEqual(inspect(root,root,'missing',None,None)['status'],'unknown')

    def test_limit_does_not_change_counts(self):
        for item in (self.base,self.new):
            item['objects'] = [dict(item['objects'][1],id=str(i)) for i in range(120)]
        row = compare(self.base,self.new)
        self.assertTrue(row['candidateViolations']['truncated'])
        self.assertEqual(len(row['candidateViolations']['underOriginalLimit']),100)
        self.assertEqual(row['counts']['newOld'],120)
