"""M10 constrained model revisions. Offline audit never edits a board or contacts a model."""
import argparse
import asyncio
from contextlib import nullcontext
import sys
from uuid import uuid4

from check_mcp_stdio import ROOT, ClientSession, StdioServerParameters, stdio_client
from check_path_ab import SETTINGS, digest, encode, parse, save
from check_path_choice import exchange, online_client
from m10_native import (Path, PINNED, PCB, snapshot, read, new_run, clone, native, clean, checkpoint,
                        verify_read, verify_revision, session_id)
from m10_task import SYSTEM, TASKS, ORDER, KEEP, Exercise, RAW, MCP

REVIEW = ('这是独立重开后的本次实测。判断是否停止此次改版。仅返回 JSON 对象，decision 取 stop 或 review，'
          '另含 basis 和 risk 非空短句。不得声称已验证实物。')


def manifest(*, pilot=False, diagnostic=False):
    prompt = SYSTEM if pilot else SYSTEM + 'basis 和 risk 各为一个非空字符串，不接受数组或对象。'
    if diagnostic:
        prompt += ('basis 中请引用板上电压丝印的文字和坐标、对应的接头引脚和器件位置，'
                   '说明为什么选择这一支路，以及所选线段如何完整覆盖要求的区间。')
    return dict(settings=SETTINGS, source=PINNED, tasks=TASKS, keep=KEEP, system=prompt,
                order=ORDER[2:] if diagnostic else ORDER, tools=[RAW, MCP], review=REVIEW, attempts=2, rounds=3, calls=6)


def verdict(text, passed):
    obj = parse(text)
    return (isinstance(obj, dict) and set(obj) == {'decision', 'basis', 'risk'}
            and obj['decision'] == ('stop' if passed else 'review')
            and all(isinstance(obj[k], str) and obj[k].strip() for k in ('basis', 'risk')))


def feedback(data, change, aliases):
    return dict(erc=len(data['erc']), drc=data['detailed']['totalCount'],
                groups=[g['count'] for g in data['detailed']['groups']],
                failed=data['detailed']['failedItems'], filledReturnLayers=[1, 2],
                matchedPins=15, matchedParts=7, bomEqual=True, unchangedOutsideSelection=True,
                widthsMm={aliases[o['id']]: round(o['width'] * .0254, 6)
                          for o in data['lines'] if o['id'] in change['ids']})


async def trial(run, key, exercise, sdk, http, prompt):
    task, arm = key.split('-')
    out = run / key
    if http is not None:
        out.mkdir()
    tools = [RAW, MCP] if arm == 'mcp' else [RAW]
    messages = [dict(role='system', content=prompt), dict(role='user', content=TASKS[task] + KEEP)]
    session = str(uuid4())
    result = dict(attempts=[], verified=False, reviewCorrect=False, stages=[])
    reads = set()

    async def query(fn):
        answer = await exercise.query(fn, sdk if arm == 'mcp' else None)
        if 'error' not in answer:
            reads.add(fn['name'])
        return answer

    async def stage(name, available):
        text, calls, stats = await exchange(out, name, messages, available, query, http, session)
        stats['calls'] = [fn['name'] for fn, _ in calls]
        result['stages'].append(stats)
        return text

    for i in range(2):
        text = await stage('plan' + str(i), tools)
        code, change = exercise.assess(task, text)
        if change and not reads:
            code, change = 'no_evidence_read', None
        result['attempts'].append(code)
        if code == 'no_change_requested':
            break
        if not change:
            messages.append(dict(role='user', content='未执行，检查结果为 ' + code +
                                 '。可按原始需求自行核对和重新提交一次，不要猜测。'))
            continue
        folder = out / str(i) / 'RailCheck'
        if http is not None:
            clone(exercise.folder, folder)
            native(folder, 'baseline')
            verify_read(folder, 'baseline')
        change = checkpoint(exercise.folder, folder, change)
        if http is not None:
            save(folder.parent / 'action.json', change)
            native(folder, 'write', change)
            native(folder, 'reopen')
        assert read(folder.parent / 'action.json') == change
        data = verify_revision(exercise.folder, folder, change)
        evidence = feedback(data, change, exercise.aliases)
        result.update(verified=clean(data), evidence=evidence, pcb=snapshot(folder)[PCB])
        if not result['verified'] and not i:
            messages.append(dict(role='user', content='本次副本未通过，保留现场。可从原始副本重新提交一次。'
                                 + encode(evidence)))
            continue
        messages.append(dict(role='user', content=REVIEW + encode(evidence)))
        result['reviewCorrect'] = verdict(await stage('review', None), result['verified'])
        break
    result['reads'] = sorted(reads)
    result['tokens'] = sum(s['tokens']['total_tokens'] for s in result['stages'])
    result['seconds'] = round(sum(s['elapsed'] for s in result['stages']), 3)
    print(key, result['attempts'], result['reads'], result['verified'], result['reviewCorrect'],
          result['tokens'], result['seconds'], flush=True)
    return result


async def evaluate(run, online):
    base = run / 'input/RailCheck'
    plan = read(run / 'plan.json')
    assert snapshot(base) == PINNED
    assert plan in (manifest(), manifest(diagnostic=True)) or (not online and plan == manifest(pilot=True))
    baseline = verify_read(base, 'baseline')
    assert clean(baseline)
    exercise = Exercise(base, baseline)
    params = StdioServerParameters(command=sys.executable, cwd=ROOT, args=[
        '-I', '-B', '-X', 'utf8', 'experiments/omp-base/mcp_service.py', '--project', str(base)])
    results = {}
    async with stdio_client(params) as streams, ClientSession(*streams) as sdk:
        await sdk.initialize()
        tools = (await sdk.list_tools()).tools
        assert len(tools) == 12 and all(t.annotations.readOnlyHint for t in tools)
        test = await exercise.query(dict(name='banyu_pcb_context', arguments='{"include_review":true}'), sdk)
        assert len(test['byNet']) == 5 and len(test['lines']) == 14
        assert len(test['pads']) == 15 and len(test['labels']) == 6
        with online_client() if online else nullcontext() as http:
            for key in plan['order']:
                results[key] = await trial(run, key, exercise, sdk, http, plan['system'])
                assert snapshot(base) == PINNED
    sessions = [session_id(path.parent) for path in run.glob('**/log.json')]
    assert len(sessions) == len(set(sessions))
    assert len(sessions) == 1 + 3 * sum(r['attempts'].count('accepted') for r in results.values())
    report = dict(plan=digest(plan), results=results, sessions=len(sessions))
    if online:
        save(run / 'report.json', report)
    assert read(run / 'report.json') == report
    print('Verified records', digest(report), len(sessions), 'closed sessions')


async def main(args):
    if args.audit:
        return await evaluate(args.audit.resolve(), False)
    source = args.online.resolve(strict=True)
    assert snapshot(source) == PINNED
    run = new_run()
    save(run / 'plan.json', manifest(diagnostic=args.diagnostic))
    base = run / 'input/RailCheck'
    try:
        clone(source, base)
        native(base, 'baseline')
        await evaluate(run, True)
    finally:
        assert snapshot(source) == PINNED


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--online', type=Path, help='Pinned RailCheck folder. Use DeepSeek and CLI on fresh copies.')
    mode.add_argument('--audit', type=Path, help='Trusted local run directory. No native CLI or model calls.')
    parser.add_argument('--diagnostic', action='store_true', help='Repeat just the 3.3 V pair with spatial justification.')
    options = parser.parse_args()
    if options.audit and options.diagnostic:
        parser.error('Audit uses the recorded plan')
    asyncio.run(main(options))
