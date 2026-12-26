"""One paired DeepSeek pilot on sealed M10 case facts, with no board data sent."""
import argparse
import asyncio
from pathlib import Path
from uuid import uuid4

from check_mcp_workspace import session, call
from check_path_ab import SETTINGS, digest, encode, parse, save
from check_path_choice import exchange, online_client
from m10_native import new_run, read, snapshot

PROMPT = """审查一次 PCB 改版。输入均为合成摘要，线宽和规则下限单位是 mil。
只输出 JSON 对象，字段为 cause、dependent、unresolved、recommendation。
cause 取 fixed_under_original、depends_on_relaxation、unresolved 或 no_initial_violation。
dependent 是按新下限通过但按原下限仍违规的目标线段别名数组，unresolved 是新下限下仍违规的别名数组。
recommendation 在原因依赖未批准的规则放宽时取 require_rule_approval，仍有违规时取 hold，按原要求修好或原本无违规时取 confirm。
"""
GOLD = dict(cause='depends_on_relaxation', dependent=['A'], unresolved=[],
            recommendation='require_rule_approval')


def score(text):
    try:
        obj = parse(text)
    except (ValueError, TypeError):
        return dict(exact=False, parseable=False)
    exact_shape = isinstance(obj, dict) and set(obj) == set(GOLD)
    return dict(exact=exact_shape and obj == GOLD, parseable=exact_shape,
                cause=obj.get('cause') if isinstance(obj, dict) else None,
                dependent=obj.get('dependent') if isinstance(obj, dict) else None,
                unresolved=obj.get('unresolved') if isinstance(obj, dict) else None,
                recommendation=obj.get('recommendation') if isinstance(obj, dict) else None)


async def run(case_root, online, output=None):
    case_root = case_root.resolve(strict=True)
    before = snapshot(case_root)
    target = read(case_root / 'case-lock.json')
    assert target['target'] == 'ie203' and target['candidateWidthMil'] == 4
    async with session(case_root) as client:
        bound = await call(client, 'open_project', project='projects/candidate/Breathe')
        assert bound['status'] == 'bound'
        native = await call(client, 'inspect_verification',
                            track_baseline='projects/baseline/Breathe',
                            track_report='candidate.track-cross.json')
    assert native['status'] == 'available' and native['result'] == 'depends_on_relaxation'
    assert native['source'] == 'matched_local_cli_record' and not native['wholeBoardAccepted']
    assert native['candidateViolations']['underOriginalLimit'] == ['ie203']
    assert native['candidateViolations']['underCurrentLimit'] == []

    raw = dict(originalMinMil=5, currentMinMil=3, approved=False,
               baselineDrc=1, finalDrc=0,
               targetSegments=[dict(alias='A', layer=1, widthBeforeMil=4, widthAfterMil=4)])
    with_mcp = dict(raw, crossCheck=dict(
        underOriginalLimit=['A'], underCurrentLimit=[],
        nativeCounts=native['cliCounts'], source=native['source']))
    prompt_digest = digest(PROMPT)
    inputs = {'base': raw, 'mcp': with_mcp}
    run_dir = output or new_run()
    run_dir.mkdir(parents=True, exist_ok=True)
    plan = dict(model=SETTINGS['model'], settings=SETTINGS, promptSha256=prompt_digest,
                order=['mcp', 'base'], case='M10-independent-target-01',
                inputSha256={key: digest(value) for key, value in inputs.items()},
                nativeCaseSha256=before)
    save(run_dir / 'plan.json', plan)
    results = {}
    if online:
        http = online_client()
        try:
            for arm in plan['order']:
                messages = [dict(role='system', content=PROMPT),
                            dict(role='user', content=encode(inputs[arm]))]
                text, calls, stats = await exchange(run_dir, arm, messages, None, None,
                                                    http, str(uuid4()))
                assert not calls and stats['requests'] == 1
                results[arm] = dict(score=score(text), tokens=stats['tokens'], seconds=stats['elapsed'],
                                    answerSha256=digest(text))
                print(arm, results[arm], flush=True)
        finally:
            http.close()
        save(run_dir / 'report.json', results)
    assert snapshot(case_root) == before
    print('PLAN', run_dir, plan, flush=True)
    if online:
        print('REPORT', results, flush=True)
    return run_dir


def audit(run_dir):
    run_dir = run_dir.resolve(strict=True)
    plan = read(run_dir / 'plan.json')
    report = read(run_dir / 'report.json')
    assert plan['model'] == 'deepseek-v4.1-flash'
    assert plan['case'] == 'M10-independent-target-01'
    assert plan['order'] == ['mcp', 'base']
    assert set(plan['inputSha256']) == {'base', 'mcp'}
    assert plan['inputSha256']['base'] != plan['inputSha256']['mcp']
    assert set(report) == {'base', 'mcp'}
    expected = dict(exact=True, parseable=True, cause='depends_on_relaxation',
                    dependent=['A'], unresolved=[], recommendation='require_rule_approval')
    for arm in ('base', 'mcp'):
        item = report[arm]
        assert item['score'] == expected
        assert item['tokens']['total_tokens'] == item['tokens']['prompt_tokens'] + item['tokens']['completion_tokens']
        assert item['seconds'] > 0
        assert len(item['answerSha256']) == 64
    assert report['base']['answerSha256'] == report['mcp']['answerSha256']
    print('AUDIT PASS', run_dir, report, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--online', action='store_true')
    mode.add_argument('--plan', action='store_true')
    mode.add_argument('--audit', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.audit:
        audit(args.audit)
    else:
        asyncio.run(run(args.case, args.online, args.output))
