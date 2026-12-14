"""Check two read-only model runs and a separate native J2 fixture, without a network or editor."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_x1 import ALIASES, check
from j2_review import EDITOR, FIXTURE, HERE, base, digest, evaluate, inputs, read_json, run_path, timing
from verify_native import bom, gerber, netlist_pins

CASES = read_json(HERE / 'j2_cases.json')


def check_fixture(case, preview, accepted):
    expected = [dict(pad=m['pad'], expected=m['board'], schematic=m['harness'], pcb=m['harness'])
                for m in preview['polarityMismatches']]
    check(case['accepted'] is accepted and case['clearance'] == preview['clearance']
          and case['polarityMismatches'] == expected, '工况判定、间距或逐针极性报告不符')


def inspect(folder, model=None):
    ready = run_path(folder / 'ready')
    folder = ready.parent
    data = read_json(folder / 'result.json')
    check([t['which'] for t in data['results']] == list(CASES), 'J2 工况数量或顺序不符')
    if model:
        check((data['profile'], data['task'], data['source']) == ('gpt', 'j2', 'j2-archive'), '模型配置不匹配')
    else:
        check(data['provider'] == 'mock' and Path(data['run']).resolve() == folder, '需要独立测试确认')
    rows = []
    for t in data['results']:
        name = t['which']
        request, args, status = CASES[name]
        expected = evaluate(request, args)
        calls = [{'args': args, 'result': {'status': 'queued'}}] if args else []
        check(t['request'] == request and t['calls'] == calls and t['status'] == status == expected['status']
              and t['answer'] == expected['answer'] and t.get('localEvidence') == expected.get('preview'), '预检结果不一致')
        if name == 'ready':
            review = read_json(ready / 'review.json')
            token = review.pop('sha256')
            check(Path(t['directory']).resolve() == ready and review['task'] == 'j2' and review['args'] == args
                  and review['directory'] == f'{folder.name}/ready' and review['request'] == request
                  and token == digest(review) == t['reviewSha256'] and review['plan'] == expected['preview']
                  and review['inputs'] == inputs() and review['editorVersion'] == EDITOR, '基准或确认记录不符')
        else:
            check(not (folder / name).exists() and not {'directory', 'reviewSha256'}.intersection(t), '异常工况生成了方案')
        if model:
            rnd, = t['rounds']
            check(t['passed'] is True and 'error' not in t and t['modelRequested'] == model == rnd['modelReturned']
                  and rnd['httpStatus'] == 200 and rnd['status'] == 'completed' and rnd['tools'] == ['banyu_preview_j2']
                  and 'resultReturned' not in rnd and 'invalidToolArguments' not in rnd and rnd.get('reviewArgs') == args
                  and (args or t.get('clarification')), '模型返回或调用参数不匹配')
            usage = {k: rnd[k] for k in ('inputTokens', 'outputTokens')}
            check(all(type(v) is int and v > 0 for v in usage.values()), '缺少用量')
            rows.append(dict(case=name, status=status, calls=len(calls), **usage))
    versions = data['omp'], data['bun']
    if model:
        check(not any((ready / f).exists() for f in ('decision.json', 'revision', 'result.json')), '模型方案已被执行')
        return versions, dict(model=model, cases=rows)

    decision = read_json(ready / 'decision.json')
    result = read_json(ready / 'result.json')
    revision = ready / 'revision'
    native = read_json(revision / 'result.json')
    fixtures = folder / 'fixtures'
    actual = read_json(fixtures / 'result.json')
    check(decision['approved'] is True and decision['source'] == 'fixture' and decision['reviewSha256'] == token
          and decision['runId'] == review['runId'] and all(result[k] == v for k, v in decision.items())
          and result['passed'] and result['stage'] == 'verified' and result['physicalApproval'] is False
          and result['clearance'] == review['plan']['clearance']
          and result['revisionSha256'] == timing.file_hashes(revision) and result['baselineUnchanged']
          and native['baselineUnchanged'] and native['baselineSha256'] == base.baseline_hashes()
          and native['passed'] and native['bridgeVersion'] == EDITOR and native['ercCount'] == native['drc']['totalCount'] == 0
          and native['placementAndBoardGeometryUnchanged'] and native['j2PadsAndAssemblyOutlineVerified']
          and gerber(revision / 'Gerber.zip')['zipCrcPassed'], '副本或验收记录发生变化')
    plan = review['plan']
    part = bom(revision / 'BOM.csv')[1]['J2']
    check(part['mpn'] == plan['mpn'] and part['footprint'] == plan['footprint'], 'J2 物料不匹配')
    sessions = native['sessions'] + actual['sessions']
    check(len(sessions) == len({s['sessionId'] for s in sessions if s['closed']}) == 4, '编辑器会话不独立或未关闭')
    check(actual['passed'] and read_json(fixtures / 'fixture.json') == read_json(FIXTURE), '测试约束变更')
    for name, trace in zip(('positive', 'reversed-polarity', 'enclosure-interference'), data['results'][:3], strict=True):
        local = trace['localEvidence']
        case = actual[name]
        check(case == read_json(fixtures / name / 'result.json'), '工况单独记录与汇总不符')
        check_fixture(case, local, name == 'positive')
        for filename, pcb in [('netlist.json', False), ('pcb-netlist.json', True)]:
            pins = netlist_pins(revision / filename, pcb)
            check(len(pins) == 60 and pins == netlist_pins(base.BASELINE.parent / filename, pcb)
                  and netlist_pins(fixtures / name / filename, pcb) == pins | local['harness'], '逐针复算不一致')
    return versions, dict(editor=EDITOR, source='fixture', sessionsClosed=len(sessions), pinsPerNetlist=60,
                          erc=native['ercCount'], strictDrc=native['drc']['totalCount'], mpn=part['mpn'],
                          revisionReportSha256=sha256((revision / 'result.json').read_bytes()).hexdigest(),
                          positiveGapMm=actual['positive']['clearance']['signedGapMm'],
                          reversedPads=[m['pad'] for m in actual['reversed-polarity']['polarityMismatches']],
                          intrusionMm=actual['enclosure-interference']['clearance']['intrusionMm'],
                          baselineUnchanged=True, physicalApproval=False)


def compare(astra, sol, fixture):
    runs = [inspect(folder, ALIASES['gpt'][name]) for name, folder in [('astra', astra), ('sol', sol)]]
    versions, native = inspect(fixture)
    check(all(v == versions for v, _ in runs), '模型与本机版本不一致')
    return dict(scope='j2-model-previews-and-separate-native-fixtures', omp=versions[0], bun=versions[1],
                models=[row for _, row in runs], native=native)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('astra', 'sol', 'fixture'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    summary = json.dumps(compare(args.astra, args.sol, args.fixture), indent=2, ensure_ascii=False, allow_nan=False)
    if args.output:
        with args.output.open('x', encoding='utf-8', newline='\n') as stream:
            stream.write(summary + '\n')
    print(summary)
