"""Compare two evidence presentations. No real designs or identifiers are sent."""
import argparse
import asyncio
from contextlib import nullcontext
from pathlib import Path
from uuid import uuid4

from check_m10_drc import CASES, demo_results
from check_mcp_workspace import session, call
from check_path_ab import SETTINGS, digest, encode, save, parse
from check_path_choice import exchange, online_client
from m10_native import read, new_run, snapshot

PROMPT = """请为合成双层板做改版复核。所有宽度用 mil。全板只有列出的线段可能低于规则下限。普通默认规则全层生效。
分别按改前和改后下限检查改后走线。只输出 JSON，字段 oldFailures 和 newFailures 是相应违规线段代号数组，
repaired 是改前违规而改后符合原标准的代号数组，dependent 是按新标准合格但按原标准仍不合格的代号数组。
decision 取 pending（新标准仍有违规）、confirm（新标准合格但依赖未经批准的放宽）、
approved_change（新标准合格且依赖已获批准的放宽）、meets_original（两个标准均满足）。"""
ORDER = ['mixed','fixed','relaxed','unused','partial','authorized']
# Independent expected decisions for the two injected segments.
GOLD = {
    'mixed': ('B','','A','B','confirm'),
    'fixed': ('','','AB','','meets_original'),
    'relaxed': ('AB','','','AB','confirm'),
    'unused': ('AB','AB','','','pending'),
    'partial': ('B','B','A','','pending'),
    'authorized': ('AB','','','AB','approved_change'),
}
KEYS = ['oldFailures','newFailures','repaired','dependent']


def score(text,case):
    obj = parse(text)
    if not isinstance(obj,dict) or set(obj)!=set(KEYS+['decision']):
        return dict(exact=False,missing=None,extra=None)
    misses = extras = 0
    for key,expected in zip(KEYS,GOLD[case][:4],strict=True):
        v = obj[key]
        if not isinstance(v,list) or not all(x in ['A','B'] for x in v) or len(set(v))!=len(v):
            return dict(exact=False,missing=None,extra=None)
        misses += len(set(expected)-set(v))
        extras += len(set(v)-set(expected))
    return dict(exact=not (misses or extras) and obj['decision']==GOLD[case][-1], missing=misses, extra=extras)


async def evidence(client,case,result,focused):
    name = 'relaxed' if case=='authorized' else case
    approved = case=='authorized'
    params = dict(track_baseline='before/Breathe',track_report=name+'.track-cross.json')
    if approved:
        params['approved_min_mil']=3
    assert (await call(client,'open_project',project=name+'/Breathe'))['status']=='bound'
    row = await call(client,'inspect_verification',**params)
    assert row['source']=='matched_local_cli_record' and not row['truncated']
    assert all(row[k]==v for k,v in result.items() if k!='approval')
    assert row['approval']==('caller_declared_new_limit' if approved else 'not_inferred')
    aliases = {'ie273':'A','ie286':'B'}
    # Only canned numerical inputs, role-based aliases and cross-check bits.
    change = CASES[name]
    raw = dict(originalMin=5,currentMin=change['min'],approved=approved,
               inactiveMin=3 if change.get('unused') else None,
               segments=[dict(id=k,layer=i+1,originalWidth=4,currentWidth=change['widths'][i])
                         for i,k in enumerate('AB')],finalDRC=row['cliCounts']['newNew'])
    extra = dict(oldOld=[],oldNew=[],newOld=[],newNew=[])
    for line in row['rows']:
        for cell in line['fails']:
            extra[cell].append(aliases[line['id']])
    assert {k:len(v) for k,v in extra.items()}==row['cliCounts']
    if focused:
        flags = row['candidateViolations']
        assert not flags['truncated']
        return raw,dict(raw, 改后走线按原下限仍违规=[aliases[x] for x in flags['underOriginalLimit']],
                       改后走线按当前下限仍违规=[aliases[x] for x in flags['underCurrentLimit']])
    return raw,dict(raw, crossCheck=extra,
                    reading='交叉复验数组列违规段，键的前半是走线版本，后半是下限版本。')


async def run(demo,folder,online,focused):
    before = snapshot(demo)
    if not online:
        focused = read(folder/'plan.json').get('focused',False)
    results = demo_results(demo,False,legacy=not focused)
    plan = dict(prompt=PROMPT,order=ORDER,settings=SETTINGS,labels=digest(GOLD),demo=digest(results))
    if focused:
        plan['focused'] = True
    if online:
        save(folder/'plan.json',plan)
    assert read(folder/'plan.json')==plan
    report = {}
    async with session(demo) as client:
        with online_client() if online else nullcontext() as http:
            for i,case in enumerate(ORDER):
                values = await evidence(client,case,results['relaxed' if case=='authorized' else case],focused)
                for j in (i%2,1-i%2):
                    key = case+('-mcp' if j else '-raw')
                    msgs = [dict(role='system',content=PROMPT),dict(role='user',content=encode(values[j]))]
                    text,calls,stats = await exchange(folder,key,msgs,None,None,http,str(uuid4()))
                    assert not calls and stats['requests']==1
                    report[key] = dict(score(text,case),tokens=stats['tokens']['total_tokens'],seconds=stats['elapsed'])
                    print(key,report[key],flush=True)
    assert snapshot(demo)==before
    if online:
        save(folder/'report.json',report)
    assert read(folder/'report.json')==report
    print('Paired report',digest(report))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('demo',type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--online',action='store_true')
    mode.add_argument('--audit',type=Path)
    parser.add_argument('--focused',action='store_true',help='Show the two candidate-only failure lists')
    options = parser.parse_args()
    asyncio.run(run(options.demo.resolve(),new_run() if options.online else options.audit,options.online,options.focused))
