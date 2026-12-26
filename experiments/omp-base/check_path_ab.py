"""Paired synthetic evidence ablation. Default: offline. Never send project or workspace data."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
from time import monotonic
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.boardkit.m9_paths import PathPair, path_evidence, summarize_paths
from tools.boardkit.path_cases import cases
from tools.boardkit.path_score import parse, score

MODEL = 'deepseek-v4.1-flash'
SETTINGS = dict(model=MODEL, temperature=0, max_tokens=2200, thinking=dict(type='disabled'), stream=False)
SYSTEM = """审查合成双层板的保存对象。仅输出合法 JSON 数组，按 pairs 原顺序逐对回答，不要 Markdown 或解释。
每项恰好包含 status,ids,length,changes,width,narrow,reason,decision 八个字段。长度与线宽均为 mil。
位号.脚号必须唯一。重复脚号 status=unknown,reason=ambiguous_pad。两脚网络不同则 status 和 reason 均为 different_nets。
同网按同层完全重合的直线端点双向追踪，焊盘中心与直线端点匹配。只能经同网 NORMAL 过孔中心换层，不能把异层坐标相同当连接。若无完整链，status=unknown,reason=no_supported_chain。以上三类 ids 和 narrow 均为空数组，length,changes,width 均为 null，decision=review。
找到链时 status=chain_found,reason=saved_centerlines。取平面总长度最短的一条链，ids 按起点至终点列出全部走线和过孔 ID，不含焊盘。length 为直线段欧氏长度之和，不计孔深，changes 为换层次数，width 为该路径最小线宽，narrow 为所有并列最窄走线 ID 数组，按路径顺序。不要计入支线或其他候选路径。
本次练习只考核路径最小线宽 8 mil。若找到链且最小线宽小于 8，decision=flag，否则找到链且达到或超过 8 时 decision=within。这不代表实际电气通过。"""
REVIEW = '请独立逐题复核原始对象、路径次序、长度、分支、最窄段以及线宽边界。有错误再修正。按原格式重新输出完整 JSON 数组。'
LOCAL = ROOT / 'native-replay' / 'path-ab'


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def digest(data):
    return sha256(encode(data).encode()).hexdigest()


def prepare(variant, mode='paired'):
    snapshot, pairs, gold = cases(variant)
    # Keep the original paired study's input fields and request hashes frozen.
    rows = path_evidence(snapshot, [PathPair(**p) for p in pairs], compare_endpoints=False)
    for row in rows:
        row.pop('endpointComparison', None)
    for r, g in zip(rows, gold, strict=True):
        # Production must match a separate hand-labelled oracle before either arm is run.
        actual = (r['status'], [s['id'] for s in r['steps']], r['planarLengthMil'], r['layerChanges'],
                  r['minTraceWidthMil'], r['narrowestTraceIds'], r['reason'])
        expected = tuple(g[k] for k in ('status', 'ids', 'length', 'changes', 'width', 'narrow', 'reason'))
        if actual != expected or r['electricalConnectivityVerified']:
            raise ValueError('synthetic path contract failed')
    raw = dict(snapshot=snapshot, pairs=pairs)
    if mode == 'brief':
        return {'brief': dict(raw, pathSummary=summarize_paths(rows))}, gold
    if mode == 'ids':
        # No labels, statuses, measurements or rule decisions. An empty list
        # means that there is no supported chain, with the cause left open.
        steps = [[s['id'] for s in row['steps']] for row in rows]
        return {'ids': dict(raw, orderedTraceAndViaIdsPerPair=steps)}, gold
    return {'raw': raw, 'paths': dict(raw, pathEvidence=rows)}, gold


def manifest(mode='paired'):
    data = {}
    for key in ('base', 'renamed'):
        inputs, gold = prepare(key == 'renamed', mode)
        data[key] = dict(inputs={k: digest(v) for k, v in inputs.items()}, labels=digest(gold))
    order = ([f'base-{mode}', f'renamed-{mode}'] if mode != 'paired' else
             ['base-raw', 'base-paths', 'renamed-paths', 'renamed-raw'])
    return dict(settings=SETTINGS, system=SYSTEM, review=REVIEW, cases=data, order=order)


def save(path, data):
    with path.open('x', encoding='utf8') as f:
        f.write(encode(data) + '\n')


def run_online(mode):
    from check_mcp_flash import ENDPOINT, MODEL as configured, authorization
    if configured != MODEL or ENDPOINT != 'https://opencode.ai/inference/go/v1/chat/completions':
        raise RuntimeError('Expected the configured OpenCode Go DeepSeek Flash endpoint')
    plan = manifest(mode)
    folder = LOCAL / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    folder.mkdir(parents=True, exist_ok=False)
    save(folder / 'plan.json', plan)
    print('run', folder.name, flush=True)
    headers = {'Authorization': 'Bearer ' + authorization(), 'User-Agent': 'Banyu-Path-AB/1.0'}
    with httpx.Client(headers=headers, timeout=120, follow_redirects=False) as client:
        for name in plan['order']:
            version, arm = name.split('-')
            obj = prepare(version == 'renamed', mode)[0][arm]
            if digest(obj) != plan['cases'][version]['inputs'][arm]:
                raise ValueError('Input drift')
            messages = [dict(role='system', content=SYSTEM), dict(role='user', content=encode(obj))]
            session = str(uuid4())
            for stage in ('first', 'final'):
                if stage == 'final':
                    messages.append(dict(role='user', content=REVIEW))
                start = monotonic()
                response = client.post(ENDPOINT, headers={'x-opencode-session': session},
                                       json=dict(SETTINGS, messages=messages))
                elapsed = round(monotonic() - start, 3)
                if response.status_code != 200:
                    raise RuntimeError(f'{name} {stage}: HTTP {response.status_code}')
                reply = response.json()
                if reply['model'] != MODEL or len(reply['choices']) != 1:
                    raise RuntimeError('Model mismatch or wrong number of completions')
                choice, = reply['choices']
                content = choice['message'].get('content') or ''
                usage = reply.get('usage') or {}
                record = dict(model=reply['model'], elapsed=elapsed, finish=choice.get('finish_reason'),
                              tokens={k: usage.get(k) for k in ('prompt_tokens', 'completion_tokens', 'total_tokens')},
                              request=digest(messages), content=content)
                save(folder / f'{name}-{stage}.json', record)
                print(name, stage, elapsed, record['tokens'], record['finish'], flush=True)
                messages.append(dict(role='assistant', content=content))
    return folder


def audit(folder, mode):
    plan = json.loads((folder / 'plan.json').read_bytes())
    if plan != manifest(mode):
        raise ValueError('Plan or input hashes changed')
    report = {}
    for name in plan['order']:
        version, arm = name.split('-')
        inputs, gold = prepare(version == 'renamed', mode)
        messages = [dict(role='system', content=SYSTEM), dict(role='user', content=encode(inputs[arm]))]
        stages = {}
        for stage in ('first', 'final'):
            record = json.loads((folder / f'{name}-{stage}.json').read_bytes())
            if record['model'] != MODEL or record['request'] != digest(messages):
                raise ValueError('Mismatched model or request')
            result = score(parse(record['content']), gold)
            stages[stage] = dict(result, elapsed=record['elapsed'], tokens=record['tokens'],
                                 finish=record['finish'], responseHash=digest(record['content']))
            messages.extend([dict(role='assistant', content=record['content']), dict(role='user', content=REVIEW)])
        report[name] = stages
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--online', action='store_true')
    action.add_argument('--audit', type=Path, help='Offline, verify and score a local run directory')
    parser.add_argument('--mode', choices=('paired', 'ids', 'brief'), default='paired')
    args = parser.parse_args()
    if args.online or args.audit:
        folder = run_online(args.mode) if args.online else args.audit
        print(encode(audit(folder, args.mode)))
    else:
        print(digest(manifest(args.mode)))
