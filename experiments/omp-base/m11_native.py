"""Local lab only. The pinned RailCheck input is never distributed with the service."""
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sys
import time

from m10_native import CLI, PINNED, PROJECT, ROOT, snapshot, read, equivalent
from src.banyu.workspace.project import observation_snapshot
from src.banyu.schematic.exports import compare_exports
from src.banyu.verification.manifest import build_manifest, _check_design
from src.banyu.reader import Reader

cli = CLI['cli']
TARGET = 'ab0d2e33aa677649'
LAB = ROOT / 'native-replay/m11'


def write(path, obj):
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open('x', encoding='utf8') as stream:
        stream.write(json.dumps(obj, ensure_ascii=False, indent=2))


def now():
    return time.time_ns() // 1000000


def observe(folder):
    return observation_snapshot(folder / PROJECT)


def session(folder, output, change=None):
    if change:
        assert folder.resolve() == folder and folder.is_relative_to(LAB)
        assert folder == output.parent / 'delivery/project' and snapshot(folder) == PINNED
    output.mkdir(parents=True)
    before = snapshot(folder)
    script = Path(__file__).with_name('m11_rail.js').read_text('utf8')
    js = output / 'invoke.js'
    js.write_text(script.replace('__CLI__.args', json.dumps(dict(change=change))), encoding='utf8')
    log = dict(sessions=[], startedAt=now(), before=before)
    try:
        with CLI['session'](folder / PROJECT, log) as sid:
            def invoke(*args):
                return cli('invoke', '--session', sid, *args)
            ready = ('const p=await eda.dmt_Project.getCurrentProjectInfo();'
                     'return !!p && await eda.dmt_Project.waitForReady(p.uuid,2000) && '
                     '(await eda.dmt_Board.getAllBoardsInfo()).length===1')
            deadline = time.monotonic() + 30
            while not invoke('--code', ready):
                if time.monotonic() > deadline:
                    raise RuntimeError('Project not ready')
                time.sleep(.3)
            assert snapshot(folder) == before
            result = invoke('--code-file', js, '--timeout', '110000')
    finally:
        log.update(closedAt=now(), after=snapshot(folder))
        write(output / 'log.json', log)
    for key, name in [('bom','BOM.csv'), ('sch','sch.json'), ('pcb','pcb.json')]:
        (output / name).write_bytes(base64.b64decode(result.pop(key), validate=True))
    write(output / 'native.json', result)
    if not change:
        assert log['after'] == before
    return result, log


# Reviewed rehearsal contours. Ignore per-save random fill IDs only.
CONTOURS = (
    ('b29cd7c12c490125', 'f88f34d0ac8e4f0d2ab481c969c507267d2bab30b86307f5bdcf5515d9368525',
     'dfaece2889a9ef042c1c5eaefd8379114e222d34f6e64d9d2c32e2a18094ac37'),
    ('bc27d077223111d6', 'ced3579e7aae3b9a079abbf1b4bbc0abd2ba79fea30748192adb58d0c6b0c05a',
     '1dd6623872a00c3b89899676199545f3c8ff5b4eb978e92a765daae7e7071dd1'),
)


def contours():
    return [dict(group='copper', document='pcb', kind='POURED', id='["POURED","' + source + '"]',
                 fields=['pourFill'], sourceId=source, layer=i, geometryChanged=True,
                 before=dict(sha256=before, summarized=True), after=dict(sha256=after, summarized=True))
            for i, (source, before, after) in enumerate(CONTOURS, 1)]


def start(src):
    assert src.absolute() == src.resolve()
    assert not any(p.is_symlink() or p.is_junction() for p in src.rglob('*'))
    assert snapshot(src) == PINNED
    root = LAB / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-rail')
    print(root, flush=True)
    assert root.resolve() == root and not root.is_relative_to(src)
    root.mkdir(parents=True)
    doctor = cli('doctor')
    mode = cli('mode','query')
    assert doctor['connected'] and doctor['versionMatch'] and doctor['bridgeVersion'] == '4.1.128.eafc08c8'
    assert mode['mode'] == 'HALF_OFFLINE'
    write(root/'env.json', dict(binary=shutil.which('lceda-pro'), doctor=doctor, mode=mode))
    d = root / 'delivery'
    folder = d / 'project'
    for copy in [d/'original', folder]:
        assert snapshot(src) == PINNED
        shutil.copytree(src, copy)
        assert snapshot(copy) == snapshot(src) == PINNED
    base, _ = session(folder, root/'preflight')
    execute(root, src, base, contours())


def execute(root, src, base, allowed):
    from src.banyu.verification.reports import _summary
    d = root / 'delivery'
    folder = d / 'project'
    plan, _, board = observe(folder)
    assert _summary(dict(base,projectSha256=plan['projectSha256'],pcbSha256=plan['pcbSha256']), plan)['status'] == 'passed'
    checks, exports = compare_exports(root/'preflight',base,board,check_properties=True)
    sch, bom = exports
    parts = {ref:dict(pins=row['pins'], bom=bom[ref]) for ref,row in sch.items()}
    assert [(ref,n) for ref,item in sorted(parts.items()) for n,net in item['pins'].items()
            if net == 'HIGH'] == [('LED1','1'),('R11','2')]
    line, = [l for l in base['lines'] if l['net']=='HIGH']
    assert equivalent(line, dict(id=TARGET, net='HIGH', layer=1, start=[698.8189,-275.5906],
                                 end=[982.2835,-275.5906], width=7.0866, locked=False))
    before = board.pcb['LINE',TARGET]
    delta = dict(group='traces',document='pcb',kind='LINE',id=TARGET,fields=['width'],
                 before=before,after=dict(before,width=10),net='HIGH',layer=1,beforeMil=7.0866,afterMil=10)
    spec = dict(request='RailCheck lab: widen HIGH R11.2 to LED1.1 only to 10 mil; rebuild RETURN pours',
                confirmed=True, baseline='original', baseProjectSha256=plan['projectSha256'],
                parts=parts, allowed=[delta, *allowed])
    _check_design(spec,exports,board)
    write(root/'plan.json',dict(source=str(src),candidate=str(folder),plan=plan,
          sizes={k:(src/k).stat().st_size for k in PINNED},units='mil, Y up, degrees, top 1',
          scope=spec,protect='all other objects including LOW, rules and pour definitions',
          recovery='retain failure, restart from pinned source', calibration=checks,
          rehearsal=False, parts=base['all']))
    write(d/'spec.json',spec)
    assert snapshot(folder) == snapshot(d/'original') == snapshot(src) == PINNED
    change = dict(project=base['project'],before=base['lines'],parts=base['all'],ids=[TARGET],width=10)
    saved, log = session(folder, root/'first', change)
    assert snapshot(folder) != PINNED
    reopened, second = session(folder, root/'reopen')
    assert log['after'] == second['before'] == second['after'] and snapshot(src)==PINNED
    assert equivalent(saved['fills'], reopened['fills'])
    for phase,result in [('first',saved),('reopen',reopened)]:
        assert equivalent(result['lines'],[dict(l,width=10) if l['id']==TARGET else l for l in base['lines']])
        current, _, pcb = observe(folder)
        assert _summary(dict(result,projectSha256=current['projectSha256'],pcbSha256=current['pcbSha256']),current)['status']=='passed'
        assert compare_exports(root/phase,result,pcb,check_properties=True)[1]==exports
        assert (root/phase/'BOM.csv').read_bytes()==(root/'preflight/BOM.csv').read_bytes()
    print('two rounds', current['projectSha256'])
    deliver(root)


def deliver(root):
    from src.banyu.verification.manifest import IDENTITY
    d = root/'delivery'
    reader = Reader(root)
    assert reader.open_project(d/'project')['status'] == 'bound'
    plan = reader.bound.plan
    changes = reader.changes('delivery/original')
    spec = read(d/'spec.json')
    assert spec == read(root/'plan.json')['scope']
    assert changes['changes'] == spec['allowed'] and not changes['unresolvedFiles']
    write(d/'changes.json',changes)
    for phase,action in [('first','save_readback'), ('reopen','open_readback')]:
        src = root/phase
        target = d/'checks'/phase
        log, report = read(src/'log.json'), read(src/'native.json')
        row, = log['sessions']
        assert row['closed'] and log['after'] == snapshot(d/'project')
        shared = dict(runId=root.name,phase=phase,sessionId=row['sessionId'],
                      projectSha256=plan['projectSha256'],pcbSha256=plan['pcbSha256'])
        write(target/'session.json',dict(**shared,action=action,operation='revise',outcome='completed',
              cliVersion=read(root/'env.json')['doctor']['bridgeVersion'],errors=[],skipped=[],
              startedAt=log['startedAt'],closedAt=log['closedAt'],identity={k:plan[k] for k in IDENTITY}))
        # This CLI reports eight groups and failedItems, without a per-item skip list.
        # Record omissions against the lab checklist, retaining the unmodified CLI output separately.
        from src.banyu.verification.reports import DRC_GROUPS
        actual = {g['name'] for g in report['detailed']['groups']}
        report['detailed'].setdefault('skippedItems',sorted(DRC_GROUPS - actual))
        write(target/'report.json',dict(**shared,**report))
        for name in ('sch.json','pcb.json','BOM.csv'):
            shutil.copyfile(src/name,target/name)
    (d/'reports').mkdir()
    shutil.copyfile(root/'reopen/BOM.csv',d/'reports/BOM.csv')
    (d/'README.md').write_text(
        '# RailCheck 本机验证件\n\n复制整个 project 后在嘉立创专业版打开 RailCheck.eprj3，检查 Board1 的 P1 与 PCB1。'
        '恢复时另复制 original。绑定 delivery/project，向 banyu_inspect_verification 传 manifest 为 delivery/manifest.json。'
        '详见 reports/review.md。含库件，仅供本地复核。\n',encoding='utf8')
    (d/'reports/review.md').write_text(
        '# HIGH 支路改版\n\n仅 R11.2 到 LED1.1 顶层线从 7.0866 加宽到 10 mil。重算两层 RETURN，'
        '轮廓摘要与预演一致，LOW、原理图和规则不变。两轮 ERC 和严格 DRC 八组均零，7 件 15 脚及 BOM 一致。'
        'skippedItems 按八组清单核对，客户端未提供逐子项跳过列表。未验极性、实物或生产，禁止据此直接投板。\n',encoding='utf8')
    write(d/'manifest.json',build_manifest(d))
    result = reader.inspect_verification(None,None,None,'delivery/manifest.json')
    write(root/'verdict.json',result)
    assert result['status']=='consistent', result
    shutil.make_archive(str(root/'RailCheck-M11'), 'zip',root,'delivery')


if __name__ == '__main__':
    start(Path(os.path.abspath(sys.argv[1])))
