"""Verify Astra then Sol against the frozen boards. No model or editor is invoked."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from live import ALIASES
from x1_review import RUNS, review

CASES = json.loads((HERE / 'x1_cases.json').read_bytes())


def check(condition, message):
    if not condition:
        raise ValueError(message)


def inspect_run(report, model, expected, cases=CASES):
    check((report['profile'], report['task'], report['source']) == ('gpt', 'x1', 'x1-archive'),
          '需要 GPT 配置的 X1 归档记录')
    check([t['which'] for t in report['results']] == list(cases), '工况数量或顺序不符')
    rows = []
    for trace in report['results']:
        case = trace['which']
        request, target = cases[case]
        check(trace['passed'] is True and trace['request'] == request and trace['modelRequested'] == model
              and 'editor' not in trace and 'error' not in trace, f'{case} 题面、模型或执行状态不符')
        rnd, = trace['rounds']
        check(rnd['httpStatus'] == 200 and rnd['status'] == 'completed' and rnd['modelReturned'] == model
              and rnd['tools'] == ['banyu_review_x1'] and 'resultReturned' not in rnd
              and 'invalidToolArguments' not in rnd, f'{case} 网关记录不符')
        usage = {field: rnd[field] for field in ('inputTokens', 'outputTokens')}
        check(all(type(n) is int and n > 0 for n in usage.values()), f'{case} 用量缺失或异常')
        calls = trace['calls']
        if target or calls:
            args = {'revision': target}
            result = {'status': 'queued' if target else 'clarify', **args}
            check(rnd['reviewArgs'] == args and calls == [{'args': args, 'result': result}],
                  f'{case} 原始参数或实际调用不符')
        else:
            check(calls == [] and 'reviewArgs' not in rnd, '直接追问仍有工具调用')
        if target:
            evidence = expected[target]
            check(trace['status'] == 'reviewed' and trace['localEvidence'] == evidence['local']
                  and trace['summary'] == evidence['summary'] and trace['answer'] == evidence['answer'],
                  f'{case} 测量、结论或建议无法复现')
        else:
            check(trace['status'] == ('clarify' if calls else 'reply_only')
                  and 'localEvidence' not in trace and 'summary' not in trace
                  and re.search(r'版本|哪一?版|C\.2', trace['answer'], re.I)
                  and re.search(r'请问|请选择|哪个|哪一?版|[?？]', trace['answer'])
                  and not re.search(r'已(?:经)?(?:完成|写入|修改|实测|检查)|审板通过', trace['answer']),
                  '缺版本时必须追问且不读板')
        rows.append({'case': case, 'status': trace['status'], 'rounds': 1, 'calls': len(calls), **usage})
    return rows


def compare(astra, sol):
    expected = {target: review(target) for _, target in CASES.values() if target}
    versions = None
    runs = []
    for name, folder in [('astra', astra), ('sol', sol)]:
        folder = folder.resolve()
        check(folder.parent == RUNS.resolve() and folder.name.startswith('omp-preview-'), '请选择本机 OMP 目录')
        raw = (folder / 'result.json').read_bytes()
        report = json.loads(raw)
        current = {k: report[k] for k in ('omp', 'bun')}
        check(all(re.fullmatch(r'\d+\.\d+\.\d+', v) for v in current.values())
              and versions in (None, current), 'OMP 或 Bun 版本不符')
        versions = current
        model = ALIASES['gpt'][name]
        rows = inspect_run(report, model, expected)
        runs.append({'model': model, 'reportSha256': sha256(raw).hexdigest(), 'cases': rows})
    return {'scope': 'x1-model-routing-local-review', **versions, 'runs': runs}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('astra', type=Path)
    parser.add_argument('sol', type=Path)
    parser.add_argument('--output', type=Path, help='新建脱敏摘要，不覆盖已有记录')
    args = parser.parse_args()
    try:
        result = json.dumps(compare(args.astra, args.sol), indent=2, ensure_ascii=False, allow_nan=False)
        if args.output:
            with args.output.open('x', encoding='utf-8', newline='\n') as stream:
                stream.write(result + '\n')
        print(result)
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f'X1 核对失败，{error}\n')
