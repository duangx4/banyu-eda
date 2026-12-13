"""Review or approve one fixed X1 PCB change locally, outside the model session."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import mkdtemp
from uuid import uuid4
from zipfile import ZipFile, BadZipFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from review import ERRORS, ROOT, RUNS, digest, read_json, run_path, save, timing
from x1_review import ARCHIVES, EXPORTS, fingerprint, measure_run, snapshot, summarize

B05 = ROOT / 'practice/B05'
EDITOR = '4.1.128.eafc08c8'
ARCHIVE_REV = {'c22': 'C.1', 'bypass': 'C.2', 'sdio': 'C.3'}
CASES = read_json(HERE / 'pcb_cases.json')
# Without --from-task each operation starts from a pinned archive.
SPECS = {
    'c22': ('C', 'X1-C', '8ba2d158119c554f258ff9bde860dbad13ddb2af31ea17e959abdf5c4604d542',
            'X1-C-c22-', 'moveC22Via', '移动 C22 旁的 3.3 V 过孔，延长一段顶层线'),
    'bypass': ('C.1', 'X1-C-c22-20261212-234813', '0ba8eb653e6a511f5cdd0a37d6c3c89d6500bf2d01ea626d8ca2a5bfef647868',
               'X1-C-2-power-', 'movePowerBypass', '移动 C1、C2，重接输入旁路支线并增加两颗地孔'),
    'sdio': ('C.2', 'X1-C-2-power-20261213-095239-924276', '99578fa0f4e10bc3ff2e6df8ec1d090e4ceeec401e0c2c7db8935105956f49f3',
             'X1-C-3-sdio-', 'routeSDIO', '调整 CK 换层点、D0 扇出和 D2 线长，消除 D3 小环'),
}
FILES = (*EXPORTS, 'board.json')
REFINEMENTS = {'can': '调整 CAN 总线配对与可切换终端支路',
               'buck': '加宽降压输入主干，调整输出电容与回流',
               'crystal': '缩短晶振负载支线并调整回地孔'}
OPERATIONS = {**SPECS, **{op: ('C.3', ARCHIVES['C.3'][0],
              'abcbd1484a52e8148fa2bf002380e548fbe86c1a17d99690e7ac864c90df92eb',
              'X1-C-4-' + op + '-', 'routeCritical', title) for op, title in REFINEMENTS.items()}}


def frozen(operation):
    _, base, expected, *_ = OPERATIONS[operation]
    return snapshot(RUNS / base, expected, FILES)


def implementation():
    paths = [HERE / name for name in ('pcb_review.py', 'review.py', 'x1_review.py')]
    paths.extend([ROOT / 'tools/verify-cli.py', B05 / 'x1.js', ROOT / 'practice/555-native/editor.js'])
    paths.extend(B05 / name for name in ('C22.md', 'PowerBypass.md', 'SDIO.md', 'CriticalECO.md'))
    for folder in (B05, ROOT / 'practice/555-native', ROOT / 'practice/555-breathing/tools'):
        paths.extend(p for p in folder.glob('*.py') if not p.name.startswith('test_'))
    return digest({p.relative_to(ROOT).as_posix(): sha256(p.read_bytes()).hexdigest() for p in paths})


def worker(stage, operation, run, plan=None):
    env = dict(os.environ, BANYU_X1_REV='C', BANYU_X1_RUN=run)
    env.pop('BANYU_MODEL_API_KEY', None)
    return subprocess.run([sys.executable, '-E', '-s', '-B', '-X', 'utf8', str(B05 / 'pcb_eco.py'), stage, operation],
                          cwd=ROOT, env=env, input=json.dumps(plan).encode('ascii'), capture_output=True,
                          timeout=900 if stage == 'apply' else 35)


def resolve_source(operation, parent):
    revision, base, expected, *_ = OPERATIONS[operation]
    if parent is None:
        return revision, base, expected, [], None, frozen(operation)
    folder = run_path(parent)
    _, previous, result = verified_history(folder)[0]
    rev = previous['outputRevision']
    history = previous['history'] + [previous['operation']]
    if operation in history or (operation in REFINEMENTS and rev not in ('C.3', 'C.4', 'C.5')) or (
            operation not in REFINEMENTS and rev != revision):
        raise ValueError('前序版本不适用或该项已经执行')
    link = dict(directory=folder.relative_to(RUNS.resolve()).as_posix(), resultSha256=digest(result))
    return rev, previous['candidate'], result['candidateSha256'], history, link, (
        result['comparison']['pcbSha256'], result['comparison']['gerberSha256'])


def build_plan(operation, run_id, parent=None):
    if operation not in OPERATIONS or not re.fullmatch('[a-f0-9]{32}', run_id):
        raise ValueError('无效的 PCB 任务')
    *_, prefix, _, title = OPERATIONS[operation]
    revision, base, expected, history, link, (pcb, gerber) = resolve_source(operation, parent)
    output_revision = ARCHIVE_REV.get(operation)
    if operation in REFINEMENTS:
        number = int(revision.split('.')[1]) + 1
        output_revision = f'C.{number}'
        prefix = f'X1-C-{number}-{operation}-'
    proc = worker('preview', operation, base)
    proc.check_returncode()
    audit = measure_run(base, expected, FILES)
    if (snapshot(RUNS / base, expected, FILES) if link else frozen(operation)) != (pcb, gerber):
        raise ValueError('预览期间基线变化')
    return dict(operation=operation, title=title, revision=revision, baseline=base, baselineSha256=expected,
                pcbSha256=pcb, gerberSha256=gerber, candidate=prefix + 'omp-' + run_id,
                changes=json.loads(proc.stdout), beforeAudit=audit, outputRevision=output_revision,
                history=history, parentTask=link)


def binding(output, run_id, request, plan):
    return dict(task='pcb', runId=run_id, directory=output.relative_to(RUNS.resolve()).as_posix(),
                editorVersion=EDITOR, implementationSha256=implementation(), request=request, plan=plan)


def prepare(operation, request, directory=None, parent=None):
    if not isinstance(request, str) or not request.strip():
        raise ValueError('缺少 PCB 需求')
    run_id = uuid4().hex
    plan = build_plan(operation, run_id, parent)
    output = run_path(directory if directory else Path(mkdtemp(dir=RUNS, prefix='omp-preview-')) / operation)
    output.mkdir(exist_ok=False)
    review = binding(output, run_id, request, plan)
    token = digest(review)
    save(output / 'review.json', dict(review, sha256=token))
    save(output / 'plan.json', plan)
    save(output / 'request.json', request)
    return dict(status='awaiting_confirmation', directory=str(output), reviewSha256=token, preview=plan,
                answer=f"基线 {plan['revision']}。拟{plan['title']}。请核对本机方案，确认后仅写入新副本。")


def verify_candidate(plan):
    operation = plan['operation']
    folder = RUNS / plan['candidate']
    sessions = []
    for stage in (OPERATIONS[operation][4], 'check', 'final', 'board', 'model'):
        entries = read_json(folder / f'{stage}-session.json')['sessions']
        if len(entries) != 1 or entries[0]['closed'] is not True or not entries[0]['sessionId']:
            raise ValueError('会话未关闭或记录缺失')
        sessions.append(entries[0]['sessionId'])
    if len(set(sessions)) != 5:
        raise ValueError('未在独立会话中重开')
    v = read_json(folder / 'verification.json')
    eco = read_json(folder / 'eco.json')
    if (eco['operation'] != operation or eco['before'] != plan['changes']['before']
            or v['components'] != 99 or v['models'] != 99 or v['pins'] != 356 or v['nets'] != 73
            or v['erc'] != 0 or v['strictDrc'] != 0 or len(v['groups']) != 8 or any(g['count'] for g in v['groups'])
            or eco['pcbSha256'] != v['files']['PCB1.epcb2'] or eco['pcbSha256'] == plan['pcbSha256']
            or eco['pcbSha256'] != sha256((folder / 'BanyuX1-C/pcb/PCB1.epcb2').read_bytes()).hexdigest()
            or eco['gerberSha256'] != sha256((folder / 'Gerber.zip').read_bytes()).hexdigest()):
        raise ValueError('保存重开证据不一致')
    archive = folder / f"BanyuX1-Rev{plan['outputRevision']}.zip"
    with ZipFile(archive) as z:
        if z.testzip() or any(z.read('review/' + name) != (folder / name).read_bytes()
                              for name in ('Gerber.zip', 'verification.json', 'electrical.json', 'BOM.csv')):
            raise ValueError('评审包 CRC 或导出物不符')
        for name, expected in v['files'].items():
            paths = list((folder / 'BanyuX1-C').rglob(name))
            if len(paths) != 1 or sha256(paths[0].read_bytes()).hexdigest() != expected or (
                    sha256(z.read(paths[0].relative_to(folder).as_posix())).hexdigest() != expected):
                raise ValueError('评审包与工程文件不符')
    return dict(sessionsClosed=len(sessions), verification=v, comparison=eco, archive=archive.name,
                candidateSha256=fingerprint(folder, FILES),
                archiveSha256=sha256(archive.read_bytes()).hexdigest())


def verified_task(directory):
    folder = run_path(directory)
    review = read_json(folder / 'review.json')
    token = review.pop('sha256')
    plan = read_json(folder / 'plan.json')
    decision = read_json(folder / 'decision.json')
    result = read_json(folder / 'result.json')
    op = plan['operation']
    if 'outputRevision' not in plan:
        raise ValueError('旧任务没有连续改版记录，请选择冻结归档重新预览')
    if (review['task'] != 'pcb' or review['directory'] != folder.relative_to(RUNS.resolve()).as_posix()
            or review['editorVersion'] != EDITOR or op not in OPERATIONS or token != digest(review)
            or token != decision['reviewSha256'] or decision['approved'] is not True
            or review['request'] != read_json(folder / 'request.json') or review['plan'] != plan
            or decision['runId'] != review['runId'] or not re.fullmatch('[a-f0-9]{32}', review['runId'])
            or result['operation'] != op or result['candidate'] != plan['candidate']
            or not re.fullmatch(r'X1-C-(?:c22|2-power|3-sdio|[456]-(?:can|buck|crystal))-omp-' + review['runId'], plan['candidate'])
            or result['passed'] is not True or result['stage'] != 'verified' or result['baselineUnchanged'] is not True
            or any(result[k] != v for k, v in decision.items())):
        raise ValueError('前序任务未通过验收或确认记录不符')
    if any(result[k] != v for k, v in verify_candidate(plan).items()):
        raise ValueError('前序工程或验收记录变化')
    snapshot(RUNS / plan['candidate'], result['candidateSha256'], FILES)
    if plan['beforeAudit'] is not None:
        audit = read_json(folder / 'audit.json')['local']
        if (result.get('auditSha256') != digest(audit) or audit[plan['revision']] != plan['beforeAudit']
                or audit[plan['outputRevision']]['pcb'] != result['comparison']['pcbSha256']
                or audit[plan['outputRevision']]['gerber'] != result['comparison']['gerberSha256']):
            raise ValueError('独立复审记录缺失或与副本不符')
    return plan, result


def verified_history(directory):
    records, visited = [], set()
    while True:
        folder = run_path(directory)
        if folder in visited or len(visited) >= len(OPERATIONS):
            raise ValueError('循环引用或过长的改版历史')
        visited.add(folder)
        plan, result = verified_task(folder)
        op = plan['operation']
        if op in plan['history']:
            raise ValueError('重复执行同一项改版')
        if records:
            child = records[-1][1]
            if (child['parentTask']['resultSha256'] != digest(result) or child['baseline'] != plan['candidate']
                    or child['baselineSha256'] != result['candidateSha256'] or child['revision'] != plan['outputRevision']
                    or child['pcbSha256'] != result['comparison']['pcbSha256']
                    or child['gerberSha256'] != result['comparison']['gerberSha256']
                    or child['history'] != [*plan['history'], op]):
                raise ValueError('改版历史断开')
        records.append((folder, plan, result))
        if not plan['parentTask']:
            rev, base, expected, *_ = OPERATIONS[op]
            if (plan['history'] or (plan['revision'], plan['baseline'], plan['baselineSha256']) != (rev, base, expected)
                    or frozen(op) != (plan['pcbSha256'], plan['gerberSha256'])):
                raise ValueError('起点并非冻结基线')
            return records
        directory = RUNS / plan['parentTask']['directory']


def rereview(plan, result):
    before = measure_run(plan['baseline'], plan['baselineSha256'], FILES)
    after = measure_run(plan['candidate'], result['candidateSha256'], FILES)
    if plan['beforeAudit'] is not None and before != plan['beforeAudit']:
        raise ValueError('前测与独立复算结果不一致')
    audit = summarize('candidate', {plan['revision']: before, plan['outputRevision']: after},
                      [*plan['history'], plan['operation']])
    if result.get('auditSha256') and result['auditSha256'] != digest(audit['local']):
        raise ValueError('前后对照无法复现')
    return audit


def audit_task(directory):
    _, plan, result = verified_history(directory)[0]
    return rereview(plan, result)


def decide(directory, token, *, approve, source='local-cli'):
    output = run_path(directory)
    review = read_json(output / 'review.json')
    if (review.get('task') != 'pcb' or review.pop('sha256') != token or digest(review) != token or
            review['directory'] != output.relative_to(RUNS.resolve()).as_posix()):
        raise ValueError('PCB 任务、目录或方案摘要不匹配')
    operation = review['plan']['operation']
    if operation not in OPERATIONS:
        raise ValueError('不支持的改版')
    decision = dict(runId=review['runId'], reviewSha256=token, approved=approve, source=source,
                    utc=datetime.now(timezone.utc).isoformat())
    with (output / 'decision.json').open('x', encoding='utf-8') as stream:
        json.dump(decision, stream, indent=2)
    report = dict(decision, operation=operation, passed=False, stage='revalidate' if approve else 'rejected')
    parent = None
    try:
        link = review['plan']['parentTask']
        parent = RUNS / link['directory'] if link else None
        if approve:
            plan = read_json(output / 'plan.json')
            request = read_json(output / 'request.json')
            if (digest(binding(output, review['runId'], request, plan)) != token or
                    plan != build_plan(operation, review['runId'], parent) or (RUNS / plan['candidate']).exists()):
                raise ValueError('需求、方案、实现或输出目录变化，请重新预览')
            doctor = timing.cli('doctor')
            if not (doctor['connected'] and doctor['versionMatch'] and doctor['bridgeVersion'] == EDITOR):
                raise RuntimeError('编辑器未连接或版本不匹配')
            report.update(stage='editing', candidate=plan['candidate'])
            proc = worker('apply', operation, plan['candidate'], plan)
            (output / 'worker.log').write_bytes(proc.stdout + proc.stderr)
            proc.check_returncode()
            report.update(stage='verify')
            report.update(verify_candidate(plan))
            report.update(stage='rereview')
            audit = rereview(plan, report)
            save(output / 'audit.json', audit)
            report.update(auditSha256=digest(audit['local']))
            report.update(stage='verified', passed=True)
    except (*ERRORS, BadZipFile) as error:
        report['error'] = str(error)
    finally:
        try:
            *_, parent_record, hashes = resolve_source(operation, parent)
            original = review['plan']
            if parent_record != original['parentTask'] or hashes != (original['pcbSha256'], original['gerberSha256']):
                raise ValueError('前序任务发生变化')
            report['baselineUnchanged'] = True
        except (*ERRORS, BadZipFile) as error:
            report.update(baselineUnchanged=False, stage='baseline_integrity', passed=False, error=str(error))
        save(output / 'result.json', report)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', nargs='?', type=Path)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--preview', choices=OPERATIONS)
    parser.add_argument('--from-task', type=Path, help='在明确指定的已验收副本上继续改版')
    action.add_argument('--confirm', metavar='SHA256')
    action.add_argument('--confirm-test', metavar='SHA256', help='单次本机联调确认，单独标明测试来源')
    action.add_argument('--reject', metavar='SHA256')
    args = parser.parse_args()
    try:
        if args.preview:
            request = json.load(sys.stdin) if args.directory else (REFINEMENTS.get(args.preview) or CASES[args.preview][0])
            print(json.dumps(prepare(args.preview, request, args.directory, args.from_task), ensure_ascii=False))
        elif args.from_task:
            parser.error('--from-task 只用于预览')
        elif args.directory:
            result = decide(args.directory, args.confirm or args.confirm_test or args.reject, approve=args.reject is None,
                            source='agent-test' if args.confirm_test else 'local-cli')
            print(result['stage'], result.get('error', ''), args.directory / 'result.json')
            raise SystemExit(0 if result['passed'] or result['stage'] == 'rejected' else 1)
        else:
            parser.error('请选择本机 PCB 预览目录')
    except (*ERRORS, BadZipFile) as error:
        parser.exit(1, f'{error}\n')
