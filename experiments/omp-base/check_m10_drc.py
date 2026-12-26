"""Native TRACK lab. Use the official CLI only on fresh isolated copies."""
import argparse
from pathlib import Path
import json
import subprocess
import shutil
import time

from check_m9_roundtrip import CLI, ROOT, SOURCE, PCB, PINNED, extract, snapshot
from check_path_ab import save, digest
from m10_native import new_run, read, equivalent, session_id
from tools.boardkit.m10_tracks import describe, load_project, evaluate, CELLS

VERSION = '4.1.128.eafc08c8'
DRC_GROUPS = {'Clearance Error', 'Clearance Error in the same footprint', 'Physical Error',
              'Differential Pair Error', 'Connection Error', 'Netlist Error', 'Panel Interference',
              'Creepage Error'}

DEMO_ID = '52caa9452ee66dee'
CASES = {
    'before': dict(widths=[4,4], min=5),
    'fixed': dict(widths=[8,8], min=5),
    'relaxed': dict(widths=[4,4], min=3),
    'mixed': dict(widths=[8,4], min=3),
    'unused': dict(widths=[4,4], min=5, unused=True),
    'partial': dict(widths=[8,4], min=5),
}
DEMO_FILES = {
    'Breathe.eprj3': 'f5af0a0d034da78e2e17aad6777b901dd5f90c672a7348822e7205168be00ebb',
    PCB: PINNED,
    'sch/Breathe/Breathe.ecfg': 'fcf7540ef6d5bfc4e06116b72fd023eceb64391153ca3242daaef4664951633f',
    'sch/Breathe/Breathe.esch2': '9340c2e3a2f90f630d769a33d75abb7652c1ce4f320a423bcc14b73fb39f5850',
}


def script(params):
    text = Path(__file__).with_name('m10_tracks.js').read_text('utf8')
    return text.replace('__CLI__.args', json.dumps(params, allow_nan=False).replace('<', r'\u003c'))


def session(root, source, label, params):
    from tools.boardkit import desk_workspace as work
    assert root.resolve() == root and root.parent == ROOT / 'native-replay/m10'
    project = work.project_in_folder(source)
    assert not root.is_relative_to(source)
    assert all(not p.is_symlink() and not p.is_junction() for p in source.rglob('*'))
    initial = snapshot(source)
    out = root / label
    out.mkdir(parents=True)
    folder = out / source.name
    shutil.copytree(source, folder)
    assert snapshot(folder) == initial
    js = out / 'invoke.js'
    js.write_text(script(params), encoding='utf8')
    log = dict(sessions=[], before=initial)
    cli = CLI['cli']
    try:
        with CLI['session'](folder / project.name, log) as sid:
            ready = ('const p=await eda.dmt_Project.getCurrentProjectInfo();'
                     'return !!p && await eda.dmt_Project.waitForReady(p.uuid,2000) && '
                     '(await eda.dmt_Board.getAllBoardsInfo()).length===1')
            deadline = time.monotonic()+30
            while not cli('invoke','--session',sid,'--code',ready):
                if time.monotonic() > deadline:
                    raise RuntimeError('Renderer not ready')
                time.sleep(.3)
            assert snapshot(folder) == initial
            result = cli('invoke','--session',sid,'--code-file',js,'--timeout','110000')
    finally:
        save(out / 'log.json', dict(log, after=snapshot(folder)))
        assert snapshot(source) == initial
    save(out / 'native.json', result)
    print(label, 'closed', flush=True)
    return folder


def make_demo(root):
    initial = snapshot(SOURCE)
    assert {k:v for k,v in initial.items() if k != 'eprj3-intro.md'} == DEMO_FILES
    for label, case in CASES.items():
        source = SOURCE if label == 'before' else root / 'before/Breathe'
        folder = session(root, source, label, dict(pcbId=DEMO_ID, demo=case,
                                                   expected=.27/.0254 if label=='before' else 4))
        data = extract(folder / 'Breathe.eprj3')
        lines = {o['id']:o['width'] for o in data['objects'] if o['kind']=='trace'}
        assert [lines[k] for k in ('ie273','ie286')] == case['widths']
        tracks = [r for r in data['rules'] if r['ruleType']=='TRACK']
        print([(r['ruleName'],r['ruleContext']['track']['content'][0]['stroMin']) for r in tracks],flush=True)
    assert snapshot(SOURCE) == initial


def measured(cell, board, policy):
    """Reconcile live lines, strict DRC error parameters and detailed error IDs."""
    _, traces = describe(board)
    lines = cell['lines']
    assert len(lines) == len(traces) and equivalent({o['id']:o for o in lines}, traces)
    assert sorted(cell['nets']) == sorted([['net',net,'default'] for net in board['nets']])
    name, = [key for key,row in cell['track'].items() if row['isSetDefault']]
    rule = cell['track'][name]
    assert name == policy['name'] and rule['unit']=='mm'
    assert equivalent(rule['form']['data'], {'1':dict(minValue=policy['minMil']*.0254,
                      defaultValue=policy['defaultMil']*.0254,maxValue=policy['maxMil']*.0254)})
    detail = cell['detail']
    assert detail['failedItems']==0 and len(detail['groups'])==len(DRC_GROUPS)
    counts = {g['name']:g['count'] for g in detail['groups']}
    # Physical Error counts categories (one Track node can contain multiple leaves).
    assert counts.keys()==DRC_GROUPS
    assert counts['Physical Error']==sum(len(g['list']) for g in cell['strict'])
    assert detail['state']==('passed' if not detail['totalCount'] else 'failed')
    assert not any(g['count'] for g in detail['groups'] if g['name']!='Physical Error')
    errors = []
    for group in cell['strict']:
        assert group['name']=='Physical Error'
        for kind in group['list']:
            assert kind['name']=='Track'
            for leaf in kind['list']:
                err = leaf['explanation']['errData']
                item = traces[err['obj1']]
                assert err['layerIds']==[item['layer']] and err['name']==name
                for field,w in [('width',item['width']),('minWidth',policy['minMil']),('maxWidth',policy['maxMil'])]:
                    assert abs(err[field]*10-w)<1e-6
                errors.append(dict(id=item['id'],layer=item['layer'],widthMil=item['width']))
    errors.sort(key=lambda row:row['id'])
    assert detail['totalCount']==len(errors)==len(detail['violations'])
    for v,e in zip(sorted(detail['violations'], key=lambda row:row['obj1']),errors,strict=True):
        assert v['errorType']=='Track Error' and v['obj1']==e['id'] and v['layerIds']==[e['layer']]
        assert v['ruleName']==name
    return dict(name=name,minMil=policy['minMil'],groups=8,total=len(errors),failedItems=0,errors=errors)


def native_pair(root, folder, name, item, other_policy, create):
    data,files = item
    policy,lines = describe(data)
    params = dict(pcbId=data['pcbId'],otherMin=other_policy['minMil'])
    label = 'checks/'+name
    if create:
        session(root,folder,label,params)
    out = root / label
    session_id(out)
    assert (out/'invoke.js').read_text('utf8')==script(params)
    log = read(out/'log.json')
    assert snapshot(folder)==log['before'] and all(log['before'][k]==v for k,v in files.items())
    copy = out/folder.name
    assert snapshot(copy)==log['after']
    # CLI can persist temporary configuration on close even without Document.save.
    after,_ = load_project(copy)
    after_policy,after_lines = describe(after)
    assert equivalent(after_lines,lines) and after_policy in (policy,other_policy)
    live = read(out/'native.json')
    assert live['board']==data['pcbId']==after['pcbId']
    return measured(live['own'],data,policy), measured(live['cross'],data,other_policy)


def review(root, old, new, name, create, cache):
    pair = load_project(old),load_project(new)
    result = evaluate(pair)
    key = 'before-'+str(result['candidate']['minMil'])
    if key not in cache:
        cache[key] = native_pair(root,old,key,pair[0],result['candidate'],create)
    oo,on = cache[key]
    nn,no = native_pair(root,new,name+'-'+str(result['reference']['minMil']),pair[1],result['reference'],create)
    record = {k:result[k] for k in ('oldProject','newProject','oldPcb','newPcb')}
    record.update(format='banyu.track/1', cli=VERSION, cells=dict(zip(CELLS,[oo,on,no,nn],strict=True)))
    result = evaluate(pair,record)
    path = root/(name+'.track-cross.json')
    if create:
        save(path,record)
    assert read(path)==record
    print(name,result['result'],result['counts'],flush=True)
    return result


def check_fixture(root):
    base = root/'before/Breathe'
    assert all(snapshot(SOURCE)[k]==v for k,v in DEMO_FILES.items())
    def fixed_objects(data):
        return {(o['kind'],o['id']):o for o in data['objects']
                if o['kind'] not in ('rule','rule_selector','rule_template','trace')}
    original = extract(SOURCE/'Breathe.eprj3')
    reference = fixed_objects(original)
    for name,case in CASES.items():
        folder = root/name/'Breathe'
        parent = folder.parent
        log = read(parent/'log.json')
        assert log['before']==snapshot(SOURCE if name=='before' else base)
        after = snapshot(folder)
        assert log['after']==after and set(after)==set(log['before'])
        assert all(after[k]==h for k,h in log['before'].items() if k not in (PCB,'Breathe.eprj3'))
        assert (parent/'invoke.js').read_text('utf8')==script(dict(pcbId=DEMO_ID,demo=case,
                                                               expected=.27/.0254 if name=='before' else 4))
        board = extract(folder/'Breathe.eprj3')
        assert fixed_objects(board)==reference
        policy, lines = describe(board)
        _, expected = describe(original)
        for key,w in zip(('ie273','ie286'),case['widths'],strict=True):
            expected[key]['width']=w
            # Native save rounds the two injected objects, before freezing the reference.
            for side in ('start','end'):
                expected[key][side] = [round(v,4) for v in expected[key][side]]
        assert equivalent(lines,expected) and policy['minMil']==case['min']
        written = read(parent/'native.json')
        assert written['saved'] and written['board']==DEMO_ID
        live = {o['id']:o for o in written['lines']}
        for key in ('ie273','ie286'):
            for side in ('start','end'):
                live[key][side] = [round(v,4) for v in live[key][side]]
        assert equivalent(live,lines)


def demo_results(root,create,legacy=False):
    check_fixture(root)
    expected = {'fixed':[2,2,0,0], 'relaxed':[2,0,2,0], 'mixed':[2,0,1,0],
                'partial':[2,2,1,1], 'unused':[2,2,2,2]}
    cache, results = {},{}
    for name,counts in expected.items():
        row = review(root,root/'before/Breathe',root/name/'Breathe',name,create,cache)
        assert list(row['counts'].values())==counts and row['unusedTrackChanged']==(name=='unused')
        if legacy:
            row.pop('candidateViolations')
        results[name]=row
    sessions = [session_id(p.parent) for p in root.glob('**/log.json')]
    assert len(sessions)==len(set(sessions))==13
    print('13 sessions closed',digest(results))
    return results


def check_cli():
    exe = shutil.which('lceda-pro')
    if not exe:
        raise RuntimeError('未找到 lceda-pro')
    p = subprocess.run([exe,'--help'],capture_output=True,timeout=15,check=True)
    assert VERSION.encode() in p.stdout, 'Native error units tested only with lceda-pro '+VERSION


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--demo', action='store_true', help='Exercise five variants of public 555 on copies')
    group.add_argument('--audit', type=Path, help='Recompute a trusted demo or comparison without EDA')
    parser.add_argument('--inputs', nargs=2, type=Path, metavar=('BASE','CANDIDATE'),
                        help='Original two folders for offline audit of --compare')
    group.add_argument('--compare', nargs=2, type=Path, metavar=('BASE','CANDIDATE'),
                       help='Run official CLI cross-check on new local copies of two trusted project folders')
    args = parser.parse_args()
    if args.audit:
        root = args.audit.resolve(strict=True)
        assert read(root/'cli.json')==VERSION
        stored = read(root/'summary.json')
        if 'candidate' in stored:
            if not args.inputs:
                parser.error('--audit of a comparison requires --inputs BASE CANDIDATE')
            old,new = [p.resolve(strict=True) for p in args.inputs]
            summary = dict(candidate=review(root,old,new,'candidate',False,{}))
            if 'candidateViolations' not in stored['candidate']:
                summary['candidate'].pop('candidateViolations')
        else:
            if args.inputs:
                parser.error('--inputs only applies to comparison records')
            summary = demo_results(root,False,legacy='candidateViolations' not in stored['fixed'])
        assert stored==summary
        from m10_report import render
        assert (root/'index.html').read_text('utf8')==render(summary), 'HTML differs from local record'
        return
    if args.inputs:
        parser.error('--inputs requires --audit')
    check_cli()
    if args.compare:
        old,new = [p.resolve(strict=True) for p in args.compare]
        for p in (old,new):
            assert not (ROOT/'native-replay/m10').is_relative_to(p)
            assert all(not f.is_symlink() and not f.is_junction() for f in p.rglob('*'))
        expected = evaluate((load_project(old),load_project(new)))
        assert old != new, '请选择两个独立的工程目录'
    root = new_run()
    save(root/'cli.json',VERSION)
    if args.demo:
        make_demo(root)
        results = demo_results(root,True)
    else:
        results = dict(candidate=review(root,old,new,'candidate',True,{}))
        assert expected==evaluate((load_project(old),load_project(new)))
        assert all(expected[k]==results['candidate'][k] for k in ('oldProject','newProject'))
    save(root/'summary.json',results)
    from m10_report import render
    (root/'index.html').write_text(render(results),encoding='utf8')
    print(root/'index.html')


if __name__=='__main__':
    try:
        main()
    except (AssertionError,ValueError,RuntimeError,TypeError,OSError,KeyError,IndexError,subprocess.SubprocessError) as exc:
        raise SystemExit(f'复验结果未知，不能据此验收。{type(exc).__name__} {str(exc)[:200]}') from exc
