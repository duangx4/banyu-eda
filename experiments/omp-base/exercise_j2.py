"""Run the fixed OMP mock request on a new V1 copy and check all three native fixtures."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from j2_review import HERE, decide, evaluate, read_json, run_path, timing
from verify_fixture import run


def exercise(bun):
    env = dict(os.environ, BANYU_PYTHON=sys.executable)
    env.pop('BANYU_MODEL_API_KEY', None)
    proc = subprocess.run([bun, '--no-env-file', '--no-install', str(HERE / 'probe_j2.mjs')],
                          env=env, stdout=subprocess.PIPE, check=True, timeout=90)
    probe = json.loads(proc.stdout)
    cases = read_json(HERE / 'j2_cases.json')
    folder = run_path(Path(probe['run']) / 'ready')
    print('J2', folder, flush=True)
    if probe['provider'] != 'mock' or [r['which'] for r in probe['results']] != list(cases):
        raise ValueError('未收到完整的 J2 模拟工况')
    for trace in probe['results']:
        request, args, status = cases[trace['which']]
        if (trace['request'] != request or trace['status'] != status
                or trace.get('localEvidence') != evaluate(request, args).get('preview')
                or [c['args'] for c in trace['calls']] != ([args] if args else [])):
            raise ValueError('预检与测试条件不符')
    ready, reversed_case, interference, _ = probe['results']
    review = read_json(folder / 'review.json')
    token = ready['reviewSha256']
    if (Path(ready['directory']) != folder or review['sha256'] != token or review['plan'] != ready['localEvidence']
            or review['request'] != ready['request'] or review['args'] != ready['calls'][0]['args']):
        raise ValueError('测试确认仅适用于本次新建的正例')
    report = decide(folder, token, approve=True, source='fixture')
    if not report['passed']:
        raise RuntimeError(report['error'])
    try:
        decide(folder, token, approve=True, source='fixture')
    except FileExistsError:
        print('PASS: repeated approval refused', flush=True)
    else:
        raise RuntimeError('重复确认未被拦截')
    revision = folder / 'revision'
    fixtures = folder.parent / 'fixtures'
    if not run(revision, fixtures):
        raise RuntimeError('原生三工况复验失败')
    actual = read_json(fixtures / 'result.json')
    mismatches = actual['reversed-polarity']['polarityMismatches']
    if (actual['positive']['clearance'] != report['clearance']
            or actual['enclosure-interference']['clearance'] != interference['localEvidence']['clearance']
            or [dict(pad=m['pad'], board=m['expected'], harness=m['pcb']) for m in mismatches]
            != reversed_case['localEvidence']['polarityMismatches']
            or timing.file_hashes(revision) != report['revisionSha256']
            or len(actual['sessions']) != 2 or not all(s['closed'] for s in actual['sessions'])):
        raise ValueError('预检与原生副本工况不符或正例文件已变化')
    print('PASS: J2 native fixtures', fixtures / 'result.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bun', default='bun')
    exercise(parser.parse_args().bun)
