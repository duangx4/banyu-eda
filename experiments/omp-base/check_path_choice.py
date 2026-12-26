"""Paired tool selection on synthetic boards. Offline preflight by default."""
import argparse
import asyncio
from collections import Counter
from contextlib import AsyncExitStack
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
from uuid import uuid4

import httpx

from check_path_ab import MODEL, REVIEW, ROOT, SETTINGS, SYSTEM, digest, encode, parse, save, score
from path_choice_cases import exercise
from path_choice_tools import PATH, available, dispatch, service

PROMPT = SYSTEM.split('本次练习只考核')[0] + (
    '本次练习只考核题中 thresholdMil 指定的最小线宽。找到链且 width < thresholdMil 时 decision=flag，'
    '找到链且 width >= thresholdMil 时 decision=within。这不代表实际电气通过。'
    '可以自行选择是否使用工具。每阶段最多三轮工具请求、共六次调用，之后须作答。')
ORDER = [('fork', 7.5, 'base'), ('bridge', 10, 'plus'), ('fork', 10, 'plus'), ('bridge', 7.5, 'base')]
DESCRIPTION_ORDER = [('fan', 8.5, 'plus'), ('bypass', 9, 'guide'), ('islands', 9, 'guide'), ('weave', 8, 'plus')]
ROUNDS, CALLS = 3, 6
LOCAL = ROOT / 'native-replay/path-choice'
TOKEN_KEYS = ('prompt_tokens', 'completion_tokens', 'total_tokens')


def plan(files, on_demand=False, front=False, control=False, description=False):
    trials = {}
    order = DESCRIPTION_ORDER if description else ORDER
    arms = ('plus', 'guide') if description else ('base', 'plus')
    if front:
        arms = ('front',)
    if control:
        arms = ('plus',)
        order = ORDER[1:2]
    for board, threshold, first in order:
        task, gold = exercise(board, threshold)
        sequence = arms if arms[0] == first else arms[::-1]
        for arm in sequence:
            trials[f'{board}-{threshold}-{arm}'] = dict(board=board, threshold=threshold, arm=arm,
                                                        task=digest(task), gold=digest(gold))
    prompt = PROMPT
    if on_demand:
        prompt = prompt.replace('仅输出合法', '原始对象 board 可按需读取，脚本中也可直接访问。最终答复仅输出合法')
    if control:
        prompt = prompt.replace('可以自行选择是否使用工具。', '请先调用 banyu_pcb_context 一次查询全部 pairs，再根据返回值作答。')
    return dict(scriptScope='block', settings=SETTINGS, prompt=prompt, review=REVIEW, rounds=ROUNDS, calls=CALLS,
                tools={arm: available(arm, on_demand) for arm in arms}, files=files,
                trials=trials, order=list(trials))


def request(messages, tools, can_call):
    body = dict(SETTINGS, messages=messages.copy())
    if can_call and tools is not None:
        body['tools'] = tools
    return body


def fetch(client, session, body):
    from check_mcp_flash import ENDPOINT
    start = monotonic()
    response = client.post(ENDPOINT, headers={'x-opencode-session': session}, json=body)
    elapsed = round(monotonic() - start, 3)
    if response.status_code != 200:
        try:
            code = response.json()['error']['code']
        except (TypeError, KeyError, ValueError):
            code = None
        raise RuntimeError(f'HTTP {response.status_code}, code={str(code)[:64]}')
    reply = response.json()
    if reply['model'] != MODEL or len(reply['choices']) != 1:
        raise ValueError('unexpected model or completion count')
    choice, = reply['choices']
    msg = choice['message']
    assistant = dict(role='assistant', content=msg.get('content') or '')
    if msg.get('tool_calls'):
        assistant['tool_calls'] = msg['tool_calls']
    return dict(model=reply['model'], request=digest(body), elapsed=elapsed, finish=choice['finish_reason'],
                tokens={k: reply['usage'][k] for k in TOKEN_KEYS}, message=assistant)


def read(path):
    return parse(path.read_bytes())


async def exchange(folder, key, messages, tools, invoke, client, session, *, seeded=False):
    """Run or replay one bounded model turn. Scoring and tool policy belong to the experiment."""
    totals = dict.fromkeys(TOKEN_KEYS, 0)
    calls, answers = [], ''
    elapsed = 0
    # A fixed opening call uses one round and one execution in the recovery probe.
    rounds, budget = ROUNDS - int(seeded), CALLS - int(seeded)
    for i in range(rounds + 1):
        body = request(messages, tools, i < rounds and len(calls) < budget)
        path = folder / f'{key}-{i}.json'
        row = fetch(client, session, body) if client else read(path)
        if row['request'] != digest(body) or row['model'] != MODEL:
            raise ValueError('model or request mismatch')
        elapsed += row['elapsed']
        for k in totals:
            totals[k] += row['tokens'][k]
        msg = row['message']
        messages.append(msg)
        batch = msg.get('tool_calls', [])
        results = []
        for call in batch:
            start = monotonic()
            fn = call['function']
            if 'tools' not in body or len(calls) >= budget:
                out = dict(error='tool budget exhausted')
            else:
                out = await invoke(fn)
            secs = round(monotonic() - start, 3)
            results.append(dict(id=call['id'], output=out))
            if client:
                row.setdefault('toolSeconds', []).append(secs)
            calls.append((fn, out))
            messages.append(dict(role='tool', tool_call_id=call['id'], content=encode(out)))
        if client:
            row['results'] = results
            save(path, row)
        if digest(results) != digest(row['results']) or len(row.get('toolSeconds', [])) != len(batch):
            raise ValueError('tool replay mismatch')
        elapsed += sum(row.get('toolSeconds', []))
        if not batch:
            answers = msg['content']
            break
    return answers, calls, dict(finish=row['finish'], requests=i + 1, elapsed=round(elapsed, 3),
                                tokens=totals, answer=digest(answers))


async def stage(folder, key, messages, task, gold, arm, query, client, session, on_demand=False, *,
                legacy=False, sdk_tools=None):
    async def invoke(fn):
        return await dispatch(arm, fn, task, query, on_demand, legacy=legacy, sdk_tools=sdk_tools)

    tools = sdk_tools or available(arm, on_demand)
    answers, events, stats = await exchange(folder, key, messages, tools, invoke, client, session)
    calls = []
    for fn, out in events:
        item = dict(tool=fn['name'], error=out.get('error'))
        if fn['name'] == PATH and not item['error']:
            pairs = parse(fn['arguments']).get('path_pairs') or []
            item.update(count=len(pairs), exact=pairs == task['pairs'])
            if sdk_tools:
                item.update(summary=bool(out.get('pathSummary')), detail=bool(out.get('pathEvidence')))
        calls.append(item)
    result = score(parse(answers), gold)
    wrong = {r['index']: r['wrong'] for r in result.pop('rows') if r['wrong']}
    geometry = result['total'] - sum(bool(set(w) - {'decision'}) for w in wrong.values())
    return dict(result, geometry=geometry, wrong=wrong, calls=calls, **stats)


async def evaluate(folder, blueprint, queries, on_demand, client=None):
    report = {}
    for name, trial in blueprint['trials'].items():
        task, gold = exercise(trial['board'], trial['threshold'])
        if digest(task) != trial['task'] or digest(gold) != trial['gold']:
            raise ValueError('trial drift')
        question = {k: v for k, v in task.items() if not on_demand or k != 'board'}
        messages = [dict(role='system', content=blueprint['prompt']), dict(role='user', content=encode(question))]
        session = str(uuid4())
        report[name] = {}
        for phase in ('first', 'final'):
            if phase == 'final':
                messages.append(dict(role='user', content=REVIEW))
            key = f'{name}-{phase}'
            result = await stage(folder, key, messages, task, gold, trial['arm'],
                                 queries[trial['board']], client, session, on_demand,
                                 legacy='scriptScope' not in blueprint,
                                 sdk_tools=blueprint['tools'][trial['arm']] if blueprint.get('sdk') else None)
            report[name][phase] = result
            if client:
                print(key, result['correct'], result['decisions'], result['calls'],
                      result['tokens']['total_tokens'], result['elapsed'], flush=True)
    return report


def exact_path(call):
    # An SDK call can also request an object page without any path evidence.
    return (call.get('tool') == PATH and not call.get('error') and call.get('exact') is True
            and ('summary' not in call or call['summary'] or call['detail']))


def summarize(report):
    for arm in sorted({k.split('-')[-1] for k in report}):
        trials = [v for k, v in report.items() if k.endswith('-' + arm)]
        for phase in ('first', 'final'):
            rows = [trial[phase] for trial in trials]
            calls = [call for row in rows for call in row['calls']]
            stats = {k: sum(row[k] for row in rows)
                     for k in ('correct', 'geometry', 'decisions', 'total', 'falseClaims', 'missed', 'requests')}
            stats.update(invalidBatches=sum(not row['validCount'] for row in rows),
                         exactFirstTool=sum(bool(r['calls']) and exact_path(r['calls'][0]) for r in rows),
                         exactPathTrials=sum(any(map(exact_path, r['calls'])) for r in rows),
                         tools=Counter(call['tool'] for call in calls),
                         failedCalls=sum(bool(call['error']) for call in calls),
                         seconds=round(sum(row['elapsed'] for row in rows), 3),
                         tokens=sum(row['tokens']['total_tokens'] for row in rows))
            print(arm, phase, encode(stats))


def online_client():
    from check_mcp_flash import ENDPOINT, MODEL as configured, authorization
    if configured != MODEL or ENDPOINT != 'https://opencode.ai/inference/go/v1/chat/completions':
        raise RuntimeError('Expected OpenCode Go DeepSeek Flash')
    return httpx.Client(headers={'Authorization': 'Bearer ' + authorization(),
                                 'User-Agent': 'Banyu-Path-Choice/1.0'}, timeout=120, follow_redirects=False)


async def main(args):
    async with AsyncExitStack() as stack:
        queries, files, catalog = {}, {}, None
        order = DESCRIPTION_ORDER if args.description else ORDER
        for name in dict.fromkeys(row[0] for row in order):
            queries[name], files[name], tools = await stack.enter_async_context(service(name, sdk=args.sdk_description))
            if catalog and tools != catalog:
                raise ValueError('inconsistent SDK catalogs')
            catalog = tools
        blueprint = plan(files, args.on_demand, args.front, args.control, args.description)
        if catalog:
            blueprint.update(tools=catalog, sdk=True)
        if args.audit and 'scriptScope' not in read(args.audit / 'plan.json'):
            del blueprint['scriptScope']
        print('plan', digest(blueprint), flush=True)
        if args.online:
            folder = LOCAL / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
            folder.mkdir(parents=True, exist_ok=False)
            print('run', folder.name, flush=True)
            save(folder / 'plan.json', blueprint)
            with online_client() as client:
                report = await evaluate(folder, blueprint, queries, args.on_demand, client)
            save(folder / 'report.json', report)
        elif args.audit:
            folder = args.audit
            if digest(read(folder / 'plan.json')) != digest(blueprint):
                raise ValueError('plan mismatch')
            report = await evaluate(folder, blueprint, queries, args.on_demand)
            if digest(read(folder / 'report.json')) != digest(report):
                raise ValueError('report mismatch')
        else:
            return
        print('report', digest(report))
        summarize(report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--on-demand', action='store_true', help='Expose raw objects through read_board and JS')
    probe = parser.add_mutually_exclusive_group()
    probe.add_argument('--front', action='store_true', help='Probe on-demand treatment only with query listed first')
    probe.add_argument('--control', action='store_true', help='Single explicit request to check protocol, not selection')
    probe.add_argument('--description', action='store_true', help='Paired on-demand test of query descriptions')
    probe.add_argument('--sdk-description', action='store_true', help='Compare descriptions using full SDK input schema')
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--online', action='store_true')
    action.add_argument('--audit', type=Path, help='Replay a trusted local run, including its isolated JS calls')
    options = parser.parse_args()
    if options.sdk_description:
        options.description = True
    if options.front or options.control or options.description:
        options.on_demand = True
    asyncio.run(main(options))
