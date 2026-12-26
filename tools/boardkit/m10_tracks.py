"""Compare straight traces under two minimum-width policies. No EDA writes or model calls."""
import json
from math import isfinite
from pathlib import Path

from src.banyu.workspace import project as work
from .m8_extract import extract
from .mcp_verification import project_fingerprint

CELLS = ('oldOld', 'oldNew', 'newOld', 'newNew')
SCOPE = 'two_layer_straight_traces_default_track_minimum_mil'


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def number(v):
    return type(v) in (int,float) and isfinite(v)


def describe(data):
    """Conservative subset demonstrated against the native 4.1.128 TRACK checker."""
    check(data['units']=='mil', 'unsupported_units')
    check(data['copperLayers'] == [1,2] and not data['excludedPanelCount'], 'unsupported_stack')
    check(not data['netClasses'], 'net_classes')
    for s in data['ruleSelectors']:
        check(isinstance(s['ruleSelect'],list) and len(s['ruleSelect'])==2
              and s['ruleSelect'][0] == 'NET' and s['ruleSelect'][1] and s['ruleKeyValue'] == {} and not s.get('parent')
              and not s.get('copperValue') and not s.get('innerPlaneValue'), 'selector_override')
    rules = [r for r in data['rules'] if r['ruleType'] == 'TRACK']
    active = [r for r in rules if r.get('ruleState') == 'DEFAULT']
    check(len(active) == 1 and len({r['ruleName'] for r in rules}) == len(rules)
          and all(r['ruleState'] in ('DEFAULT','NORMAL') for r in rules), 'ambiguous_default')
    rule = active[0]
    track = rule['ruleContext']['track']
    check(rule['ruleContext']['unit']=='mm' and track['isOpen'] is True and len(track['content']) == 1,
          'layer_override')
    row = track['content'][0]
    check(type(row['layerId']) is int and row['layerId'] == 1, 'unknown_layer')
    check(set(row)=={'layerId','stroMin','stroDef','stroMax'} and set(track)=={'isOpen','content'}
          and set(rule['ruleContext'])=={'unit','track'}, 'unsupported_rule_fields')
    lo, nominal, hi = (row[key] for key in ('stroMin','stroDef','stroMax'))
    check(all(number(v) for v in (lo,nominal,hi)) and 0 < lo <= nominal <= hi, 'invalid_limits')
    lines = {}
    for o in data['objects']:
        check(o['kind'] != 'constraint', 'region_override')
        check(o['kind'] not in ('arc','bezier','polyline'), 'unsupported_geometry')
        if o['kind'] != 'trace':
            continue
        key = o['id']
        check(isinstance(key,str) and key and key not in lines and o['net'] and type(o['layer']) is int
              and o['layer'] in (1,2)
              and number(o['width']) and 0 < o['width'] <= hi, 'invalid_or_over_maximum')
        check(all(len(o[k]) == 2 and all(number(v) for v in o[k]) for k in ('start','end')), 'invalid_points')
        lines[key] = {k:o[k] for k in ('id','net','layer','start','end','width','locked')}
    check(lines, 'no_traces')
    return dict(name=rule['ruleName'], minMil=lo, defaultMil=nominal, maxMil=hi), lines


def compare(a,b):
    for key in ('boardId','sheetId','schematicId','pcbId'):
        check(a['identity'][key] and a['identity'][key] == b['identity'][key], 'different_board')
    old, left = describe(a)
    new, right = describe(b)
    check(dict(old,minMil=0) == dict(new,minMil=0), 'other_track_limits')
    check(left.keys() == right.keys(), 'trace_set_changed')
    cells = {key:[] for key in CELLS}
    rows = []
    for key in sorted(left):
        first, last = left[key], right[key]
        check(dict(first,width=0) == dict(last,width=0), 'changed_path_net_or_lock')
        w0, w1 = first['width'], last['width']
        flags = [w < t['minMil'] for w in (w0,w1) for t in (old,new)]
        for name, fail in zip(CELLS, flags, strict=True):
            if fail:
                cells[name].append(key)
        was, _, original, current = flags
        if was and current:
            why = 'unresolved'
        elif was and original:
            why = 'depends_on_relaxation'
        elif was:
            why = 'fixed_under_original'
        elif current:
            why = 'new_violation'
        elif original:
            why = 'newly_masked'
        elif w0 != w1:
            why = 'width_changed'
        else:
            continue
        rows.append(dict(id=key,net=first['net'],layer=first['layer'],beforeMil=w0,afterMil=w1,
                         cause=why, fails=[k for k,f in zip(CELLS,flags) if f]))
    reasons = {r['cause'] for r in rows}
    if cells['newNew']:
        result = 'violations_remain'
    elif cells['newOld']:
        result = 'mixed' if 'fixed_under_original' in reasons else 'depends_on_relaxation'
    elif cells['oldOld']:
        result = 'fixed_under_original'
    else:
        result = 'no_initial_violation'
    def unused(d):
        return {r['ruleName']:r for r in d['rules'] if r['ruleType']=='TRACK' and r['ruleState']!='DEFAULT'}
    after = dict(underOriginalLimit=cells['newOld'][:100], underCurrentLimit=cells['newNew'][:100],
                 truncated=max(len(cells['newOld']),len(cells['newNew']))>100)
    return dict(status='available', scope=SCOPE, applied=False, result=result,
                candidateViolations=after,
                reference=old, candidate=new, unusedTrackChanged=unused(a)!=unused(b),
                oldPcb=a['pcbSha256'], newPcb=b['pcbSha256'], traceCount=len(left),
                counts={k:len(v) for k,v in cells.items()}, rows=rows, source='saved_estimate',
                approval='not_inferred', wholeBoardAccepted=False)


def load_project(folder):
    project = work.project_in_folder(folder)
    plan, _ = work.observation_inventory(project)
    data = extract(project)
    check(data['pcbSha256'] == plan['files'][plan['pcb']] and
          work.snapshot(project.parent) == plan['files'], 'stale_project')
    return data, plan['files']


def evaluate(pair, report=None, approved_min_mil=None):
    (a,old_files),(b,new_files) = pair
    result = compare(a,b)
    result.update(oldProject=project_fingerprint(old_files), newProject=project_fingerprint(new_files))
    if report is not None:
        validate_record(report,result)
        result['source'] = 'matched_local_cli_record'
        result['cliCounts'] = {k:report['cells'][k]['total'] for k in CELLS}
    if approved_min_mil is not None:
        check(number(approved_min_mil) and approved_min_mil > 0, 'invalid_approval')
        result['approval'] = ('caller_declared_new_limit' if approved_min_mil == result['candidate']['minMil']
                              else 'different_from_declared_limit')
        result['declaredMinMil'] = approved_min_mil
    return result


def validate_record(report,result):
    """Records are user-supplied evidence, never an authenticated attestation."""
    check(report['format']=='banyu.track/1' and report['cli']=='4.1.128.eafc08c8', 'record_format')
    for k in ('oldProject','newProject','oldPcb','newPcb'):
        check(report[k] == result[k], 'stale_report')
    check(set(report['cells']) == set(CELLS), 'incomplete_matrix')
    for name in CELLS:
        cell = report['cells'][name]
        policy = result['reference' if name.endswith('Old') else 'candidate']
        expected = [dict(id=r['id'],layer=r['layer'],widthMil=r['beforeMil' if name.startswith('old') else 'afterMil'])
                    for r in result['rows'] if name in r['fails']]
        check(type(cell['total']) is int and cell['total']==len(expected)
              and type(cell['failedItems']) is int and cell['failedItems']==0
              and number(cell['minMil']) and isinstance(cell['errors'],list)
              and all(type(e['layer']) is int and number(e['widthMil']) for e in cell['errors'])
              and cell['minMil']==policy['minMil'] and cell['name']==policy['name']
              and cell['errors']==expected and type(cell['groups']) is int and cell['groups']==8, 'record_mismatch')


def local_path(root, rel):
    p = Path(rel)
    check(bool(rel) and not p.anchor and '..' not in p.parts and ':' not in rel, 'workspace_relative_only')
    path = root / p
    check(path.resolve(strict=True)==path and path.is_relative_to(root), 'outside_workspace')
    return path


def inspect(workspace, current, baseline, report_path, approved_min_mil):
    """Read only sibling projects in the explicitly selected workspace. Never rebind."""
    try:
        base = local_path(workspace, baseline)
        pair = load_project(base),load_project(current)
        report = None
        if report_path is not None:
            path = local_path(workspace, report_path)
            check(path.name.endswith('.track-cross.json') and path.is_file()
                  and 0 < path.stat().st_size <= 2_000_000, 'invalid_record')
            with path.open('rb') as stream:
                raw = stream.read(2_000_001)
            check(len(raw)<=2_000_000,'invalid_record')
            def unique(pairs):
                obj = dict(pairs)
                check(len(pairs)==len(obj),'duplicate_fields')
                return obj
            report = json.loads(raw,object_pairs_hook=unique)
            check(isinstance(report,dict), 'invalid_record')
        result = evaluate(pair, report, approved_min_mil)
        check(work.snapshot(base)==pair[0][1] and work.snapshot(current)==pair[1][1], 'stale_project')
        if report_path is not None:
            check(local_path(workspace,report_path).stat().st_size==len(raw) and path.read_bytes()==raw,
                  'stale_report')
        result['rowCount'] = len(result['rows'])
        result['rows'] = result['rows'][:100]
        result['truncated'] = result['rowCount'] > 100
        return result
    except (ValueError, TypeError, IndexError, KeyError, ArithmeticError, OSError, AttributeError, RuntimeError) as err:
        reason = str(err) if type(err) is ValueError and str(err).replace('_','').isalpha() else 'invalid_input'
        return dict(status='unknown',scope=SCOPE,applied=False,reason=reason,wholeBoardAccepted=False)
