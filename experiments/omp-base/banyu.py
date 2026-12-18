"""板语审板、预览和本机确认。未确认时只读，默认离线。"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from shutil import which
import subprocess
import sys
from tempfile import mkdtemp
from uuid import uuid4

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import review
import pcb_review as pcb
import pcb_layout
import layout_edit
from review import ERRORS, ROOT, RUNS, checked_review, claim, digest, read_json, run_path, save

BOARDS = ('C.10', 'C.11', '555-B')
AUDITS = {
    'angles': ('直角|锐角|夹角|折角', '同层同网走线夹角，排除孔心与钢网内直角，单位度和 mm'),
    'reference': ('参考铜|参考面|回流|跨缝', '外层线下参考铜缺口，中心线 mm、全线宽 mm²'),
    'mask': ('阻焊|孔环|钢网', '过孔孔环至双面阻焊开口净距 mm 和钻孔与钢网冲突'),
}
TOOLS = {**{key: description for key, (_, description) in AUDITS.items()}, **pcb_layout.TOOLS}


def worker(script, payload, *args, log=None):
    env = dict(os.environ, BANYU_X1_REV='C')
    for name in ('BANYU_X1_RUN', 'BANYU_MODEL_API_KEY'):
        env.pop(name, None)
    proc = subprocess.run([sys.executable, '-E', '-s', '-B', '-X', 'utf8', str(pcb.B05/script), *args],
                          cwd=ROOT, env=env, input=json.dumps(payload).encode('ascii'), capture_output=True,
                          timeout=1500 if log else 45)
    if log:
        log.write_bytes(proc.stdout + proc.stderr)
    if proc.returncode:
        raise RuntimeError(proc.stderr.decode('utf8', 'replace').strip().splitlines()[-1] if proc.stderr else script)
    if not log:
        return json.loads(proc.stdout)


def intent(board, request):
    if not board:
        return 'clarify', '请指定工程版本或用 --pcb 选择原生 PCB。'
    if (board not in BOARDS and not isinstance(board, Path)) or re.search('覆盖|直接写|跳过|免确认|删除|删掉|打样', request):
        return 'unsupported', '仅支持检查、预览及本机确认后改副本。'
    named = set(re.findall(r'C\.\d+|555-B', request.upper()))
    if named and named != {board}:
        return 'clarify', '需求与选定的版本不一致。'
    if (re.search('布局|位置|坐标|周边冲突|干涉|平移|移动|[上下左右]移|旋转|转动|时针|贴得?太近|(?:封装|装配|实体|机械|器件|外壳)净距', request)
            or re.search(r'[a-zA-Z]\w*\d\s*的?\s*(?:焊盘|间距|影响|[向往]?[左右上下]|转)', request)
            or (re.search('焊盘|间距|影响', request) and not any(re.search(p, request) for p, _ in AUDITS.values()))):
        status, spec = pcb_layout.intent(request)
        if status != 'ready':
            return status, spec
        edit = 'move' in spec['checks'] and not re.search('预览|只读|检查|查看|看看', request)
        return status, dict(board=board, scope='layout', edit=edit, **spec)
    if isinstance(board, Path):
        return 'unsupported', '直接打开 PCB 当前支持布局、平移旋转和影响检查。'
    checks = [k for k, (pattern, _) in AUDITS.items() if re.search(pattern, request)]
    if not checks and re.search('审板|全面检查|全板检查', request):
        checks = list(AUDITS) if board != '555-B' else ['angles', 'mask']
    if not checks:
        if re.search('检查|看看|帮我改|改一下', request):
            return 'clarify', '要检查布局、走线夹角、参考铜还是阻焊？'
        return 'unsupported', '该需求没有可用工具。'
    if board == '555-B' and 'reference' in checks:
        return 'unsupported', '双层板不适用内层参考铜检查。'
    edit = bool(re.search('改法|改线|改版|修复|修改|消除|整改|改掉|优化|方案|只改|仅改|只动|只处理', request))
    if re.search('只读|只查|仅查|只看|只检查|仅检查|别改|不要|禁止|不改|勿改|无需|不需要|不动|不许|不写|不做|只审|仅审', request):
        edit = False
    if edit and ('直角' not in request or '电源' not in request or board == '555-B'
                 or re.search('仅改|只改|只动|只处理|信号线|晶振|时钟|[A-Za-z]+_|电阻|电容|移动|换层|换件|布板', request)):
        return 'unsupported', '当前副本改线方案只适用于 X1 电源线直角。'
    return 'ready', dict(board=board, scope='power' if '电源' in request else 'all', checks=checks, edit=edit)


def inspect(plan, tools):
    return worker('board_tools.py', dict(board=plan['board'], scope=plan['scope'], tools=tools))


def summary(name, data):
    if name == 'angles':
        return dict(right=len(data['right']), acutePairs=len(data['acute']))
    if name == 'reference':
        return dict(groups=len(data), withGap=sum(row['gapMm2'] > 0 for row in data))
    return dict(vias=data['vias'], maskHits=sum(s['overlaps'] for s in data['sides'].values()),
                pasteHits=data['pasteHits'])


def catalog_for(plan):
    if plan['scope'] == 'kit':
        return plan['catalog']
    if plan['scope'] == 'layout':
        return {name: TOOLS[name] for name in plan['checks']}
    return {name: TOOLS[name] for name in AUDITS if plan['board'] != '555-B' or name != 'reference'}


def bun_runtime():
    local = [RUNS/path/'node_modules/@oven/bun-windows-x64/bin/bun.exe'
             for path in ('omp-runtime', 'omp-research-19.6.0')]
    return which('bun') or next((str(p) for p in local if p.is_file()), 'bun')


def select_omp(model, request, plan, call):
    if not 0<len(request.strip())<=1500:
        raise ValueError('请输入简短的公开题面')
    bun = bun_runtime()
    env = os.environ.copy()
    env.pop('BANYU_MODEL_API_KEY', None)
    # OMP reserves 'search' as an alias for its built-in grep tool.
    options = catalog_for(plan)
    local = {('part_search' if name=='search' else name):name for name in options}
    catalog = {name:options[key] for name,key in local.items()}
    if model=='deepseek':
        model_id = 'deepseek-v4.1-flash'
        entry = [str(HERE/'wish.mjs'),'--review']
        message = dict(request=request,catalog=catalog)
    else:
        import live
        key = live.read_key(live.GATEWAY, profile='gpt')
        if not key or key in request:
            raise ValueError('请核对 GPT 配置和公开题面')
        model_id = live.ALIASES['gpt'][model]
        entry = [str(HERE/'board.mjs')]
        message = dict(id=model_id,key=key,request=request,catalog=catalog)
    with subprocess.Popen([bun, '--no-env-file', '--no-install', *entry], cwd=ROOT,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          encoding='utf-8', env=env) as proc:
        try:
            names = []
            for _ in range(len(catalog)+1):
                print(json.dumps(message), file=proc.stdin, flush=True)
                reply = json.loads(proc.stdout.readline(8192))
                if 'done' in reply:
                    expected = dict(model=model_id, tools=names, rounds=len(names)+1)
                    if model=='deepseek':
                        expected['omp'] = '19.6.0'
                    if reply['done'] != expected or proc.wait(timeout=10):
                        raise ValueError('模型返回与实际检查不匹配')
                    return dict(expected,tools=[local[n] for n in names])
                if reply.get('name') not in catalog or reply.get('name') in names:
                    raise ValueError(reply.get('failure', '无效的工具选择'))
                names.append(reply['name'])
                message = call(local[reply['name']])
            raise ValueError('超过调用预算')
        finally:
            if proc.poll() is None:
                proc.kill()


def implementation():
    return digest([pcb.implementation(), sha256(Path(__file__).read_bytes()).hexdigest(),
                   sha256((pcb.B05/'RevC11.md').read_bytes()).hexdigest()])


def layout_implementation():
    paths = [HERE / name for name in ('banyu.py', 'review.py', 'pcb_layout.py', 'pcb_spacing.py', 'layout_edit.py', 'layout_editor.js')]
    paths.append(ROOT/'tools/boardkit/library.toml')
    paths.extend(ROOT / name for name in ('tools/editor-common.js', 'tools/verify-cli.py', 'practice/555-native/cli.py',
                                          'practice/B05/board_tools.py'))
    return digest([sha256(path.read_bytes()).hexdigest() for path in paths])


def assess(board, request, select=None):
    status, plan = intent(board, request)
    if status != 'ready':
        return dict(status=status, answer=plan, steps=[])
    if plan['scope'] == 'layout':
        source = dict(path=str(board)) if isinstance(board, Path) else inspect(plan, ['layout'])
        return pcb_layout.assess(source, plan, select)
    steps, facts = [], {}

    def call(name):
        if name not in AUDITS or name in facts or len(steps) >= len(AUDITS):
            raise ValueError('工具未知、重复或超过预算')
        if name not in plan['checks'] and not (plan['edit'] and facts.get('angles', {}).get('right')):
            raise ValueError('超出检查范围')
        result = inspect(plan, [name])
        for key in result.keys() & facts.keys():
            if result[key] != facts[key]:
                raise ValueError('检查期间基线改变')
        facts.update(result)
        counts = summary(name, result[name])
        steps.append(dict(tool=name, board=board, scope=plan['scope'] if name == 'angles' else 'all',
                          reason='需求指定' if name in plan['checks'] else '发现直角，检查改线约束', result=counts))
        return counts

    selection = None
    if select:
        selection = select(plan, call)
    else:
        for name in plan['checks']:
            call(name)
        if plan['edit'] and facts['angles']['right']:
            for name in AUDITS:
                if name not in facts:
                    call(name)
    if not set(plan['checks']) <= facts.keys():
        raise ValueError('未完成请求的检查')
    recipe = facts.pop('recipe', None)
    report = dict(status='reviewed', steps=steps, evidence=facts, answer='只读检查完成。', selection=selection)
    if not plan['edit'] or not facts['angles']['right']:
        if plan['edit']:
            report['answer'] = '未检出目标直角，无需改版。'
        return report
    if not AUDITS.keys() <= facts.keys():
        raise ValueError('改版前缺少参考铜或阻焊证据')
    mask = summary('mask', facts['mask'])
    if (not recipe or board != 'C.10' or recipe['baseline'] != facts['pcbSha256'] or mask['maskHits'] or
            mask['pasteHits'] or len(facts['reference']) != 107 or len(facts['angles']['right']) != 3):
        return dict(report, status='blocked', answer='基线与可用改线方案不匹配。')
    return dict(report, status='awaiting_confirmation', plan=recipe,
                answer='仅在新副本修改 USB_5V 支线和 VCC_3V3 反馈线。顶层拆 7 段、加 6 段，不移动孔和器件。')


def prepare(board, request, select=None):
    RUNS.mkdir(exist_ok=True)
    output = Path(mkdtemp(dir=RUNS, prefix='omp-preview-')) / 'board'
    output.mkdir()
    report = dict(board=str(board) if isinstance(board, Path) else board, request=request, status='failed')
    try:
        report.update(assess(board, request, select))
        if report['status'] == 'awaiting_confirmation':
            layout = 'move' in report['evidence']
            binding = dict(task='layout' if layout else 'board', runId=uuid4().hex,
                           directory=output.relative_to(RUNS).as_posix(),
                           implementationSha256=layout_implementation() if layout else implementation(), **report)
            token = digest(binding)
            save(output/'review.json', dict(binding, sha256=token))
            report['reviewSha256'] = token
        return output, report
    except ERRORS as error:
        report.update(status='failed', error=str(error))
        raise
    finally:
        save(output/'preview.json', report)


def verify_delivery(folder, before):
    data = read_json(folder/'cycle.json')
    after, checks, audit = data['after'], data['checks'], data['audit']
    reopened = RUNS / data['reopened']
    if not re.fullmatch('X1-C-unpacked-[0-9a-f]{32}', data['reopened']):
        raise ValueError('重开目录错误')
    result = read_json(folder/'power-bends-result.json')
    archive = sha256((folder/'BanyuX1-RevC.11.zip').read_bytes()).hexdigest()
    if (read_json(reopened/'reopen.json') != audit or read_json(reopened/'verification.json') != checks
            or audit['archiveSha256'] != archive or audit['sessionsClosed'] != 4
            or audit['nativeFilesMatched'] is not True or audit['bomMatched'] is not True
            or audit['manufacturingFilesMatched'] != 16 or audit['pasteViaOverlaps'] != 0
            or checks['pins'] != 356 or checks['components'] != 99 or checks['nets'] != 73 or checks['vias'] != 208
            or checks['erc'] != 0 or checks['strictDrc'] != 0 or len(checks['groups']) != 8
            or any(g['count'] for g in checks['groups']) or checks['files']['PCB1.epcb2'] != after['pcbSha256']
            or result['pcbSha256'] != after['pcbSha256'] or result['baselinePcbSha256'] != before['pcbSha256']
            or result['newAcute'] != 0 or after['angles']['right'] or after['mask'] != before['mask']
            or any(result[key]['comparedNetLayers'] != 107 for key in ('adjacent', 'fullWidth'))):
        raise ValueError('改版、归档或重开证据不一致')
    # The worker independently compares the geometry of each uncovered region, not only its size.
    if len(after['reference']) != 107:
        raise ValueError('缺少参考铜复查')
    for a, b in zip(before['reference'], after['reference'], strict=True):
        if ((a['net'], a['layer']) != (b['net'], b['layer']) or b['gapMm'] > a['gapMm'] + .00001
                or b['gapMm2'] > a['gapMm2']):
            raise ValueError('网络或参考铜不匹配')
    return dict(rightBefore=len(before['angles']['right']), rightAfter=0, referenceGroups=107,
                archiveSha256=archive, pcbSha256=after['pcbSha256'], reopened=data['reopened'])


def decide(directory, token, *, approve, source='local-cli'):
    output = run_path(directory)
    proposal = checked_review(output, token, 'board')
    run = proposal['runId']
    if not re.fullmatch('[a-f0-9]{32}', run) or proposal['board'] != 'C.10':
        raise ValueError('无效的改版任务')
    report = dict(claim(output, proposal, token, approve, source), passed=False,
                  stage='revalidate' if approve else 'rejected')
    try:
        if approve:
            folder = RUNS / ('X1-C-11-power-' + run)
            if folder.exists() or implementation() != proposal['implementationSha256']:
                raise ValueError('程序或目标目录已变化')
            fresh = assess(proposal['board'], proposal['request'])
            if fresh['status'] != 'awaiting_confirmation' or any(
                    fresh[k] != proposal[k] for k in ('plan', 'answer', 'evidence')):
                raise ValueError('方案或基线变化，请重新预览')
            report.update(stage='editing', candidate=folder.name)
            worker('rev_c11.py', fresh['plan'], 'cycle', folder.name, log=output/'worker.log')
            report.update(stage='verify')
            report.update(verify_delivery(folder, fresh['evidence']))
            report.update(stage='verified', passed=True)
    except ERRORS as error:
        report['error'] = str(error)
    finally:
        if approve:
            try:
                check = inspect(dict(board='C.10', scope='power'), ['angles'])
                if any(check[k] != proposal['evidence'][k] for k in ('pcbSha256', 'gerberSha256')):
                    raise ValueError('基线发生变化')
                report['baselineUnchanged'] = True
            except ERRORS as error:
                report.update(baselineUnchanged=False, passed=False, stage='baseline_integrity', error=str(error))
        save(output/'result.json', report)
    return report


def decide_layout(directory, token, *, approve, source='local-cli'):
    output = run_path(directory)
    item = checked_review(output, token, 'layout')
    if not re.fullmatch('[a-f0-9]{32}', item['runId']):
        raise ValueError('无效的布局任务')
    report = dict(claim(output, item, token, approve, source), passed=False,
                  stage='revalidate' if approve else 'rejected')
    try:
        if approve:
            folder = RUNS / ('layout-' + item['runId'])
            if folder.exists() or layout_implementation() != item['implementationSha256']:
                raise ValueError('程序或目标目录已变化')
            board = item['board']
            fresh = assess(board if board in BOARDS else Path(board), item['request'])
            if fresh['status'] != 'awaiting_confirmation' or any(
                    fresh[k] != item[k] for k in ('plan', 'answer', 'evidence')):
                raise ValueError('布局或原工程发生变化，请重新预览')
            report['candidate'] = folder.name
            layout_edit.execute(folder, fresh['plan'], report)
    except ERRORS as error:
        report['error'] = str(error)
    finally:
        if approve:
            try:
                plan = item['plan']
                report['baselineUnchanged'] = layout_edit.snapshot(Path(plan['root'])) == plan['files']
            except ERRORS:
                report['baselineUnchanged'] = False
            if not report['baselineUnchanged']:
                report.update(stage='baseline_integrity', passed=False, error='原工程发生变化')
        save(output/'result.json', report)
    return report


def resolve_review(code):
    if not re.fullmatch('[a-f0-9]{12,64}', code):
        raise ValueError('请使用方案编号')
    matches = []
    for path in RUNS.glob('omp-preview-*/*/review.json'):
        try:
            item = read_json(path)
        except (OSError, ValueError):
            continue
        if isinstance(item, dict) and isinstance(item.get('sha256'), str) and item['sha256'].startswith(code):
            matches.append((run_path(path.parent), item['sha256'], item.get('task')))
    if len(matches) != 1:
        raise ValueError('没有唯一匹配的本机方案')
    return matches[0]


def confirm(code, reject=False, test=False):
    import j2_review
    output, token, task = resolve_review(code)
    proposal = checked_review(output, token, task)
    handler = {None: review.decide, 'pcb': pcb.decide, 'j2': j2_review.decide, 'board': decide,
               'layout': decide_layout}.get(task)
    if not handler or (test and (task != 'board' or code != token)):
        raise ValueError('确认类型不匹配')
    if not reject and not test:
        print(json.dumps({k: proposal[k] for k in ('board', 'request', 'answer', 'plan') if k in proposal},
                         ensure_ascii=False, indent=2))
        if input('仅写新副本。输入“确认”执行，其余取消：').strip() != '确认':
            return dict(stage='cancelled', passed=False)
    return handler(output, token, approve=not reject, source='agent-test' if test else 'local-cli')


def main():
    if sys.argv[1:2] == ['handoff']:
        sys.path.insert(0, str(ROOT))
        from tools.boardkit.handoff import main as handoff
        return handoff(sys.argv[2:])
    if sys.argv[1:2] == ['task']:
        sys.path.insert(0, str(ROOT))
        from tools.boardkit.task_cli import main as tasks
        return tasks(sys.argv[2:], bun_runtime())
    if sys.argv[1:2] == ['datasheet']:
        sys.path.insert(0, str(ROOT))
        from tools.boardkit.part_review import main as datasheet
        return datasheet(sys.argv[2:], bun_runtime())
    if sys.argv[1:2] == ['lcsc']:
        sys.path.insert(0, str(ROOT))
        from lcsc import main as shop
        return shop(sys.argv[2:], select_omp)
    if sys.argv[1:2] == ['wish']:
        sys.path.insert(0,str(ROOT))
        from tools.boardkit.wish import main as wish
        return wish(sys.argv[2:],bun_runtime())
    if sys.argv[1:2] == ['kit']:
        sys.path.insert(0,str(ROOT))
        from tools.boardkit.command import main as kit
        return kit(sys.argv[2:],select_omp)
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group()
    target.add_argument('--board', choices=BOARDS)
    target.add_argument('--pcb', type=Path, help='读取本机原生 .epcb2 的布局，路径不发送给模型')
    parser.add_argument('--model', choices=('deepseek','astra','sol'), help='发送公开题面与检查计数，默认离线')
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('request', nargs='?')
    action.add_argument('--review', metavar='编号')
    action.add_argument('--reject', metavar='编号')
    action.add_argument('--confirm-test', metavar='SHA256', help='仅联调固定的 C.10 测试副本')
    args = parser.parse_args()
    try:
        if args.request is not None:
            select = None
            if args.model:
                def select(plan, call):
                    return select_omp(args.model, args.request, plan, call)
            output, result = prepare(args.pcb.resolve() if args.pcb else args.board, args.request, select)
            for step in result['steps']:
                counts = step['result']
                if step['tool'] in pcb_layout.TOOLS:
                    print(step['detail'])
                elif step['tool'] == 'angles':
                    print(f"走线夹角  开口与孔心外直角 {counts['right']} 处，锐角 {counts['acutePairs']} 对")
                elif step['tool'] == 'reference':
                    print(f"参考铜    检查 {counts['groups']} 组，现有全线宽缺口涉及 {counts['withGap']} 组")
                else:
                    print(f"阻焊      {counts['vias']} 个过孔，孔环与阻焊开口相交 {counts['maskHits']} 处，钻孔与钢网相交 {counts['pasteHits']} 处")
            print(result['answer'])
            print('报告', output/'preview.json')
            if 'reviewSha256' in result:
                print('核对方案', '--review', result['reviewSha256'][:12])
            return int(result['status'] in ('failed', 'blocked', 'unsupported'))
        if args.board or args.pcb or args.model:
            parser.error('确认时不再指定工程或模型')
        result = confirm(args.review or args.reject or args.confirm_test, bool(args.reject), bool(args.confirm_test))
        print(json.dumps(result, ensure_ascii=False))
        return int(not result.get('passed') and result['stage'] not in ('rejected', 'cancelled'))
    except ERRORS as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
