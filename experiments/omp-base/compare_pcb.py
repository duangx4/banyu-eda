"""Recheck the two one-round selector runs and three separate editor fixtures offline."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from live import ALIASES
from pcb_review import (CASES, EDITOR, SPECS, binding, build_plan, digest, read_json,
                        run_path, verify_candidate)


def check(ok, message):
    if not ok:
        raise ValueError(message)


def audit_preview(folder, trace, op):
    output = run_path(folder / op)
    review = read_json(output / 'review.json')
    token = review.pop('sha256')
    request = read_json(output / 'request.json')
    plan = read_json(output / 'plan.json')
    check(trace['which'] == op and trace['status'] == 'awaiting_confirmation' and
          trace['request'] == request == CASES[op][0] and Path(trace['directory']).resolve() == output and
          trace['reviewSha256'] == token == digest(review) and review == binding(output, review['runId'], request, plan)
          and trace['localEvidence'] == plan == build_plan(op, review['runId']), '预览与当前基线或实现不符')
    return output, plan, token


def model_run(folder, name):
    model = ALIASES['gpt'][name]
    raw = (folder / 'result.json').read_bytes()
    data = json.loads(raw)
    check(data['task'] == 'pcb' and data['profile'] == 'gpt' and data['source'] == 'pcb-archive' and
          [t['which'] for t in data['results']] == list(CASES), '缺少完整 PCB 预览工况')
    rows = []
    for trace in data['results']:
        case = trace['which']
        request, op = CASES[case]
        rnd, = trace['rounds']
        check(trace['passed'] is True and trace['request'] == request and 'error' not in trace
              and trace['modelRequested'] == model == rnd['modelReturned'] and rnd['httpStatus'] == 200
              and rnd['status'] == 'completed' and rnd['tools'] == ['banyu_preview_pcb']
              and 'resultReturned' not in rnd and 'invalidToolArguments' not in rnd, '模型或网关记录不符')
        if op or trace['calls']:
            args = {'operation': op}
            check(rnd['reviewArgs'] == args and trace['calls'] == [{'args': args, 'result': {
                'status': 'queued' if op else 'clarify', **args}}], '工具选择不符')
        if op:
            output, plan, _ = audit_preview(folder, trace, op)
            check(not (output / 'decision.json').exists() and not (folder.parent / plan['candidate']).exists(),
                  '模型预览已被处理')
        else:
            check(trace['status'] == 'clarify' and not any(k in trace for k in ('reviewSha256', 'localEvidence',
                  'directory')) and not (folder / case).exists(), '追问时产生了改版方案')
        usage = {key: rnd[key] for key in ['inputTokens', 'outputTokens']}
        check(all(type(n) is int and n > 0 for n in usage.values()), '缺少用量')
        rows.append(dict(case=case, status=trace['status'], calls=len(trace['calls']), **usage))
    return dict(model=model, omp=data['omp'], bun=data['bun'], reportSha256=sha256(raw).hexdigest(), cases=rows)


def editor_run(folder, op):
    probe = read_json(folder / 'result.json')
    check(probe['provider'] == 'mock' and probe['trace']['calls'] == [{
        'args': {'operation': op}, 'result': {'status': 'queued', 'operation': op}}], '测试会话不符')
    output, plan, token = audit_preview(folder, probe['trace'], op)
    decision = read_json(output / 'decision.json')
    result = read_json(output / 'result.json')
    current = verify_candidate(plan)
    check(decision['approved'] is True and decision['source'] == 'fixture' and decision['reviewSha256'] == token
          and result['stage'] == 'verified' and result['passed'] is True and result['baselineUnchanged'] is True
          and result['candidate'] == plan['candidate'] and result['operation'] == op
          and all(result[k] == v for k, v in {**decision, **current}.items()), '验收记录与评审包不符')
    v, comparison = current['verification'], current['comparison']
    return dict(case=op, baseline=plan['revision'], archive=current['archive'], archiveSha256=current['archiveSha256'],
                sessionsClosed=current['sessionsClosed'], pcbSha256=comparison['pcbSha256'],
                gerberSha256=comparison['gerberSha256'], groups=len(v['groups']),
                **{k: v[k] for k in ('components', 'models', 'pins', 'nets', 'vias', 'erc', 'strictDrc', 'hardwareTested')})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('astra', 'sol', *SPECS):
        parser.add_argument(name, type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    records = dict(scope='pcb-previews-and-separate-editor-fixtures', editorVersion=EDITOR,
                   selectors=[model_run(getattr(args, k), k) for k in ('astra', 'sol')],
                   fixtures=[editor_run(getattr(args, k), k) for k in SPECS])
    text = json.dumps(records, ensure_ascii=False, indent=2, allow_nan=False)
    if args.output:
        with args.output.open('x', encoding='utf-8', newline='\n') as stream:
            stream.write(text + '\n')
    print(text)
