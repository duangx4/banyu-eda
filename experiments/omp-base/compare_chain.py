"""Replay completed model-selected PCB tasks, from the final directory back to a pinned input."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_x1 import ALIASES, check, inspect_run
from pcb_review import (B05, EDITOR, REFINEMENTS, RUNS, digest, read_json, rereview,
                        timing, verified_history)


def selection(folder, plan, result):
    record = read_json(folder.parent / 'result.json')
    op = plan['operation']
    check(record['task'] == 'pcb' and record['source'] == 'pcb-archive', '需要真实 PCB 模型记录')
    trace, = [t for t in record['results'] if t['which'] == folder.name]
    rnd, = trace['rounds']
    args = {'operation': op}
    check(trace['passed'] is True and 'error' not in trace and trace['status'] == 'awaiting_confirmation' and
          trace['request'] == read_json(folder / 'request.json') and trace['localEvidence'] == plan and
          trace['reviewSha256'] == result['reviewSha256'] and Path(trace['directory']).resolve() == folder and
          trace['modelRequested'] == rnd['modelReturned'] and rnd['httpStatus'] == 200 and
          rnd['status'] == 'completed' and rnd['tools'] == ['banyu_preview_pcb'] and
          'resultReturned' not in rnd and 'invalidToolArguments' not in rnd and rnd['reviewArgs'] == args and
          all(type(rnd[k]) is int and rnd[k] > 0 for k in ('inputTokens', 'outputTokens')) and
          trace['calls'] == [{'args': args, 'result': {'status': 'queued', **args}}], '模型选择与本机确认不一致')
    return dict(model=rnd['modelReturned'], omp=record['omp'], bun=record['bun'],
                inputTokens=rnd['inputTokens'], outputTokens=rnd['outputTokens'])


def reopen_package(records, expected):
    directory, plan, result = records[0]
    doctor = timing.cli('doctor')
    check(doctor['connected'] and doctor['versionMatch'] and doctor['bridgeVersion'] == EDITOR, '编辑器版本不匹配')
    run = 'X1-C-unpacked-' + uuid4().hex
    env = dict(os.environ, BANYU_X1_REV='C', BANYU_X1_RUN=run)
    env.pop('BANYU_MODEL_API_KEY', None)
    job = dict(candidate=plan['candidate'], archive=result['archive'], sha256=result['archiveSha256'],
               verification=result['verification'], expected=expected)
    print('Reopen:', RUNS / run, file=sys.stderr, flush=True)
    subprocess.run([sys.executable, '-E', '-s', '-B', '-X', 'utf8', str(B05 / 'reopen_eco.py')],
                   env=env, input=json.dumps(job).encode('ascii'), stdout=sys.stderr, timeout=900, check=True)
    check(verified_history(directory) == records, '复验期间原始工程或验收记录变化')
    return read_json(RUNS / run / 'reopen.json')


def candidate_reviews(folders, audit):
    rows = []
    for name, folder in zip(('astra', 'sol'), folders, strict=True):
        folder = folder.resolve()
        check(folder.parent == RUNS.resolve() and folder.name.startswith('omp-preview-'), '请选择本机 OMP 复核记录')
        raw = (folder / 'result.json').read_bytes()
        model = ALIASES['gpt'][name]
        row, = inspect_run(json.loads(raw), model, {'candidate': audit}, {'custom': ('复核上一步候选。', 'candidate')})
        rows.append(dict(model=model, reportSha256=sha256(raw).hexdigest(), **row))
    return rows


def compare(directory, reopen=False, reviews=None):
    steps = []
    records = verified_history(directory)
    expected = {}
    for folder, plan, result in records:
        op = plan['operation']
        audit = rereview(plan, result)
        if not steps and reviews:
            review_rows = candidate_reviews(reviews, audit)
        if op == 'sdio' or op in REFINEMENTS:
            expected[op] = result['comparison']['result']['after']
        v = result['verification']
        steps.append(dict(operation=op, baseline=plan['revision'], revision=plan['outputRevision'],
                          decisionSource=result['source'], sessionsClosed=result['sessionsClosed'],
                          auditSha256=digest(audit['local']), archiveSha256=result['archiveSha256'],
                          **selection(folder, plan, result),
                          **{k: v[k] for k in ('components', 'models', 'pins', 'nets', 'vias', 'erc', 'strictDrc', 'hardwareTested')}))
    record = dict(scope='model-selected-native-pcb-chain', editorVersion=EDITOR, steps=steps[::-1])
    if reviews:
        record['candidateReviews'] = review_rows
    if reopen:
        record['packageCheck'] = reopen_package(records, expected)
    return record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--reopen', action='store_true', help='在全新目录解压最后一份评审包并用真实编辑器复验')
    parser.add_argument('--reviews', nargs=2, type=Path, metavar=('ASTRA', 'SOL'), help='核对两份上一步候选复核记录')
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error('输出文件已存在')
    text = json.dumps(compare(args.directory, args.reopen, args.reviews), ensure_ascii=False, indent=2, allow_nan=False)
    if args.output:
        with args.output.open('x', encoding='utf-8', newline='\n') as stream:
            stream.write(text + '\n')
    print(text)
