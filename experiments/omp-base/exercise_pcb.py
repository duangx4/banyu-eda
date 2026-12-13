"""Approve only a fixed, newly generated test fixture. Never accepts an existing task."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pcb_review import CASES, HERE, SPECS, decide, read_json, run_path


def exercise(operation, bun):
    request, target = CASES[operation]
    env = dict(os.environ, BANYU_PYTHON=sys.executable)
    env.pop('BANYU_MODEL_API_KEY', None)
    proc = subprocess.run([bun, '--no-env-file', '--no-install', str(HERE / 'probe_pcb.mjs'), operation],
                          env=env, stdout=subprocess.PIPE, check=True, timeout=90)
    probe = json.loads(proc.stdout)
    preview = probe['trace']
    folder = run_path(Path(probe['run']) / operation)
    review = read_json(folder / 'review.json')
    token = preview['reviewSha256']
    if (probe['provider'] != 'mock' or target != operation or preview['which'] != operation
            or preview['status'] != 'awaiting_confirmation' or Path(preview['directory']) != folder
            or review['sha256'] != token or review['plan'] != preview['localEvidence']
            or review['plan']['operation'] != operation or review['request'] != request):
        raise ValueError('fixture operation mismatch')
    print(operation, folder, review['plan']['candidate'], flush=True)
    report = decide(folder, token, approve=True, source='fixture')
    if not report['passed']:
        raise RuntimeError(report['error'])
    try:
        decide(folder, token, approve=True, source='fixture')
    except FileExistsError:
        print('PASS: verified; repeated approval refused', folder / 'result.json', flush=True)
    else:
        raise RuntimeError('repeated approval accepted')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', choices=SPECS)
    parser.add_argument('--bun', default='bun')
    args = parser.parse_args()
    for name in ([args.case] if args.case else SPECS):
        exercise(name, args.bun)
