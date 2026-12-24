"""Read archived BoardKit diagnostics without running the editor."""
import json
import math
import re
from hashlib import sha256
from tempfile import NamedTemporaryFile
from pathlib import Path


DRC_GROUPS = frozenset({
    'Clearance Error', 'Clearance Error in the same footprint', 'Physical Error',
    'Differential Pair Error', 'Connection Error', 'Netlist Error',
    'Panel Interference', 'Creepage Error',
})
EVIDENCE = frozenset({'verify.json', 'verify-session.json', 'BOM.csv', 'sch.json', 'pcb.json',
                      'reopened/reopen.json', 'reopened/reopen-session.json',
                      'reopened/BOM.csv', 'reopened/sch.json', 'reopened/pcb.json'})
REPAIR_EVIDENCE = frozenset({'repair.json', 'resume-session.json', 'resume.json'})


def required_evidence(run):
    """Return the complete expected evidence set for native repair operations."""
    is_repair = ('resumedFrom' in run or run.get('changeType') == 'localized_project_revision')
    return EVIDENCE | REPAIR_EVIDENCE if is_repair else EVIDENCE


def _load(path):
    if path.resolve() != path:
        raise ValueError
    with path.open('rb') as stream:
        data = stream.read(32 * 1024**2 + 1)
    if len(data) > 32 * 1024**2:
        raise ValueError
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError
    return value


def project_fingerprint(files):
    """Fingerprint the complete, ordered project file inventory."""
    if not isinstance(files, dict) or not files:
        raise ValueError('工程文件清单无效')
    if any(not isinstance(path, str) or not isinstance(digest, str)
           or not re.fullmatch('[0-9a-f]{64}', digest)
           for path, digest in files.items()):
        raise ValueError('工程文件指纹格式无效')
    payload = json.dumps(files, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return sha256(payload).hexdigest()


def stamp_report_fingerprints(path, current):
    """Bind a just-produced native report to the exact saved project snapshot."""
    if path.resolve() != path or not path.is_file():
        raise ValueError('当前副本缺少原生验证报告')
    report = _load(path)
    files = current.get('files')
    pcb = current.get('pcb')
    if not isinstance(pcb, str) or not isinstance(files, dict) or pcb not in files:
        raise ValueError('当前工程清单缺少 PCB 指纹')
    if 'projectSha256' in report or 'pcbSha256' in report:
        raise ValueError('不能覆盖已绑定工程的验证报告')
    report['projectSha256'] = project_fingerprint(files)
    report['pcbSha256'] = files[pcb]
    with NamedTemporaryFile('w', dir=path.parent, delete=False, encoding='utf-8') as stream:
        temporary = Path(stream.name)
        json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')
    temporary.replace(path)
    return report


def _text(value):
    return value[:128] if isinstance(value, str) else None


def _labels(rows):
    for row in rows:
        if 'list' in row:
            yield from _labels(row['list'])
        elif row.get('objs'):
            yield row


def _sample(item, labels):
    pos = item.get('position', {})
    layers = item.get('layerIds', [])
    if not isinstance(layers, list) or not all(type(x) is int for x in layers):
        raise ValueError
    xy = [pos.get(k) for k in ('x','y')]
    if any(n is not None and (type(n) not in (int,float) or not math.isfinite(n)) for n in xy):
        raise ValueError
    ids = tuple(item[k] for k in ('obj1','obj2') if isinstance(item.get(k), str))
    row = labels.get(ids, {})
    return dict(type=_text(row.get('errorType')) or _text(item.get('errorType')),
                detail=_text(item.get('errorType')), net=_text(row.get('net') or item.get('net')),
                objects=[dict(id=_text(obj), type=_text(item.get(f'obj{i}Type')),
                              label=_text((row.get(f'obj{i}') or {}).get('suffix')))
                         for i,obj in enumerate(ids,1)],
                layerIds=layers[:16], xMil=xy[0], yMil=xy[1],
                x=(xy[0]/39.37007874015748 if xy[0] is not None else None),
                y=(-xy[1]/39.37007874015748 if xy[1] is not None else None))


def _summary(report, current):
    d = report['detailed']
    erc, errors, violations, groups = report['erc'], report['errors'], d['violations'], d['groups']
    if (not all(isinstance(x,list) for x in (erc,errors,violations,groups))
            or not 1 <= len(groups) <= 64 or d['state'] not in ('passed','failed')
            or type(d['totalCount']) is not int or d['totalCount'] < len(violations)
            or type(d['checkedAt']) is not int or d['checkedAt'] <= 0):
        raise ValueError
    counts = []
    for g in groups:
        if not _text(g['name']) or type(g['count']) is not int or g['count'] < 0:
            raise ValueError
        counts.append(dict(name=_text(g['name']), count=g['count']))
    labels = {tuple(row['objs']):row for row in _labels(errors)}
    samples = [_sample(item,labels) for item in violations[:12]]
    pcb = current['files'][current['pcb']]
    project_hash = project_fingerprint(current['files'])
    hashes = [v for v in (report.get('pcbSha256'),d.get('pcbSha256')) if v is not None]
    source = report.get('projectSha256')
    if any(not isinstance(h,str) or not re.fullmatch('[0-9a-f]{64}',h)
           for h in hashes + ([source] if source is not None else [])):
        raise ValueError
    failed_items = d['failedItems']
    if (type(failed_items) is int and failed_items >= 0):
        has_failed_items = failed_items > 0
    elif isinstance(failed_items, list):
        has_failed_items = bool(failed_items)
    else:
        raise ValueError
    failed = bool(erc or errors or d['state']=='failed' or d['totalCount'] or
                  has_failed_items or any(g['count'] for g in counts))
    status = 'unverified'
    if any(h != pcb for h in hashes) or source is not None and source != project_hash:
        status = 'stale'
    elif source == project_hash and hashes:
        if failed:
            status = 'failed'
        elif len(counts) == len(DRC_GROUPS) and {g['name'] for g in counts} == DRC_GROUPS:
            status = 'passed'
    return dict(status=status, projectSha256=project_hash, reportProjectSha256=source,
                reportPcbSha256=hashes[0] if hashes else None, currentPcbSha256=pcb,
                checkedAt=d['checkedAt'], detailedState=d['state'], ercCount=len(erc),
                ercSamples=[{k:_text(e.get(k)) for k in ('name','errorType','net','ref','pin')}
                            for e in erc[:12] if isinstance(e,dict)],
                drcGroups=counts, drcTotal=d['totalCount'], coordinateSource='detailed.violations.position converted from mil to mm with Y-axis inversion',
                samples=samples, sampleCount=len(samples), samplesTruncated=d['totalCount']>len(samples))


def _check_evidence(folder, run, current, result):
    """Only use the named exports of this run, never a path supplied by the log."""
    evidence = run.get('evidence', {})
    required = required_evidence(run)
    if not isinstance(evidence, dict) or set(evidence) != required:
        if result['status'] == 'passed':
            result.update(status='unverified', message='缺少完整的复验证据清单。')
        return
    for name in required:
        path = folder / name
        if not path.is_file() or path.resolve() != path or path.stat().st_size > 32 * 1024**2:
            result.update(status='unavailable', message='复验证据缺失、过大或指向链接。')
            return
        if sha256(path.read_bytes()).hexdigest() != evidence[name]:
            result.update(status='stale', message='保存后复验证据已改变。')
            return
    reopened = _summary(_load(folder/'reopened'/'reopen.json'), current)
    rounds = run['rounds']
    if (run['projectSha256'] != result['projectSha256'] or run['pcbSha256'] != result['currentPcbSha256']
            or 'stale' in (result['status'], reopened['status'])):
        result.update(status='stale')
        return
    is_build = run.get('operation') == 'create'
    if is_build:
        path = folder / 'design.json'
        if path.resolve() != path or sha256(path.read_bytes()).hexdigest() != run['designSha256']:
            result.update(status='stale', message='建板规格与复验时不同。')
            return
    if (run.get('reopened') is not True
            or (run.get('designMatched') if is_build else run.get('sourceUnchanged')) is not True
            or len(rounds) != 2
            or [r['phase'] for r in rounds] != ['verify', 'reopen']
            or not all(r['bomMatch'] is True and r['netlistMatch'] is True for r in rounds)):
        result.update(status='unverified', message='缺少独立重开、BOM 或网表核对证据。')
        return
    result.update(reopened=True, reopenStatus=reopened['status'], reopenCheckedAt=reopened['checkedAt'],
                  reopenReportPath=str(folder/'reopened'/'reopen.json'),
                  exports={key: rounds[-1][key] for key in ('components', 'pads', 'logicalPins',
                                                           'bom', 'netlistMatch', 'bomMatch')})
    if 'failed' in (reopened['status'], result['status']) or run.get('passed') is False:
        result['status'] = 'failed'
        if reopened['status'] == 'failed':
            result['reopenSamples'] = reopened['samples']
    elif (reopened['status'] != 'passed' or run.get('passed') is not True
          or not all(row['passed'] is True and row['erc'] == row['strictDrc'] == 0
                     and set(row['groups']) == DRC_GROUPS and not any(row['groups'].values())
                     for row in rounds)):
        result['status'] = 'unverified'


def inspect_report(project, workspace, current):
    folder = project.parent
    task = folder.parent
    result = dict(project=str(project), status='unavailable', fabricationApproved=False)
    try:
        if not project.is_relative_to(workspace) or project.resolve() != project:
            raise ValueError
        if (task.is_relative_to(workspace) and task.name.startswith('boardkit-')
                and not (folder/'verify.json').exists()):
            folder = task
        path = folder/'verify.json'
        if path.is_file():
            result.update(reportPath=str(path))
            result.update(_summary(_load(path),current))
        else:
            result.update(message='工作范围内没有验证报告。')
        log = folder/'run.json'
        if log.is_file():
            run = _load(log)
            result['runPath'] = str(log)
            category = _text(run.get('errorType'))
            error = str(run.get('error', ''))
            if not category:
                category = next((name for name in ('TimeoutExpired', 'TimeoutError', 'RuntimeError')
                                 if name in error), None)
            if category:
                result.update(cliError=dict(type=category, stage=_text(run.get('current')), path=str(log)))
            if run.get('schema') == 'banyu.verify.v1' and 'detailedState' in result:
                _check_evidence(folder, run, current, result)
            if (error or category or run.get('passed') is False) and result['status'] == 'passed':
                result['status'] = 'unverified'
        if result['status'] == 'passed' and result.get('reopened') is not True:
            result.update(status='unverified', message='只有单轮报告，缺少独立重开、BOM 与逐脚网表证据。')
        return result
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError,RuntimeError):
        return dict(project=str(project), status='unavailable', fabricationApproved=False,
                    message='报告或运行记录格式异常、过大或无法安全读取。')
