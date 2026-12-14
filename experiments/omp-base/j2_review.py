"""Local J2 fixture preflight and one-time approval for a new native V1 copy."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import unicodedata
from uuid import uuid4

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from review import ERRORS, ROOT, RUNS, bom, digest, read_json, run_path, save, timing

CASE = ROOT / 'cases/j2-connector'
sys.path.insert(0, str(CASE))
import inspect_baseline as base
import revise_connector as connector
from verify_fixture import check_wall

FIXTURE = CASE / 'verification-fixture.json'
EDITOR = '4.1.128.eafc08c8'
QUESTION = ('请确认线束配对视角、针序和外壳尺寸。构造工况示例为“测试工况，预览 J2 换侧插。'
            'PHR-2 的 1 脚接 BAT，2 脚接 GND，+Y 内壁距 1 脚 14.25 mm。”')


def stated_conditions(text):
    # Only explicitly synthetic requests with an unambiguous datum can use the fixture.
    text = ''.join(unicodedata.normalize('NFKC', text).upper().split())
    header = re.match(r'(?:测试|构造)工况[,。:]?(?:请)?(?:预览)?(?:把)?J2(?:换|改)(?:成|为)?侧插[,。:]?PHR-2[的,:]?', text)
    if not header:
        return None
    values = {}
    for field in re.split(r'[,、。]', text[header.end():].rstrip('。.')):
        pin = re.fullmatch(r'(?:PIN([12])|([12])脚)(?:接|=|:)(BAT|GND)', field)
        wall = re.fullmatch(r'\+Y内壁距(?:离)?(?:1脚|PIN1)(\d{1,4}(?:\.\d{1,3})?)(?:MM|毫米)', field)
        if pin:
            key, value = 'pin' + (pin[1] or pin[2]), pin[3]
        elif wall:
            key, value = 'wallYmm', float(wall[1])
        else:
            return None
        if key in values:
            return None
        values[key] = value
    return values if len(values) == 3 else None


def inputs():
    tools = ROOT / 'practice/555-breathing/tools'
    files = [Path(__file__), HERE / 'review.py', FIXTURE, ROOT / 'tools/verify-cli.py']
    files.extend(CASE / name for name in ('inspect_baseline.py', 'revise_connector.py', 'verify_fixture.py'))
    files.extend(tools / name for name in ('build_native.py', 'editor.js', 'schematic_layout.py', 'verify_native.py', 'revise_timing.py'))
    files.extend(base.BASELINE.parent / name for name in ('BOM.csv', 'netlist.json', 'pcb-netlist.json'))
    hashes = {p.relative_to(ROOT).as_posix(): sha256(p.read_bytes()).hexdigest() for p in files}
    return {'project': base.baseline_hashes(), 'files': hashes}


def evaluate(request, args):
    expected = stated_conditions(request)
    if expected is None:
        if args is not None:
            raise ValueError('缺少已确认的测试约束，不能补猜参数')
        return dict(status='clarify', answer=QUESTION)
    if args != expected or type(args['wallYmm']) not in (int, float):
        raise ValueError('工具参数与原始针序或内壁位置不一致')
    fixture = read_json(FIXTURE)
    archived = base.BASELINE.parent
    original = bom(archived / 'BOM.csv')[1]['J2']
    pins = base.j2_pins(archived / 'netlist.json')
    if (pins != base.EXPECTED_PINS or pins != base.j2_pins(archived / 'pcb-netlist.json', pcb=True)
            or pins != fixture['expectedNetworks'] or original['mpn'] != base.EXPECTED_MPN
            or original['footprint'] != connector.OLD_FOOTPRINT):
        raise ValueError('原理图、PCB、BOM 或工况与 J2 基准不符')
    harness = {f'J2.{i}': args[f'pin{i}'] for i in (1, 2)}
    mismatch = [dict(pad=k, board=v, harness=harness[k]) for k, v in sorted(pins.items()) if harness[k] != v]
    wall = dict(name='inner wall in +Y', startsAtYmm=expected['wallYmm'])
    clearance = check_wall(fixture['insertionEnvelopeMm'], wall, fixture['minimumGapMm'])
    proposal = dict(allowedRefs=['J2'], previous=original['mpn'], mpn=connector.NEW_MPN,
                    footprint=connector.NEW_FOOTPRINT, boardPins=pins, harness=harness, wall=wall,
                    polarityMismatches=mismatch, clearance=clearance, scope=fixture['scope'],
                    schematicDisplay='原理图分区与隐藏导入元数据', physicalApproval=False)
    issues = [f"{m['pad']} 板端 {m['board']}、线束 {m['harness']}" for m in mismatch]
    if not clearance['accepted']:
        issues.append(f"+Y 内壁侵入插拔包络 {clearance['intrusionMm']:g} mm" if 'intrusionMm' in clearance else
                      f"内壁净距 {clearance['signedGapMm']:g} mm，要求至少 {clearance['requiredGapMm']:g} mm")
    if issues:
        return dict(status='blocked', preview=proposal, answer='已拦截。' + '。'.join(issues) + '。')
    return dict(status='awaiting_confirmation', preview=proposal,
                answer=f"J2 候选 {connector.NEW_MPN}，1 脚 BAT、2 脚 GND。构造内壁净距 "
                       f"{clearance['signedGapMm']:g} mm。等待本机确认，实物线束和外壳待核。")


def prepare(directory, request, args):
    output = run_path(directory)
    result = evaluate(request, args)
    if result['status'] != 'awaiting_confirmation':
        return result
    review = dict(task='j2', runId=uuid4().hex, directory=output.relative_to(RUNS.resolve()).as_posix(),
                  request=request, args=args, plan=result['preview'], editorVersion=EDITOR, inputs=inputs())
    output.mkdir(exist_ok=False)
    token = digest(review)
    save(output / 'review.json', dict(sha256=token, **review))
    return dict(reviewSha256=token, **result)


def decide(directory, token, *, approve, source='local-cli'):
    output = run_path(directory)
    review = read_json(output / 'review.json')
    if (review.get('task') != 'j2' or review.pop('sha256') != token or digest(review) != token
            or review['directory'] != output.relative_to(RUNS.resolve()).as_posix()):
        raise ValueError('J2 任务或确认摘要不匹配')
    decision = dict(runId=review['runId'], reviewSha256=token, source=source, approved=approve,
                    utc=datetime.now(timezone.utc).isoformat())
    with (output / 'decision.json').open('x', encoding='utf-8') as stream:
        json.dump(decision, stream, indent=2)
    report = dict(**decision, stage='revalidate' if approve else 'rejected', passed=False, physicalApproval=False)
    try:
        if approve:
            check = evaluate(review['request'], review['args'])
            if (check['status'] != 'awaiting_confirmation' or check['preview'] != review['plan']
                    or review['inputs'] != inputs() or review['editorVersion'] != EDITOR):
                raise ValueError('基准、约束或改版程序发生变化，请重新预览')
            doctor = base.cli('doctor')
            if not (doctor['connected'] and doctor['versionMatch'] and doctor['bridgeVersion'] == EDITOR):
                raise RuntimeError('需要连接版本匹配的嘉立创桌面端 ' + EDITOR)
            report['stage'] = 'apply'
            revision = output / 'revision'
            if not connector.run(revision):
                raise RuntimeError(read_json(revision / 'result.json').get('error', 'J2 工程复验失败'))
            report['stage'] = 'verify'
            actual = read_json(revision / 'result.json')
            plan = review['plan']
            if (actual['bridgeVersion'] != EDITOR or actual['baselineSha256'] != review['inputs']['project']
                    or not actual['baselineUnchanged'] or not actual['passed'] or not actual['j2PadsAndAssemblyOutlineVerified']
                    or actual['bomJ2']['mpn'] != plan['mpn'] or actual['pcbFootprint'] != plan['footprint']
                    or any(base.j2_pins(revision / name, pcb=pcb) != plan['harness']
                           for name, pcb in [('netlist.json', False), ('pcb-netlist.json', True)])
                    or len(actual['sessions']) != 2 or not all(s['closed'] for s in actual['sessions'])):
                raise ValueError('保存后的 J2 工程或会话与确认记录不符')
            report.update(stage='verified', passed=True, clearance=plan['clearance'],
                          revisionSha256=timing.file_hashes(revision))
    except ERRORS as error:
        report['error'] = str(error)
    finally:
        report['baselineUnchanged'] = review['inputs']['project'] == base.baseline_hashes()
        if not report['baselineUnchanged']:
            report.update(passed=False, stage='baseline_integrity', error='原始基准已变化')
        save(output / 'result.json', report)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--preview', action='store_true')
    action.add_argument('--confirm', metavar='SHA256')
    action.add_argument('--reject', metavar='SHA256')
    args = parser.parse_args()
    try:
        if args.preview:
            print(json.dumps(prepare(args.directory, **json.load(sys.stdin))))
        else:
            outcome = decide(args.directory, args.confirm or args.reject, approve=args.confirm is not None)
            print(outcome['stage'], outcome.get('error', ''), args.directory / 'result.json')
            raise SystemExit(0 if outcome['passed'] or outcome['stage'] == 'rejected' else 1)
    except ERRORS as error:
        parser.exit(1, f'{error}\n')
