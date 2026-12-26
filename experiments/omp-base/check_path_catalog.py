"""Paired path discovery and unrelated tasks using only the 12 production MCP tools."""
import argparse
import asyncio
from collections import Counter
from contextlib import AsyncExitStack
from datetime import datetime, timezone
from math import isclose
from pathlib import Path
from uuid import uuid4

from jsonschema import Draft202012Validator

from check_path_ab import ROOT, SETTINGS, REVIEW, digest, encode, parse, save, score
from check_path_choice import CALLS, ROUNDS, DESCRIPTION_ORDER, PROMPT, exchange, online_client, read
from path_choice_cases import exercise
from path_choice_tools import OLD_DESCRIPTION, PATH, bound_service, tool

LOCAL = ROOT / 'native-replay/path-catalog'
ARMS = ('old', 'new')
PAIR_HINT = 'paths_only 需要 path_pairs，不能同时过滤、分页、请求审查或 SVG'
EXAMPLE_HINT = ('缺少 path_pairs。请将待查询的焊盘对按原顺序放入 path_pairs。'
                '参数结构示例 {"path_pairs":[{"start":"U1.1","end":"C1.1"}],"paths_only":true}。'
                '替换示例端点，不要改成二维数组。不要同时过滤、分页、请求审查或 SVG。')
GENERIC = 'invalid PCB query or incompatible filters'
BOUND = '已绑定当前合成板的保存版。'
DIRECT = BOUND + '按问题核对保存记录。最终只输出指定字段的 JSON 对象，不能增减字段，不用 Markdown。'
RECHECK = '请根据保存记录复核各字段，发现错误再修正。按原格式重新输出完整 JSON 对象。'
# Independent labels. No expected tools or reference answers in the question.
OTHER = {
    'pins': ('fan', '分别查 C9.1 和 D2.1 的网络名。以这两个位号.脚号为键，网络名字符串为值。',
             {'C9.1': 'V', 'D2.1': 'G'}),
    'positions': ('islands', '给我 T3.1 和 R3.1 的焊盘中心坐标，PCB 原始 mil 坐标，Y 向下。'
                  '以这两个位号.脚号为键，[x,y] 为值，各取最近整数。',
                  {'T3.1': [120, 30], 'R3.1': [30, 100]}),
    'segment': ('bypass', '查走线 ID b2 的网络名 net、数字层号 layer 和以毫米表示的线宽 widthMm。',
                dict(net='V', layer=2, widthMm=0.1778)),
    'layers': ('weave', '统计整个 V 网络的所有直线段，含分支。给出走线段总数 traces、过孔数 vias、'
               '第 1 层和第 2 层各自的平面线长 topMil、bottomMil。长度单位 mil，过孔不计入长度。',
               dict(traces=9, vias=4, topMil=460, bottomMil=150)),
    'rules': ('fan', '读取保存记录的 missingRuleFields（字符串数组，按字母排序）、填充时效 freshness '
              '和生效优先级 effectiveRulePriority，按这些英文字段名输出原值。',
              dict(missingRuleFields=['RADIUS', 'SAFE', 'TRACK'], freshness='unknown', effectiveRulePriority='unknown')),
    'inventory': ('bypass', '核对当前工程的器件数 components、焊盘数 pads、网络数 netCount 和'
                  '按字母排序的全部网络名数组 nets。',
                  dict(components=5, pads=5, netCount=2, nets=['G', 'V'])),
}

# Forward only fields from these synthetic records. Drop paths, messages, report
# bodies and wall-clock fields, including the timestamp in reviewFacts.
FIELDS = {
    'banyu_list_projects': 'count workspaceState referenceCounts',
    'banyu_read_reference': 'status',
    'banyu_open_project': 'status parts boardBoundsMm',
    'banyu_project_status': 'status filesUnchanged reportStatus',
    PATH: 'status objects total offset next_offset pathSummary pathEvidence savedEvidence rules layers '
          'ruleSelectors netClasses nets copperLayers boardBounds boardBoundsUnits units',
    'banyu_project_overview': 'status reportStatus components pads netCount nets netsTruncated parts nextOffset boardBoundsMm',
    'banyu_inspect_verification': 'status fabricationApproved',
    'banyu_trace': 'status id net layer start end widthMm locked grouped',
    'banyu_pin': 'matched ref pin nets peers peerCount',
    'banyu_net': 'matched net pads padCount truncated',
    'banyu_changes': 'status',
    'banyu_ticket': 'status pauseHandoff fabricationApproved',
}


def catalog(specs):
    if len(specs) != 12 or {s.name for s in specs} != set(FIELDS) or not all(s.annotations.readOnlyHint for s in specs):
        raise ValueError('expected the 12 read-only MCP tools')
    if next(s for s in specs if s.name == PATH).description == OLD_DESCRIPTION:
        raise ValueError('no description change')
    return {arm: [tool(s.name, OLD_DESCRIPTION if arm == 'old' and s.name == PATH else s.description,
                       s.inputSchema) for s in specs] for arm in ARMS}


def project_result(name, ctx):
    data = {k: ctx[k] for k in FIELDS[name].split() if ctx.get(k) is not None}
    # Preserve the two original catalog arms' geometry inputs for exact replay.
    if name == PATH and data.get('pathEvidence'):
        data['pathEvidence'] = [{k: v for k, v in row.items() if k != 'endpointComparison'}
                                for row in data['pathEvidence']]
    if name == PATH and ctx.get('reviewFacts'):
        facts = ctx['reviewFacts']
        data['reviewFacts'] = {k: facts[k] for k in ('scope', 'nets', 'total', 'offset', 'nextOffset')}
    return data


def adapter(client, specs, files, *, feedback=False, example=False):
    lookup = {s.name: s for s in specs}

    async def invoke(fn):
        spec = lookup.get(fn.get('name'))
        raw = fn.get('arguments')
        if not spec or not isinstance(raw, str) or len(raw) > 20000:
            return dict(error='unavailable tool or invalid arguments')
        args = parse(raw)
        if (not isinstance(args, dict) or args.keys() - spec.inputSchema['properties'].keys()
                or not Draft202012Validator(spec.inputSchema).is_valid(args)):
            return dict(error='invalid arguments')
        if spec.name == 'banyu_read_reference':
            return dict(error='no reference materials in this synthetic project')
        if spec.name == 'banyu_open_project' and args['project'] not in ('.', 'Test.eprj3'):
            return dict(error='only the bound synthetic project is available')
        reply = await client.call_tool(spec.name, args)
        ctx = reply.structuredContent
        if reply.isError or not ctx:
            return dict(error='tool failed')
        if spec.outputSchema:
            Draft202012Validator(spec.outputSchema).validate(ctx)
        if ctx.get('pcbSha256') and ctx['pcbSha256'] != files['pcb/Test.epcb2']:
            raise ValueError('PCB fingerprint changed')
        if spec.name == PATH:
            if ctx.get('status') != 'available':
                if (feedback and args.get('paths_only') is True and not args.get('path_pairs')
                        and ctx.get('status') == 'unavailable' and ctx.get('applied') is False
                        and ctx.get('errorType') == 'ValueError' and ctx.get('message') == PAIR_HINT):
                    return dict(error=EXAMPLE_HINT if example else PAIR_HINT)
                return dict(error=GENERIC)
            if (ctx['applied'] is not False or ctx['savedEvidence']['freshness'] != 'unknown'
                    or ctx['pcbSha256'] != files['pcb/Test.epcb2']
                    or (ctx.get('pathSummary') and ctx['pathSummary']['electricalConnectivityVerified'] is not False)):
                raise ValueError('saved evidence mismatch')
        return project_result(spec.name, ctx)

    return invoke


def cases():
    rows = {}
    for i, (board, threshold, _) in enumerate(DESCRIPTION_ORDER):
        task, gold = exercise(board, threshold)
        question = dict(pairs=task['pairs'], thresholdMil=threshold)
        rows[board] = dict(board=board, prompt=BOUND + PROMPT, question=encode(question), review=REVIEW,
                           pairs=task['pairs'], gold=gold, first=ARMS[i % 2])
    for i, (name, (board, question, gold)) in enumerate(OTHER.items()):
        rows[name] = dict(board=board, prompt=DIRECT, question=question, review=RECHECK,
                          pairs=[], gold=gold, first=ARMS[i % 2])
    return rows


def manifest(rows, tools, files):
    trials = {}
    for name, row in rows.items():
        for arm in (ARMS if row['first'] == ARMS[0] else ARMS[::-1]):
            trials[name + '-' + arm] = dict(case=name, arm=arm, task=digest(row))
    return dict(settings=SETTINGS, rounds=ROUNDS, calls=CALLS, tools=tools, files=files, trials=trials)


def recovery_plan(rows, tools, files, *, example=False):
    feedback = dict(specific=PAIR_HINT, example=EXAMPLE_HINT) if example else dict(generic=GENERIC, specific=PAIR_HINT)
    plan = manifest(rows, {arm: tools['new'] for arm in feedback}, files)
    plan['trials'] = {}
    for i, (name, row) in enumerate(rows.items()):
        for arm in (reversed(feedback) if i % 2 else feedback):
            plan['trials'][name + '-' + arm] = dict(case=name, arm=arm, task=digest(row))
    plan['opening'] = dict(id='call_missing_pairs', type='function',
                           function=dict(name=PATH, arguments='{"paths_only": true}'))
    plan['feedback'] = feedback
    return plan


async def seed_error(messages, plan, arm, invoke):
    call = plan['opening']
    out = await invoke(call['function'])
    if out != dict(error=plan['feedback'][arm]):
        raise ValueError('unexpected opening diagnostic')
    messages.append(dict(role='assistant', content='', tool_calls=[call]))
    messages.append(dict(role='tool', tool_call_id=call['id'], content=encode(out)))


def matched(answer, gold):
    if type(gold) is float:
        return type(answer) in (int, float) and abs(answer) < 1e6 and isclose(answer, gold, abs_tol=1e-6)
    if type(answer) is not type(gold):
        return False
    if isinstance(gold, dict):
        return answer.keys() == gold.keys() and all(matched(answer[k], v) for k, v in gold.items())
    if isinstance(gold, list):
        return len(answer) == len(gold) and all(matched(x, y) for x, y in zip(answer, gold))
    return answer == gold


def grade(row, text, events):
    answer = parse(text)
    if row['pairs']:
        result = score(answer, row['gold'])
    else:
        result = dict(correct=int(matched(answer, row['gold'])), total=1)
    calls = []
    for fn, out in events:
        item = dict(tool=fn['name'], error=out.get('error'))
        if fn['name'] == PATH:
            args = parse(fn['arguments'])
            args = args if isinstance(args, dict) else {}
            requested = args.get('path_pairs')
            item['attempt'] = requested is not None or bool(args.get('paths_only'))
            summary = out.get('pathSummary') or {}
            observed = [dict(start=p['start'], end=p['end']) for p in summary.get('paths', [])]
            if out.get('pathEvidence'):
                observed = [dict(start=p['start']['selector'], end=p['end']['selector'])
                            for p in out['pathEvidence']]
            item['exact'] = bool(row['pairs'] and not item['error'] and requested == row['pairs'] == observed)
            item['summary'] = bool(summary)
        calls.append(item)
    return dict(result, calls=calls, attempted=any(c.get('attempt') for c in calls),
                exact=any(c.get('exact') for c in calls), firstExact=bool(calls and calls[0].get('exact')))


async def preflight(rows, invoke_by_board):
    async def call(board, name, **args):
        return await invoke_by_board[board](dict(name=name, arguments=encode(args)))

    for row in rows.values():
        if not row['pairs']:
            continue
        out = await call(row['board'], PATH, path_pairs=row['pairs'], paths_only=True)
        summary = out['pathSummary']
        if summary['electricalConnectivityVerified'] is not False:
            raise ValueError('unexpected electrical claim')
        for pair, path, label in zip(row['pairs'], summary['paths'], row['gold'], strict=True):
            actual = [path[k] for k in ('status', 'reason', 'orderedIds', 'planarLengthMil', 'layerChanges',
                                        'minTraceWidthMil', 'narrowestTraceIds')]
            expected = [label[k] for k in ('status', 'reason', 'ids', 'length', 'changes', 'width', 'narrow')]
            if actual != expected or any(path[k] != pair[k] for k in pair):
                raise ValueError('path label mismatch')
    facts = {}
    facts['pins'] = {ref + '.1': (await call('fan', 'banyu_pin', ref=ref, pin='1'))['nets'][0]
                     for ref in ('C9', 'D2')}
    pads = (await call('islands', PATH, kind='pad'))['objects']
    facts['positions'] = {p['ref'] + '.1': [round(p['x']), round(p['y'])] for p in pads if p['ref'] in ('T3', 'R3')}
    facts['segment'] = await call('bypass', 'banyu_trace', identifier='b2')
    net, = (await call('weave', PATH, include_review=True))['reviewFacts']['nets']
    facts['layers'] = dict(traces=net['traceCount'], vias=net['viaCount'],
                           topMil=net['traceLengthMil']['1'], bottomMil=net['traceLengthMil']['2'])
    facts['rules'] = (await call('fan', PATH, limit=1))['savedEvidence']
    facts['inventory'] = await call('bypass', 'banyu_project_overview')
    for key, (_, _, gold) in OTHER.items():
        if any(facts[key][k] != v for k, v in gold.items()):
            raise ValueError(f'{key} label mismatch')


async def evaluate(folder, plan, rows, invokers, client=None):
    report = {}
    for key, trial in plan['trials'].items():
        row, arm = rows[trial['case']], trial['arm']
        if digest(row) != trial['task']:
            raise ValueError('task changed')
        messages = [dict(role='system', content=row['prompt']), dict(role='user', content=row['question'])]
        invoke = invokers[key] if 'opening' in plan else invokers[row['board']]
        if 'opening' in plan:
            await seed_error(messages, plan, arm, invoke)
        session = str(uuid4())
        trial_report = report[key] = {}
        for phase in ('first', 'final'):
            if phase == 'final':
                messages.append(dict(role='user', content=row['review']))
            text, events, stats = await exchange(folder, key + '-' + phase, messages, plan['tools'][arm],
                                                 invoke, client, session, seeded='opening' in plan and phase == 'first')
            result = grade(row, text, events)
            trial_report[phase] = dict(result, **stats)
            if client:
                print(key, phase, result['correct'], result['calls'], stats['tokens']['total_tokens'],
                      stats['elapsed'], flush=True)
    return report


def summarize(report):
    for arm in sorted({key.split('-')[-1] for key in report}):
        for category in ('paths', 'other'):
            trials = [r for key, r in report.items() if key.endswith('-' + arm)
                      and (key.split('-')[0] in OTHER) == (category == 'other')]
            if not trials:
                continue
            for phase in ('first', 'final'):
                group = [trial[phase] for trial in trials]
                metrics = {k: sum(row[k] for row in group)
                           for k in ('attempted', 'exact', 'firstExact', 'correct', 'total', 'requests')}
                calls = [c for row in group for c in row['calls']]
                if category == 'paths':
                    metrics['decisions'] = sum(row['decisions'] for row in group)
                metrics.update(trials=len(group), toolCalls=Counter(c['tool'] for c in calls),
                               overBudget=sum(c.get('error') == 'tool budget exhausted' for c in calls),
                               errors=sum(bool(c.get('error')) for c in calls),
                               seconds=round(sum(r['elapsed'] for r in group), 3),
                               tokens=sum(r['tokens']['total_tokens'] for r in group))
                print(arm, category, phase, encode(metrics))


async def main(args):
    rows = cases()
    async with AsyncExitStack() as stack:
        invokers, files, tools = {}, {}, None
        for board, _, _ in DESCRIPTION_ORDER:
            client, specs, files[board] = await stack.enter_async_context(bound_service(board))
            current = catalog(specs)
            if tools and current != tools:
                raise ValueError('inconsistent catalogs')
            tools = current
            invokers[board] = adapter(client, specs, files[board], feedback=args.feedback or args.recovery or args.example)
            if args.example or (args.recovery and board == 'weave'):
                invokers[board + '-specific'] = invokers[board]
                if args.example:
                    invokers[board + '-example'] = adapter(client, specs, files[board], feedback=True, example=True)
                else:
                    invokers[board + '-generic'] = adapter(client, specs, files[board])
        await preflight(rows, invokers)
        if args.feedback or args.recovery:
            rows = {'weave': rows['weave']}
            probe = await invokers['weave'](dict(name=PATH, arguments=encode(dict(paths_only=True))))
            if probe != dict(error=PAIR_HINT):
                raise ValueError('unexpected missing-pair response')
        if args.example:
            rows = {key: row for key, row in rows.items() if row['pairs']}
        if args.recovery or args.example:
            plan = recovery_plan(rows, tools, files, example=args.example)
            for key, trial in plan['trials'].items():
                await seed_error([], plan, trial['arm'], invokers[key])
        else:
            plan = manifest(rows, tools, files)
        if args.feedback:
            plan['feedback'] = PAIR_HINT
        print('plan', digest(plan), flush=True)
        if args.online:
            folder = LOCAL / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
            folder.mkdir(parents=True, exist_ok=False)
            print('run', folder.name, flush=True)
            save(folder / 'plan.json', plan)
            with online_client() as http:
                report = await evaluate(folder, plan, rows, invokers, http)
            save(folder / 'report.json', report)
        elif args.audit:
            folder = args.audit
            if digest(read(folder / 'plan.json')) != digest(plan):
                raise ValueError('plan mismatch')
            report = await evaluate(folder, plan, rows, invokers)
            if digest(read(folder / 'report.json')) != digest(report):
                raise ValueError('report mismatch')
        else:
            return
        print('report', digest(report))
        summarize(report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--feedback', action='store_true', help='Retest weave with the fixed missing-pair diagnostic')
    mode.add_argument('--recovery', action='store_true', help='Compare diagnostics after a fixed invalid first call')
    mode.add_argument('--example', action='store_true', help='Compare the specific hint with a JSON example on four boards')
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--online', action='store_true', help='Send synthetic exercises to OpenCode Go')
    action.add_argument('--audit', type=Path, help='Replay a trusted local run without model access')
    asyncio.run(main(parser.parse_args()))
