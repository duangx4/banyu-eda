"""Cross-check two saved projects. Unsupported rule cases stay unknown."""
import json
from pathlib import Path

from ..core.values import project_fingerprint
from ..pcb.extract import extract
from ..workspace import project as work
from .track_rules import CELLS, SCOPE, check, describe, number
from .track_record import validate_record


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
