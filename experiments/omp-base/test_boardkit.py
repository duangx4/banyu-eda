'''Portable contracts, routing and delivery. No project archives or network access required.'''
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from tools.boardkit.command import choose, MATCH
from tools.boardkit.delivery import check_breakouts, check_resistors, check_rules, group_lines, netlist, pin_table
from tools.boardkit.design import analyze, breakout_rows, check_devices, connections, read_design, revise, sheet, validate
from tools.boardkit.fabrication import integrity, manufacturing
from tools.boardkit.native import save
from tools.boardkit.operations import CATALOG, GROUPS, Toolbox, checked_run, local_plan
from tools.boardkit.router import Router, MIL


class BoardKitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.data = read_design(ROOT/'cases/boardkit/indicator.toml')
        self.core = read_design(ROOT/'cases/boardkit/core.toml')

    def test_full_breakout_retains_previous_interfaces(self):
        data = read_design(ROOT/'cases/boardkit/core48.toml')
        actual = connections(data)
        for ref,nets in connections(self.core).items():
            self.assertEqual(self.core['parts'][ref][0],data['parts'][ref][0])
            for pin,net in nets.items():
                if net or ref!='U1':
                    self.assertEqual(actual[ref][pin],net)
        rows = breakout_rows(data)
        self.assertEqual([int(r['pin']) for r in rows],list(range(1,49)))
        self.assertEqual(len({(p['xMm'],p['yMm']) for p in rows}),48)
        self.assertEqual([r['label'] for r in rows[::12]],['VBAT','PA3','PB12','PA14'])
        self.assertEqual([r['label'] for r in rows if r['net']=='V33'],['VBAT','VDDA','VDD1','VDD2','VDD3'])
        self.assertEqual([r['label'] for r in rows if r['net']=='GND'],['VSSA','VSS1','VSS2','VSS3'])
        self.assertEqual([(r['label'],r['net']) for r in rows if r['header']=='J9'][5:7],[('PA9','TX'),('PA10','RX')])
        self.assertFalse(breakout_rows(self.core))

    def test_reject_partial_duplicate_or_swapped_breakout(self):
        data = read_design(ROOT/'cases/boardkit/core48.toml')
        broken = deepcopy(data)
        del broken['breakouts']['U1']['J7']
        with self.assertRaisesRegex(ValueError,'未覆盖'):
            validate(broken)
        broken = deepcopy(data)
        broken['breakouts']['U1']['J8'][0] = 12
        with self.assertRaisesRegex(ValueError,'重复'):
            validate(broken)
        pins = data['parts']['J9'][1]
        with self.assertRaisesRegex(ValueError,'引出网络'):
            revise(data,[dict(op='wire',ref='J9',pins=pins.replace('TX RX','RX TX'))])

    def test_breakout_readback_rejects_mirrored_shifted_or_wrong_text(self):
        from types import SimpleNamespace
        data = read_design(ROOT/'cases/boardkit/core48.toml')
        parts,pcb = {},{}
        for i,r in enumerate(breakout_rows(data)):
            for ref,pin,layer in [(r['source'],r['pin'],1),(r['header'],r['slot'],12)]:
                parts.setdefault(ref,dict(pads=[]))['pads'].append(dict(pin=pin,net=r['net'],layer=layer,
                                                                       xMm=r['xMm'],yMm=r['yMm']))
            pcb['STRING',i] = dict(layerId=3,text=r['label'],x=r['textXmm']/MIL,y=-r['textYmm']/MIL,
                                   angle=r['angle'],fontSize=r['sizeMil'],origin='CENTER_MIDDLE',
                                   strokeWidth=5,mirror=False,reverse=False)
        board = SimpleNamespace(parts=parts,pcb=pcb,describe=lambda part:part)
        self.assertEqual(len(pin_table(check_breakouts(data,board)).splitlines()),49)
        initial = pcb['STRING',0]
        for change in (dict(mirror=True),dict(layerId=4),dict(angle=90),dict(text='VDD1'),dict(x=0)):
            pcb['STRING',0]=dict(initial,**change)
            with self.subTest(change=change),self.assertRaisesRegex(ValueError,'丝印'):
                check_breakouts(data,board)
        pcb['STRING',0] = initial
        parts['J7']['pads'][0]['yMm'] += 2.54
        with self.assertRaisesRegex(ValueError,'孔位'):
            check_breakouts(data,board)

    def test_catalog_and_read_only_boundary(self):
        self.assertEqual(len(GROUPS),8)
        self.assertEqual(len(CATALOG),25)
        self.assertIn('spacing',GROUPS['工程检查'])
        self.assertEqual(set(CATALOG)-{'create'},set(MATCH))
        def select(plan,call):
            self.assertNotIn('create',plan['catalog'])
            self.assertNotIn('BanyuCore',json.dumps(plan))
            self.assertEqual(call('power'),dict(items=3))
            self.assertEqual(call('compatibility'),dict(items=6))
            with self.assertRaises(ValueError):
                call('power')
            with self.assertRaises(ValueError):
                call('create')
        result = choose(Toolbox(self.core),'',select=select)
        self.assertEqual(result['steps'],['power','compatibility'])
        self.assertEqual(result['results']['power']['V5']['loadMa'],254.3)

    def test_incomplete_model_audit_cannot_pass(self):
        for request in ('全面检查','检查装配间距'):
            with self.assertRaisesRegex(ValueError,'spacing'):
                choose(Toolbox(self.core),request,select=lambda plan,call:call('layout'))

    def test_merged_diagonal_is_exact_on_export_grid(self):
        key = ('P',1,.24)
        pieces = [['P',1,29.4,10.05,25.45,14,.24],['P',1,29.4,10.05,37.05,2.4,.24]]
        merged = group_lines([['P',1,37.05,2.4,25.45,14,.24]])[key]
        self.assertTrue(merged.equals(group_lines(pieces)[key]))
        pieces[0][2] += .0001
        self.assertFalse(merged.equals(group_lines(pieces)[key]))

    def test_ground_links_use_actual_plane_vias(self):
        data = dict(size=[14,10],ground='RET',groundLinks=[['A.1','B.1',2]])
        actual = {ref:dict(pads=[['1','RET',x/MIL,-5/MIL,0,['RECT',20,20],False]])
                  for ref,x in [('A',2),('B',12)]}
        route = Router(data,actual).route()
        self.assertEqual(len(route['vias']),2)
        bridge, = [row for row in route['lines'] if row[1]==2]
        self.assertEqual({tuple(v[1:]) for v in route['vias']},{tuple(bridge[2:4]),tuple(bridge[4:6])})
        data['groundLinks'][0][1]='MISSING.1'
        with self.assertRaisesRegex(ValueError,'地网连接点'):
            Router(data,actual).route()

    def test_overlapping_diagonal_exposes_the_same_fork_before_and_after_export(self):
        branch = [['N',1,50.75,37.65,49.55,36.45,.18],['N',1,49.55,36.45,47.75,36.45,.18]]
        before = branch + [['N',1,50.75,37.65,46.75,33.65,.18]]
        after = branch + [['N',1,49.55,36.45,46.75,33.65,.18]]
        hit, = integrity(before,[])['acute']
        self.assertEqual(hit['xy_mm'],[49.55,36.45])
        self.assertEqual(integrity(after,[])['acute'],[hit])
        self.assertTrue(integrity(before,[['N',49.55,36.45]])['acute'][0]['at_via'])

    def test_offline_combination_and_missing_inputs(self):
        box = Toolbox(self.data)
        self.assertEqual(choose(box,'检查电源、LED 和板框')['steps'],['power','calculate','outline'])
        for name in ('rules','optimize','reroute','create','unknown'):
            with self.subTest(name=name),self.assertRaises(ValueError):
                choose(box,'',[name])
        with self.assertRaises(ValueError):
            choose(box,'')

    def test_add_remove_wire_and_place_are_atomic(self):
        original = deepcopy(self.data)
        batch = [dict(op='remove',ref='C20'),dict(op='add',ref='C99',section='01    INPUT',
                 part=['cap','AUX RETURN',11,7,270]),dict(op='wire',ref='C99',pins={'1':'LOGIC','2':'RETURN'}),
                 dict(op='place',ref='C99',at=[12,8,90])]
        data = revise(self.data,batch)
        self.assertEqual(connections(data)['C99']['1'],'LOGIC')
        self.assertEqual(data['parts']['C99'][2:],[12,8,90])
        self.assertNotIn('C20',data['refs'])
        self.assertEqual(set(Toolbox(data,base=original).read('diff')['parts']),{'C99','C20'})
        with self.assertRaises(ValueError):
            revise(self.data,batch+[dict(op='place',ref='C99',at=[0,0,45])])
        self.assertEqual(self.data,original)

    def test_resistor_budget_is_bound_to_replacement_and_bom(self):
        replacement = dict(op='replace',ref='R11',device='alt')
        data = revise(self.data,[replacement])
        self.assertEqual(analyze(data)['led']['R11']['currentMa'],.3)
        with self.assertRaisesRegex(ValueError,'标称值'):
            revise(self.data,[dict(replacement,ohms=1000)])
        bom = {'R11':{'Value':'10kΩ'},'R12':{'Value':'1kΩ'}}
        check_resistors(data,bom)
        with self.assertRaisesRegex(ValueError,'BOM'):
            check_resistors(self.data,bom)

    def test_invalid_power_inputs_before_build(self):
        for rail,index,number in [('V33',0,3.7),('V5',2,499),('V5',4,1.1),('VIN12',0,float('nan'))]:
            data = deepcopy(self.core)
            data['rails'][rail][index] = number
            with self.subTest(rail=rail), self.assertRaises(ValueError):
                analyze(data)
        with self.assertRaisesRegex(ValueError,'LED'):
            revise(self.data,[dict(op='wire',ref='LED1',pins='RETURN HIGH')])

    def test_stale_or_ambiguous_design(self):
        for op in (dict(op='remove',ref='LED1'),dict(op='remove',ref='R11'),
                   dict(op='wire',ref='P7',pins='LONE RETURN LOGIC'),dict(op='width',net='UNKNOWN',mm=.2)):
            with self.subTest(op=op),self.assertRaises(ValueError):
                revise(self.data,[op])
        self.data['keepouts'] = [[31,19,2,1]]
        with self.assertRaises(ValueError):
            validate(self.data)

    def test_actual_pin_map_and_conflicting_bom(self):
        spec = sheet(self.data)
        parts,picks,items = {},{},{}
        for ref,t in spec['catalog'].items():
            pins = spec['expected'][ref]
            parts[ref] = dict(mpn=t['mpn'],pins=[[n] for n in pins])
            picks[ref] = [t[k] for k in ('code','mpn','footprint')]
            props = {'Designator':ref,'Manufacturer Part':t['mpn'],'Supplier Part':t['code'],'FootprintName':t['footprint']}
            items[ref] = dict(props=props,pinInfoMap={n:dict(net=v) for n,v in pins.items()})
        actual = dict(picks=picks,parts=parts)
        check_devices(spec,actual)
        picks['P7'][0] = 'C0'
        with self.assertRaisesRegex(ValueError,'封装'):
            check_devices(spec,actual)
        target = self.tmp/'nets.json'
        save(target,dict(components=items))
        self.assertEqual(netlist(target,spec),15)
        items['LED1']['pinInfoMap']['1']['net'] = 'LOW'
        save(target,dict(components=items))
        with self.assertRaisesRegex(ValueError,'逐脚'):
            netlist(target,spec)

    def test_local_rebuild_scope(self):
        previous = (self.data,None,{'lines':[]},None)
        changed = revise(self.data,[dict(op='width',net='AUX',mm=.45)])
        self.assertIs(local_plan(previous,changed,['AUX']),previous[2])
        for nets in ([],['LOGIC'],['AUX','MISSING']):
            with self.assertRaises(ValueError):
                local_plan(previous,changed,nets)
        changed['parts']['C20'][2] += .1
        with self.assertRaises(ValueError):
            local_plan(previous,changed,['AUX'])

    def test_two_layer_route_keepout_and_selective_reuse(self):
        from shapely.geometry import box, LineString
        data = dict(size=[14,10],ground='RET',keepouts=[[6,2,2,3]],widths={'SIG':.2})
        actual = {ref:dict(pads=[['1',net,x/MIL,-y/MIL,0,['RECT',20,20],False]])
                  for ref,net,x,y in [('A','SIG',2,3),('B','SIG',12,3),('C','RET',2,8),('D','RET',12,8)]}
        first = Router(data,actual).route()
        self.assertEqual(len(first['vias']),2)
        data['widths']['SIG'] = .4
        second = Router(data,actual).route(first,['SIG'])
        self.assertEqual(first['vias'],second['vias'])
        self.assertEqual([l for l in first['lines'] if l[0]=='RET'],[l for l in second['lines'] if l[0]=='RET'])
        self.assertTrue(any(l[0]=='SIG' for l in second['lines']))
        for net,layer,x,y,a,b,width in second['lines']:
            self.assertGreater(LineString([(x,y),(a,b)]).distance(box(6,2,8,5)),width/2)
            if net=='SIG':
                self.assertEqual(width,.4)
        data['keepouts'] = [[6,0,2,10]]
        with self.assertRaises(ValueError):
            Router(data,actual).route()

    def test_unverified_or_changed_archive(self):
        info = dict(passed=False,current='verified',archiveSha256='0'*64,analysis=analyze(self.data))
        save(self.tmp/'run.json',info)
        with self.assertRaisesRegex(ValueError,'已验收'):
            checked_run(self.tmp)
        save(self.tmp/'run.json',dict(info,passed=True))
        save(self.tmp/'design.json',self.data)
        (self.tmp/'RailCheck-review.zip').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'摘要'):
            checked_run(self.tmp)

    def test_duplicate_rule_groups_rejected(self):
        report = dict(erc=[],errors=[],detailed=dict(state='passed',failedItems=0,totalCount=0,violations=[],
                      groups=[dict(name='Connection Error',count=0)]*8))
        with self.assertRaisesRegex(ValueError,'DRC'):
            check_rules(report)

    def test_sheet_warnings_are_not_waived(self):
        report = dict(erc=[dict(rule='OBJECTOUTSIDESHEET',type='warn')]*22, detailed={})
        with self.assertRaisesRegex(ValueError,'OBJECTOUTSIDESHEET.*22'):
            check_rules(report)

    def test_gerber_renumbering_is_not_a_change_of_copper(self):
        def make(number,diameter):
            path = self.tmp/'layers.zip'
            with ZipFile(path,'w') as z:
                for ext in ('GTL','GBL','GTS','GBS','GTO','GKO','GTP'):
                    z.writestr('Gerber_A.'+ext,f'%ADD{number}C,{diameter}*%\nG54D{number}*\nX120000Y450000D03*\nM02*')
            return manufacturing(path)
        self.assertEqual(make(10,.5),make(33,.5))
        self.assertNotEqual(make(10,.5),make(10,.6))
